"""故事树与节点 API（设计说明 2.2 / 3.1 / 5.2）。

W1 读写闭环：树读取、节点新建/编辑/删除、选中切换路径、标记结尾，
以及由 mock provider 提供的候选生成。正文生成与历史版本属于 W2，
不在此处实现。
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Response, status
from pydantic import ValidationError
from sqlalchemy import exists, func, select
from sqlalchemy.orm import Session, aliased

from app.config import get_settings
from app.db import get_db
from app.errors import AppError
from app.llm import LLMService, build_provider
from app.llm.context import (
    build_candidates_prompt,
    build_content_directions_prompt,
    build_content_prompt,
    build_opening_candidates_prompt,
)
from app.llm.generation_settings import apply_generation_settings
from app.llm.style_contract import (
    audit_text,
    compile_style_contract,
    detect_direction_conflicts,
    static_directions,
    style_hash,
)
from app.models import Node, NodeRevision, Project
from app.path_service import (
    compute_active_path,
    delete_node,
    get_opening_placeholder,
    get_root,
    select_node,
)
from app.revisions import record_revision
from app.schemas import (
    CandidateDraft,
    CandidateGenerateRequest,
    CandidateListRead,
    ContentBriefRead,
    ContentBriefRequest,
    ContentGenerateRequest,
    DirectionConflictRead,
    DirectionSuggestionRead,
    GenerationMeta,
    NodeContentRead,
    NodeCreate,
    NodeEndingUpdate,
    NodeRead,
    NodeRevisionList,
    NodeUpdate,
    SelectNodeResult,
    StoryTreeRead,
    StyleRuleRead,
    TextAuditRead,
    node_to_read,
    revision_to_read,
)

router = APIRouter(tags=["tree"])


def _get_project_or_404(session: Session, project_id: str) -> Project:
    project = session.get(Project, project_id)
    if project is None:
        raise AppError(404, "PROJECT_NOT_FOUND", "项目不存在")
    return project


def _get_node_or_404(session: Session, node_id: str) -> Node:
    node = session.get(Node, node_id)
    if node is None:
        raise AppError(404, "NODE_NOT_FOUND", "节点不存在")
    return node


def _remove_unselected_ai_siblings(session: Session, node: Node) -> int:
    """选中一个孩子后，清除同父级下未选、无子分支的其他 AI 候选。

    人工候选、已选/旧分支、以及挂着人工子分支的 AI 候选都保留。
    """
    if node.parent_id is None:
        return 0
    child = aliased(Node)
    child_exists = exists(select(child.id).where(child.parent_id == Node.id))
    rows = session.scalars(
        select(Node).where(
            Node.parent_id == node.parent_id,
            Node.id != node.id,
            Node.status == "candidate",
            Node.source == "ai",
            ~child_exists,
        )
    ).all()
    for row in rows:
        session.delete(row)
    return len(rows)


def _generate_text(
    *,
    project: Project,
    session: Session,
    endpoint: str,
    system: str,
    user: str,
) -> tuple[str, GenerationMeta]:
    """调用一次文本生成；失败时不改节点。"""
    settings = get_settings()
    provider = build_provider(settings)
    try:
        service = LLMService(
            provider=provider,
            session=session,
            project_id=project.id,
            max_output_tokens=settings.max_output_tokens,
        )
        result = service.generate_text(
            endpoint=endpoint,
            system=system,
            user=user,
            temperature=settings.content_temperature,
            thinking=settings.content_thinking,
        )
    finally:
        close = getattr(provider, "close", None)
        if callable(close):
            close()

    text = result.text.strip()
    if not text:
        raise AppError(502, "LLM_EMPTY_RESPONSE", "模型返回空正文", True)

    return text, GenerationMeta(
        model=result.model,
        prompt_tokens=result.prompt_tokens,
        completion_tokens=result.completion_tokens,
        style_hash=style_hash(project),
        temperature=settings.content_temperature,
        thinking=settings.content_thinking,
    )


def _parse_candidate_drafts(parsed: Any, count: int) -> list[CandidateDraft]:
    """校验模型返回的候选结构、数量与标题去重；开篇/分支共用。"""
    raw_candidates = parsed.get("candidates") if isinstance(parsed, dict) else None
    if not isinstance(raw_candidates, list):
        raise AppError(502, "LLM_INVALID_SCHEMA", "模型未返回候选列表", True)

    drafts: list[CandidateDraft] = []
    for item in raw_candidates:
        try:
            drafts.append(CandidateDraft.model_validate(item))
        except ValidationError as exc:
            raise AppError(
                502, "LLM_INVALID_SCHEMA", "模型返回的候选字段不完整", True
            ) from exc

    if len(drafts) != count:
        raise AppError(
            502,
            "LLM_INVALID_SCHEMA",
            f"模型返回 {len(drafts)} 个候选，期望 {count} 个",
            True,
        )

    titles = [draft.title.strip() for draft in drafts]
    if len(set(titles)) != len(titles):
        raise AppError(502, "LLM_INVALID_SCHEMA", "模型返回了重复的候选标题", True)
    return drafts


@router.get("/projects/{project_id}/tree", response_model=StoryTreeRead)
def get_tree(project_id: str, session: Session = Depends(get_db)) -> StoryTreeRead:
    """返回项目的正式节点 + 当前路径；空树开篇候选单独返回。"""
    project = _get_project_or_404(session, project_id)
    path = compute_active_path(session, project_id)
    placeholder = get_opening_placeholder(session, project_id)

    statement = select(Node).where(Node.project_id == project_id)
    if placeholder is not None:
        opening_child_ids = select(Node.id).where(Node.parent_id == placeholder.id)
        statement = statement.where(
            Node.is_placeholder == 0,
            ~Node.id.in_(opening_child_ids),
        )
    nodes = session.scalars(
        statement.order_by(Node.order_index, Node.created_at, Node.id)
    ).all()

    opening_candidates: list[Node] = []
    if placeholder is not None:
        opening_candidates = session.scalars(
            select(Node)
            .where(Node.parent_id == placeholder.id)
            .order_by(Node.order_index, Node.created_at, Node.id)
        ).all()

    return StoryTreeRead(
        nodes=[node_to_read(node) for node in nodes],
        active_node_id=None if placeholder is not None else project.active_node_id,
        active_path=[node.id for node in path],
        node_count=len(nodes),
        opening_placeholder_id=placeholder.id if placeholder is not None else None,
        opening_candidates=[node_to_read(node) for node in opening_candidates],
    )


@router.post(
    "/projects/{project_id}/nodes",
    response_model=NodeRead,
    status_code=status.HTTP_201_CREATED,
)
def create_node(
    project_id: str,
    payload: NodeCreate,
    session: Session = Depends(get_db),
) -> NodeRead:
    """新建节点。无 `parent_id` 即根节点（每项目唯一）；有则作为子节点。

    根节点直接进入当前路径；子节点默认是 `candidate`，等待选中。
    """
    project = _get_project_or_404(session, project_id)

    if payload.parent_id is not None:
        parent = session.get(Node, payload.parent_id)
        if parent is None:
            raise AppError(404, "NODE_NOT_FOUND", "父节点不存在")
        if parent.project_id != project_id:
            raise AppError(422, "VALIDATION_ERROR", "父节点不属于当前项目")
        if payload.order_index is None:
            max_order = session.scalar(
                select(func.max(Node.order_index)).where(
                    Node.parent_id == parent.id
                )
            )
            order_index = 0 if max_order is None else int(max_order) + 1
        else:
            order_index = payload.order_index
    else:
        existing_root = get_root(session, project_id)
        if existing_root is not None:
            if existing_root.is_placeholder:
                raise AppError(
                    409,
                    "OPENING_EXISTS",
                    "已有 AI 开篇候选，请先放弃候选或选中一个",
                )
            raise AppError(409, "ROOT_EXISTS", "项目已有根节点")
        order_index = payload.order_index if payload.order_index is not None else 0

    node = Node(
        project_id=project_id,
        parent_id=payload.parent_id,
        title=payload.title,
        summary=payload.summary,
        core=payload.core,
        content=payload.content,
        writing_mode=payload.writing_mode,
        status="candidate",
        source="human",
        order_index=order_index,
        position_x=payload.position_x,
        position_y=payload.position_y,
    )
    if payload.parent_id is None:
        node.status = "selected"

    session.add(node)
    # `id` 是 Python 端默认值，flush 后才有 UUID，之后才能写入活动节点。
    session.flush()
    if payload.parent_id is None:
        project.active_node_id = node.id
    session.commit()
    return node_to_read(node)


@router.post("/nodes/{node_id}/candidates:generate", response_model=CandidateListRead)
def generate_candidates_for_node(
    node_id: str,
    payload: CandidateGenerateRequest,
    session: Session = Depends(get_db),
) -> CandidateListRead:
    """以该节点为父生成 3–5 个 AI 候选，并替换未选中的旧 AI 候选。

    - 先成功生成新批次，再删除旧候选，生成失败不会丢旧候选。
    - 只删除：同父、`candidate`、`source=ai`、没有子分支的节点。
    - 保留：已选中/旧分支、人工创建的候选、AI 候选下挂有人工子分支的节点。
    """
    parent = _get_node_or_404(session, node_id)
    project = _get_project_or_404(session, parent.project_id)
    if parent.is_placeholder:
        raise AppError(409, "OPENING_PARENT_INVALID", "临时开端不能生成普通分支")
    if parent.parent_id is not None:
        grandparent = session.get(Node, parent.parent_id)
        if grandparent is not None and grandparent.is_placeholder:
            raise AppError(409, "OPENING_CANDIDATE_INVALID", "请先选中一个开篇候选")
    siblings = session.scalars(select(Node).where(Node.parent_id == parent.id)).all()
    active_path = compute_active_path(session, parent.project_id)
    batch = (
        int(
            session.scalar(
                select(func.max(Node.generation_batch)).where(
                    Node.project_id == parent.project_id
                )
            )
            or 0
        )
        + 1
    )

    system, user = build_candidates_prompt(
        project=project,
        parent=parent,
        active_path=active_path,
        sibling_titles=[sibling.title for sibling in siblings],
        count=payload.count,
        batch=batch,
        instruction=payload.instruction,
    )
    user = apply_generation_settings(user, session, project, payload.settings)

    settings = get_settings()
    provider = build_provider(settings)
    try:
        service = LLMService(
            provider=provider,
            session=session,
            project_id=parent.project_id,
            max_output_tokens=settings.max_output_tokens,
        )
        parsed, _ = service.generate_json(
            endpoint="nodes:candidates:generate",
            system=system,
            user=user,
            task="candidates",
        )
    finally:
        close = getattr(provider, "close", None)
        if callable(close):
            close()

    drafts = _parse_candidate_drafts(parsed, payload.count)
    titles = [draft.title.strip() for draft in drafts]

    child = aliased(Node)
    child_exists = exists(select(child.id).where(child.parent_id == Node.id))
    replaceable = session.scalars(
        select(Node).where(
            Node.parent_id == parent.id,
            Node.status == "candidate",
            Node.source == "ai",
            ~child_exists,
        )
    ).all()
    kept_with_children = session.scalars(
        select(Node).where(
            Node.parent_id == parent.id,
            Node.status == "candidate",
            Node.source == "ai",
            child_exists,
        )
    ).all()

    replaceable_ids = {node.id for node in replaceable}
    used_titles = {
        sibling.title for sibling in siblings if sibling.id not in replaceable_ids
    }
    duplicated = [title for title in titles if title in used_titles]
    if duplicated:
        raise AppError(
            502,
            "LLM_INVALID_SCHEMA",
            f"模型返回了与同级节点重复的标题：{', '.join(duplicated)}",
            True,
        )

    base_order = max((sibling.order_index for sibling in siblings), default=-1) + 1
    for node in replaceable:
        session.delete(node)

    created = [
        Node(
            project_id=parent.project_id,
            parent_id=parent.id,
            title=draft.title.strip(),
            summary=draft.summary.strip(),
            core=draft.core,
            status="candidate",
            source="ai",
            generation_batch=batch,
            order_index=base_order + offset,
        )
        for offset, draft in enumerate(drafts)
    ]
    session.add_all(created)
    session.commit()
    return CandidateListRead(
        candidates=[node_to_read(node) for node in created],
        replaced=len(replaceable),
        kept_with_children=len(kept_with_children),
    )


OPENING_TITLE = "开端"
OPENING_SUMMARY = "故事从这里开始"


@router.post(
    "/projects/{project_id}/opening:candidates:generate",
    response_model=CandidateListRead,
)
def generate_opening_candidates(
    project_id: str,
    payload: CandidateGenerateRequest,
    session: Session = Depends(get_db),
) -> CandidateListRead:
    """空树 AI 开篇：生成 3–5 个候选，挂在隐藏的临时根下。

    - 已有正式根：409，提示改用「生成分支」。
    - 生成失败不会留下临时根（临时根在生成成功后才创建）。
    - 换一批只替换未选、无子分支的旧 AI 开篇候选。
    """
    project = _get_project_or_404(session, project_id)
    root = get_root(session, project_id)
    if root is not None and not root.is_placeholder:
        raise AppError(409, "TREE_EXISTS", "项目已有故事树，请用「生成分支」")
    placeholder = root

    batch = (
        int(
            session.scalar(
                select(func.max(Node.generation_batch)).where(
                    Node.project_id == project_id
                )
            )
            or 0
        )
        + 1
    )
    system, user = build_opening_candidates_prompt(
        project=project,
        count=payload.count,
        batch=batch,
        instruction=payload.instruction,
    )
    user = apply_generation_settings(user, session, project, payload.settings)

    settings = get_settings()
    provider = build_provider(settings)
    try:
        service = LLMService(
            provider=provider,
            session=session,
            project_id=project_id,
            max_output_tokens=settings.max_output_tokens,
        )
        parsed, _ = service.generate_json(
            endpoint="projects:opening:candidates:generate",
            system=system,
            user=user,
            task="candidates",
        )
    finally:
        close = getattr(provider, "close", None)
        if callable(close):
            close()

    drafts = _parse_candidate_drafts(parsed, payload.count)

    if placeholder is None:
        placeholder = Node(
            project_id=project_id,
            parent_id=None,
            title=OPENING_TITLE,
            summary=OPENING_SUMMARY,
            status="selected",
            source="system",
            is_placeholder=1,
            order_index=0,
        )
        project.active_node_id = None
        session.add(placeholder)
        session.flush()

    child = aliased(Node)
    child_exists = exists(select(child.id).where(child.parent_id == Node.id))
    replaceable = session.scalars(
        select(Node).where(
            Node.parent_id == placeholder.id,
            Node.status == "candidate",
            Node.source == "ai",
            ~child_exists,
        )
    ).all()
    kept_with_children = session.scalars(
        select(Node).where(
            Node.parent_id == placeholder.id,
            Node.status == "candidate",
            Node.source == "ai",
            child_exists,
        )
    ).all()

    base_order = (
        max(
            (
                node.order_index
                for node in session.scalars(
                    select(Node).where(Node.parent_id == placeholder.id)
                ).all()
            ),
            default=-1,
        )
        + 1
    )
    for node in replaceable:
        session.delete(node)

    created = [
        Node(
            project_id=project_id,
            parent_id=placeholder.id,
            title=draft.title.strip(),
            summary=draft.summary.strip(),
            core=draft.core,
            status="candidate",
            source="ai",
            generation_batch=batch,
            order_index=base_order + offset,
        )
        for offset, draft in enumerate(drafts)
    ]
    session.add_all(created)
    session.commit()

    return CandidateListRead(
        candidates=[node_to_read(node) for node in created],
        replaced=len(replaceable),
        kept_with_children=len(kept_with_children),
    )


@router.post("/nodes/{node_id}/opening:select", response_model=SelectNodeResult)
def select_opening_candidate(
    node_id: str, session: Session = Depends(get_db)
) -> SelectNodeResult:
    """把选中开篇的内容并入临时根，使其成为正式根，并删除其余候选。

    不直接把候选改成根：唯一根索引要求同一项目最多一个根，而临时根在
    同一事务里仍然存在。把内容并入临时根既满足约束，也不丢用户编辑。
    """
    node = _get_node_or_404(session, node_id)
    if node.parent_id is None:
        raise AppError(422, "NOT_OPENING_CANDIDATE", "该节点不是开篇候选")
    placeholder = session.get(Node, node.parent_id)
    if placeholder is None or not placeholder.is_placeholder:
        raise AppError(422, "NOT_OPENING_CANDIDATE", "该节点不是开篇候选")

    project = _get_project_or_404(session, node.project_id)
    siblings = session.scalars(
        select(Node).where(Node.parent_id == placeholder.id)
    ).all()
    remaining = [item for item in siblings if item.id != node.id]

    placeholder.title = node.title
    placeholder.summary = node.summary
    placeholder.core = node.core
    placeholder.content = node.content
    placeholder.writing_mode = node.writing_mode
    placeholder.is_placeholder = 0
    placeholder.status = "selected"
    placeholder.source = "ai"
    placeholder.selected_child_id = None
    placeholder.order_index = 0

    for item in siblings:
        session.delete(item)

    project.active_node_id = placeholder.id
    session.commit()

    return SelectNodeResult(
        active_node_id=placeholder.id,
        active_path=[placeholder.id],
        switched_from=[],
        removed_candidates=len(remaining),
    )


@router.delete(
    "/projects/{project_id}/opening",
    status_code=status.HTTP_204_NO_CONTENT,
)
def discard_opening(
    project_id: str, session: Session = Depends(get_db)
) -> Response:
    """放弃开篇候选：删除临时开端及其所有候选。"""
    _get_project_or_404(session, project_id)
    placeholder = get_opening_placeholder(session, project_id)
    if placeholder is None:
        raise AppError(404, "NO_OPENING", "没有可放弃的开篇候选")
    delete_node(session, placeholder)
    session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/nodes/{node_id}/content:brief", response_model=ContentBriefRead)
def content_brief(
    node_id: str,
    payload: ContentBriefRequest,
    session: Session = Depends(get_db),
) -> ContentBriefRead:
    """生成前方向建议 + 冲突检查；不写节点、不写版本。"""
    node = _get_node_or_404(session, node_id)
    project = _get_project_or_404(session, node.project_id)
    contract = compile_style_contract(project)
    has_content = bool((node.content or "").strip())
    meta: GenerationMeta | None = None

    if payload.use_ai and has_content:
        system, user = build_content_directions_prompt(
            project=project, node=node, mode=payload.mode
        )
        settings = get_settings()
        provider = build_provider(settings)
        try:
            service = LLMService(
                provider=provider,
                session=session,
                project_id=node.project_id,
                max_output_tokens=min(settings.max_output_tokens, 1600),
            )
            parsed, result = service.generate_json(
                endpoint="nodes:content:brief",
                system=system,
                user=user,
                task="content_directions",
            )
        finally:
            close = getattr(provider, "close", None)
            if callable(close):
                close()

        raw = parsed.get("directions") if isinstance(parsed, dict) else None
        if not isinstance(raw, list) or not raw:
            raise AppError(502, "LLM_INVALID_SCHEMA", "模型未返回写作方向", True)
        directions = [
            DirectionSuggestionRead(
                text=item["text"].strip(),
                reason=item.get("reason")
                if isinstance(item.get("reason"), str)
                else None,
                source="ai",
            )
            for item in raw[:5]
            if isinstance(item, dict)
            and isinstance(item.get("text"), str)
            and item["text"].strip()
        ]
        if not directions:
            raise AppError(
                502, "LLM_INVALID_SCHEMA", "模型未返回可用的写作方向", True
            )
        meta = GenerationMeta(
            model=result.model,
            prompt_tokens=result.prompt_tokens,
            completion_tokens=result.completion_tokens,
            style_hash=style_hash(project),
        )
    else:
        directions = [
            DirectionSuggestionRead(
                text=item["text"], reason=item.get("reason"), source="static"
            )
            for item in static_directions(contract)
        ]

    conflicts = [
        DirectionConflictRead(**item)
        for item in detect_direction_conflicts(contract, payload.direction)
    ]
    return ContentBriefRead(
        directions=directions,
        conflicts=conflicts,
        contract_rules=[
            StyleRuleRead(
                id=rule.id,
                label=rule.label,
                original=rule.original,
                positive=rule.positive,
                check=rule.check,
            )
            for rule in contract.rules
        ],
        has_content=has_content,
        meta=meta,
    )


@router.post("/nodes/{node_id}/content:generate", response_model=NodeContentRead)
def generate_node_content(
    node_id: str,
    payload: ContentGenerateRequest,
    session: Session = Depends(get_db),
) -> NodeContentRead:
    """AI 起草正文并写回节点（设计说明 3.3 / 5.2）。"""
    node = _get_node_or_404(session, node_id)
    project = _get_project_or_404(session, node.project_id)
    active_path = compute_active_path(session, node.project_id)
    system, user = build_content_prompt(
        project=project,
        node=node,
        active_path=active_path,
        mode="generate",
        instruction=payload.instruction,
        direction=payload.direction,
        relaxed_rule_ids=payload.relaxed_rule_ids,
    )
    user = apply_generation_settings(user, session, project, payload.settings)
    text, meta = _generate_text(
        project=project,
        session=session,
        endpoint="nodes:content:generate",
        system=system,
        user=user,
    )
    audit = TextAuditRead.model_validate(
        audit_text(text, compile_style_contract(project))
    )

    if payload.preview:
        return NodeContentRead(
            content=text,
            node=node_to_read(node),
            meta=meta,
            audit=audit,
        )

    record_revision(session, node)
    node.content = text
    if payload.writing_mode is not None:
        node.writing_mode = payload.writing_mode
    session.commit()
    return NodeContentRead(
        content=text,
        node=node_to_read(node),
        meta=meta,
        audit=audit,
    )


@router.post("/nodes/{node_id}/content:polish", response_model=NodeContentRead)
def polish_node_content(
    node_id: str,
    payload: ContentGenerateRequest,
    session: Session = Depends(get_db),
) -> NodeContentRead:
    """AI 润色已有正文并写回节点（设计说明 3.3 / 5.2）。"""
    node = _get_node_or_404(session, node_id)
    if not (node.content or "").strip():
        raise AppError(422, "CONTENT_REQUIRED", "正文为空，先写一段再来润色", False)

    project = _get_project_or_404(session, node.project_id)
    active_path = compute_active_path(session, node.project_id)
    system, user = build_content_prompt(
        project=project,
        node=node,
        active_path=active_path,
        mode="polish",
        instruction=payload.instruction,
        direction=payload.direction,
        relaxed_rule_ids=payload.relaxed_rule_ids,
    )
    user = apply_generation_settings(user, session, project, payload.settings)
    text, meta = _generate_text(
        project=project,
        session=session,
        endpoint="nodes:content:polish",
        system=system,
        user=user,
    )
    audit = TextAuditRead.model_validate(
        audit_text(text, compile_style_contract(project))
    )

    if payload.preview:
        return NodeContentRead(
            content=text,
            node=node_to_read(node),
            meta=meta,
            audit=audit,
        )

    record_revision(session, node)
    node.content = text
    if payload.writing_mode is not None:
        node.writing_mode = payload.writing_mode
    session.commit()
    return NodeContentRead(
        content=text,
        node=node_to_read(node),
        meta=meta,
        audit=audit,
    )


@router.get("/nodes/{node_id}/revisions", response_model=NodeRevisionList)
def list_node_revisions(
    node_id: str,
    session: Session = Depends(get_db),
) -> NodeRevisionList:
    """正文最近 10 个版本，新的在前。"""
    node = _get_node_or_404(session, node_id)
    rows = session.scalars(
        select(NodeRevision)
        .where(NodeRevision.node_id == node.id)
        .order_by(NodeRevision.created_at.desc(), NodeRevision.id.desc())
        .limit(10)
    ).all()
    return NodeRevisionList(revisions=[revision_to_read(row) for row in rows])


@router.patch("/nodes/{node_id}", response_model=NodeRead)
def update_node(
    node_id: str,
    payload: NodeUpdate,
    session: Session = Depends(get_db),
) -> NodeRead:
    """改标题/摘要/核心/正文/写作模式/排序/画布位置。"""
    node = _get_node_or_404(session, node_id)
    data: dict[str, Any] = payload.model_dump(exclude_unset=True)

    # 数据库 NOT NULL 的列，显式传 null 视为参数错误，而不是清空。
    for field in ("title", "summary", "writing_mode", "order_index"):
        if field in data and data[field] is None:
            raise AppError(422, "VALIDATION_ERROR", "该字段不能为空")

    if "content" in data and data["content"] != node.content:
        record_revision(session, node)

    for field, value in data.items():
        setattr(node, field, value)

    session.commit()
    return node_to_read(node)


@router.delete("/nodes/{node_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_node(node_id: str, session: Session = Depends(get_db)) -> Response:
    """删除节点及其子分支（数据库外键级联）。"""
    node = _get_node_or_404(session, node_id)
    delete_node(session, node)
    session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/nodes/{node_id}/select", response_model=SelectNodeResult)
def select_current_node(
    node_id: str, session: Session = Depends(get_db)
) -> SelectNodeResult:
    """选中节点，切换当前路径；旧路径回到 `branch`。"""
    node = _get_node_or_404(session, node_id)
    project = _get_project_or_404(session, node.project_id)
    switched_from, active_path = select_node(session, project, node)
    removed = _remove_unselected_ai_siblings(session, node)
    session.commit()
    return SelectNodeResult(
        active_node_id=node.id,
        active_path=active_path,
        switched_from=switched_from,
        removed_candidates=removed,
    )


@router.post("/nodes/{node_id}/ending", response_model=NodeRead)
def set_ending(
    node_id: str,
    payload: NodeEndingUpdate,
    session: Session = Depends(get_db),
) -> NodeRead:
    """标记/取消结尾；允许节点仍有子节点，不强制结束。"""
    node = _get_node_or_404(session, node_id)
    node.is_ending = 1 if payload.is_ending else 0
    session.commit()
    return node_to_read(node)