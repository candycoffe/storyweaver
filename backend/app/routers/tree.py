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
from app.llm.context import build_candidates_prompt
from app.models import Node, Project
from app.path_service import (
    compute_active_path,
    delete_node,
    get_root,
    select_node,
)
from app.schemas import (
    CandidateDraft,
    CandidateGenerateRequest,
    CandidateListRead,
    NodeCreate,
    NodeEndingUpdate,
    NodeRead,
    NodeUpdate,
    SelectNodeResult,
    StoryTreeRead,
    node_to_read,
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


@router.get("/projects/{project_id}/tree", response_model=StoryTreeRead)
def get_tree(project_id: str, session: Session = Depends(get_db)) -> StoryTreeRead:
    """返回项目全部节点 + 当前路径。"""
    project = _get_project_or_404(session, project_id)
    path = compute_active_path(session, project_id)
    nodes = session.scalars(
        select(Node)
        .where(Node.project_id == project_id)
        .order_by(Node.order_index, Node.created_at, Node.id)
    ).all()
    return StoryTreeRead(
        nodes=[node_to_read(node) for node in nodes],
        active_node_id=project.active_node_id,
        active_path=[node.id for node in path],
        node_count=len(nodes),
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
        if get_root(session, project_id) is not None:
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

    if len(drafts) != payload.count:
        raise AppError(
            502,
            "LLM_INVALID_SCHEMA",
            f"模型返回 {len(drafts)} 个候选，期望 {payload.count} 个",
            True,
        )

    titles = [draft.title.strip() for draft in drafts]
    if len(set(titles)) != len(titles):
        raise AppError(502, "LLM_INVALID_SCHEMA", "模型返回了重复的候选标题", True)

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
    session.commit()
    return SelectNodeResult(
        active_node_id=node.id,
        active_path=active_path,
        switched_from=switched_from,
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