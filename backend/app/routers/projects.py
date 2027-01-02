"""项目 API：列表（含统计）/ 新建 / 详情 / 更新 / 删除（设计说明 5.1）。"""

from __future__ import annotations

import logging
from collections import Counter
from dataclasses import dataclass
from typing import Any

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_db
from app.deps import get_current_user
from app.errors import AppError
from app.llm import LLMService, build_provider
from app.llm.context import build_style_cards_prompt
from app.llm.generation_settings import (
    apply_generation_settings,
    render_generation_settings,
    resolve_generation_settings,
)
from app.llm.story_bible import (
    STORY_BIBLE_FIELD_LABELS,
    STORY_BIBLE_FIELDS,
    build_story_bible_audit_prompt,
    build_story_bible_plan_prompt,
    build_story_bible_sync_prompt,
)
from app.llm.style_contract import audit_style_card
from app.llm.style_match import build_style_match_prompt, validate_style_match
from app.models import Node, Project, Shot, utc_now_iso
from app.path_service import compute_active_path
from app.schemas import (
    PROJECT_STATUSES,
    GenerationMeta,
    GenerationSettings,
    GenerationSettingsPreviewRead,
    ProjectCreate,
    ProjectList,
    ProjectRead,
    ProjectSort,
    ProjectStatus,
    ProjectUpdate,
    StoryBibleAuditRead,
    StoryBibleAuditRequest,
    StoryBibleGenerateRead,
    StoryBibleGenerateRequest,
    StoryBibleMetaUpdate,
    StoryBibleSyncRead,
    StyleAuditRead,
    StyleAuditRequest,
    StyleCardsGenerateRead,
    StyleCardsGenerateRequest,
    StyleMatchBoardRead,
    StyleProfileMatchRead,
    StyleProfileMatchRequest,
    dump_json,
    dump_json_value,
    load_json,
    load_json_value,
    project_to_list_item,
    project_to_read,
    project_revision,
)
from app.services import accounts, attachments, story_bible
from app.services.generation_usage import recent_usage

router = APIRouter(prefix="/projects", tags=["projects"])

logger = logging.getLogger(__name__)


@router.get('/{project_id}/generation-usage')
def generation_usage(project_id: str, limit: int = Query(1000,ge=1,le=5000), session: Session = Depends(get_db)) -> dict:
    _get_project_or_404(session,project_id)
    return recent_usage(session,project_id,limit)


def _get_project_or_404(session: Session, project_id: str) -> Project:
    project = session.get(Project, project_id)
    if project is None:
        raise AppError(404, "PROJECT_NOT_FOUND", "项目不存在")
    return project


def _generate_json(
    *,
    project_id: str,
    session: Session,
    endpoint: str,
    system: str,
    user: str,
    task: str,
) -> tuple[dict[str, Any], GenerationMeta]:
    """调用一次 JSON 生成；结果只预览，不写项目表。"""
    settings = get_settings()
    provider = build_provider(settings)
    try:
        service = LLMService(
            provider=provider,
            session=session,
            project_id=project_id,
            max_output_tokens=settings.max_output_tokens,
        )
        parsed, result = service.generate_json(
            endpoint=endpoint,
            system=system,
            user=user,
            task=task,
        )
    finally:
        close = getattr(provider, "close", None)
        if callable(close):
            close()

    if not isinstance(parsed, dict):
        raise AppError(502, "LLM_INVALID_SCHEMA", "模型返回的结构不是对象", True)

    return parsed, GenerationMeta(
        model=result.model,
        prompt_tokens=result.prompt_tokens,
        completion_tokens=result.completion_tokens,
    )


@router.get("", response_model=ProjectList)
def list_projects(
    status: ProjectStatus | None = None,
    tag: str | None = None,
    q: str | None = None,
    sort: ProjectSort = "updated_desc",
    include_archived: bool = False,
    session: Session = Depends(get_db),
    current: accounts.CurrentUser = Depends(get_current_user),
) -> ProjectList:
    """项目列表，附带节点数、镜头数、字数与「继续上次创作」的落点。

    筛选语义（3.10）：

    - `status`：精确筛选单个状态。
    - `include_archived`：默认 **不显示归档**。归档的用途就是「从列表里
      收起来」；若默认显示，筛选条之外还得再点一次才能看到自己的作品库。
      想看归档时由前端显式传 `status=archived` 或 `include_archived=true`。
    - `tag`：单标签精确匹配（大小写不敏感），走 SQLite `json_each`。
    - `q`：标题 / 灵感 / 主旨在内存里做包含匹配。**只有几十个项目，
      走 SQL LIKE 反而会因中文大小写与转义细节引入不一致**；这里读出来
      统一 casefold 后比对，行为与前端搜索框完全一致。
    - `sort`：`updated_desc`（默认，最近编辑在前）/ `created_desc` /
      `title_asc` / `words_desc`。

    `status_counts` / `tags` 始终按**全库**统计（不受本次筛选影响），
    否则「切到写作中之后，筛选条上的『已完成 3』会变成 0」。
    """
    placeholder_ids = select(Node.id).where(Node.is_placeholder == 1)
    opening_child_ids = select(Node.id).where(Node.parent_id.in_(placeholder_ids))
    node_counts = (
        select(Node.project_id, func.count(Node.id).label("node_count"))
        .where(Node.is_placeholder == 0, ~Node.id.in_(opening_child_ids))
        .group_by(Node.project_id)
        .subquery()
    )
    shot_counts = (
        select(Shot.project_id, func.count(Shot.id).label("shot_count"))
        .group_by(Shot.project_id)
        .subquery()
    )
    rows = session.execute(
        select(
            Project,
            func.coalesce(node_counts.c.node_count, 0),
            func.coalesce(shot_counts.c.shot_count, 0),
        )
        .outerjoin(node_counts, node_counts.c.project_id == Project.id)
        .outerjoin(shot_counts, shot_counts.c.project_id == Project.id)
        .order_by(Project.updated_at.desc(), Project.created_at.desc())
    ).all()

    # V2 多用户：只列出自己的作品。管理员的作品库同样只放自己的项目，
    # 全部账号的作品在 /admin/projects 管理页看——两个入口职责不同，
    # 避免管理员在自己列表里误删别人的稿子。
    if not current.is_local:
        rows = [row for row in rows if row[0].user_id == current.id]

    # 当前路径的末端节点与正文总字数：一次批量查询，避免 N+1。
    # 复用 path_service 的走链逻辑（`selected_child_id` 断链/成环时截断），
    # 而不是另写一份 SQL 递归——两处实现对「哪条是当前路径」必须同源。
    progress = _collect_progress(session, [project.id for project, _, _ in rows])

    items: list[ProjectListItem] = []
    for project, nodes, shots in rows:
        stat = progress.get(project.id, _Progress())
        items.append(
            project_to_list_item(
                project,
                int(nodes),
                int(shots),
                word_count=stat.word_count,
                last_node_id=stat.last_node_id,
                last_node_title=stat.last_node_title,
            )
        )

    status_counts = {name: 0 for name in PROJECT_STATUSES}
    for item in items:
        status_counts[item.status] = status_counts.get(item.status, 0) + 1

    all_tags = _collect_tags(session, [project.id for project, _, _ in rows])

    filtered = items
    if status is not None:
        # 显式指定状态时以它为准：`status=archived` 就是「看归档」。
        filtered = [item for item in filtered if item.status == status]
    elif not include_archived:
        filtered = [item for item in filtered if item.status != "archived"]

    if tag:
        wanted = tag.strip().casefold()
        if wanted:
            filtered = [
                item
                for item in filtered
                if any(existing.casefold() == wanted for existing in item.tags)
            ]

    query = (q or "").strip().casefold()
    if query:
        filtered = [
            item
            for item in filtered
            if query
            in " ".join(
                part for part in (item.title, item.inspiration, item.theme) if part
            ).casefold()
        ]

    filtered = _sort_items(filtered, sort)
    return ProjectList(
        items=filtered,
        total=len(filtered),
        status_counts=status_counts,
        tags=all_tags,
    )


@dataclass
class _Progress:
    """列表卡片上的进度信息（当前路径末端 + 正文字数）。"""

    word_count: int = 0
    last_node_id: str | None = None
    last_node_title: str | None = None


def _collect_progress(
    session: Session, project_ids: list[str]
) -> dict[str, _Progress]:
    """批量算每个项目的当前路径末端与正文总字数。

    一次性把全部节点读出来按 `project_id` 分组在内存里走链，而不是对每个
    项目调 `compute_active_path`（那是 N 次查询 × 每层一次 `session.get`）。
    """
    if not project_ids:
        return {}
    # 只取结构列走链：不再为每张作品卡把全部候选分支的正文实体都加载进来。
    # 会话内存在未提交 Node 修改/删除时回退 ORM，保证 identity map 的新结构/正文可见。
    pending_nodes = any(
        isinstance(obj, Node)
        for collection in (session.dirty, session.deleted)
        for obj in collection
    )
    links_by_project: dict[str, dict[str, tuple]] = {}
    roots: dict[str, tuple] = {}
    orm_nodes: list[Node] = []
    if pending_nodes:
        orm_nodes = list(
            session.scalars(select(Node).where(Node.project_id.in_(project_ids)))
        )
        for node in orm_nodes:
            links_by_project.setdefault(node.project_id, {})[node.id] = node
            if node.parent_id is None and not bool(node.is_placeholder):
                roots[node.project_id] = node
    else:
        for row in session.execute(
            select(
                Node.id,
                Node.project_id,
                Node.parent_id,
                Node.selected_child_id,
                Node.is_placeholder,
            ).where(Node.project_id.in_(project_ids))
        ):
            links_by_project.setdefault(row.project_id, {})[row.id] = row
            if row.parent_id is None and not bool(row.is_placeholder):
                roots[row.project_id] = row

    path_by_project: dict[str, list[tuple]] = {}
    content_ids: list[str] = []
    for project_id in project_ids:
        root = roots.get(project_id)
        if root is None:
            continue
        nodes = links_by_project.get(project_id, {})
        seen: set[str] = set()
        current = root
        chain: list[tuple] = []
        while current is not None and current.id not in seen:
            seen.add(current.id)
            if not bool(current.is_placeholder):
                chain.append(current)
                content_ids.append(current.id)
            child_id = current.selected_child_id
            if not child_id:
                break
            child = nodes.get(child_id)
            if child is None or child.parent_id != current.id:
                break
            current = child
        path_by_project[project_id] = chain

    contents: dict[str, str] = {}
    titles: dict[str, str] = {}
    if pending_nodes:
        contents = {node.id: node.content or "" for node in orm_nodes}
        titles = {node.id: node.title for node in orm_nodes}
    else:
        for start in range(0, len(content_ids), 500):
            chunk = content_ids[start : start + 500]
            for row in session.execute(
                select(Node.id, Node.content).where(Node.id.in_(chunk))
            ):
                contents[row.id] = row.content or ""
        last_ids = [
            chain[-1].id for chain in path_by_project.values() if chain
        ]
        for start in range(0, len(last_ids), 500):
            chunk = last_ids[start : start + 500]
            for row in session.execute(
                select(Node.id, Node.title).where(Node.id.in_(chunk))
            ):
                titles[row.id] = row.title

    result: dict[str, _Progress] = {}
    for project_id in project_ids:
        chain = path_by_project.get(project_id) or []
        if not chain:
            result[project_id] = _Progress()
            continue
        word_count = 0
        for item in chain:
            # 与编辑器一致，按 Unicode 码点计数，忽略段落空行和缩进。
            word_count += sum(map(len, contents.get(item.id, "").split()))
        last = chain[-1]
        result[project_id] = _Progress(
            word_count=word_count,
            last_node_id=last.id,
            last_node_title=titles.get(last.id, ""),
        )
    return result


def _collect_tags(session: Session, project_ids: list[str]) -> list[str]:
    """可见项目的标签，按出现次数降序、同次数按名称升序（结果稳定，不会抖动）。

    多用户下必须按「可见项目」统计：否则筛选条会显示别人的标签，
    等于泄露了别人库里的分类。
    """
    counter: Counter[str] = Counter()
    display: dict[str, str] = {}
    if not project_ids:
        return []
    for raw in session.scalars(
        select(Project.tags_json).where(Project.id.in_(project_ids))
    ):
        value = load_json_value(raw)
        if not isinstance(value, list):
            continue
        for item in value:
            if not isinstance(item, str) or not item.strip():
                continue
            key = item.strip().casefold()
            counter[key] += 1
            display.setdefault(key, item.strip())
    return [
        display[key]
        for key, _count in sorted(
            counter.items(), key=lambda pair: (-pair[1], display[pair[0]])
        )
    ]


def _sort_items(items: list[ProjectListItem], sort: str) -> list[ProjectListItem]:
    if sort == "created_desc":
        return sorted(items, key=lambda item: item.created_at, reverse=True)
    if sort == "title_asc":
        # 中文标题按 unicode 码位排不符合拼音直觉，但**稳定且可预期**；
        # 换成 locale 排序会让结果随运行环境变化。
        return sorted(items, key=lambda item: item.title.casefold())
    if sort == "words_desc":
        return sorted(
            items, key=lambda item: (item.word_count, item.updated_at), reverse=True
        )
    return sorted(
        items,
        key=lambda item: (item.updated_at, item.created_at),
        reverse=True,
    )


@router.post("", response_model=ProjectRead, status_code=status.HTTP_201_CREATED)
def create_project(
    payload: ProjectCreate,
    session: Session = Depends(get_db),
    current: accounts.CurrentUser = Depends(get_current_user),
) -> ProjectRead:
    project = Project(
        # 本地模式写 NULL；multi_user 写当前用户 id（守卫与列表都按它判断）。
        user_id=accounts.owner_id(current),
        title=payload.title,
        inspiration=payload.inspiration,
        theme=payload.theme,
        status=payload.status,
        tags_json=dump_json_value(payload.tags) if payload.tags else "[]",
        work_type=payload.work_type or "",
        guidance=payload.guidance or "",
        generation_settings_json=dump_json(
            payload.generation_settings.model_dump()
            if payload.generation_settings
            else None
        ),
    )
    session.add(project)
    session.commit()
    return project_to_read(project)


@router.get("/{project_id}", response_model=ProjectRead)
def get_project(project_id: str, session: Session = Depends(get_db)) -> ProjectRead:
    return project_to_read(_get_project_or_404(session, project_id))


@router.post(
    "/{project_id}/story-bible:generate",
    response_model=StoryBibleGenerateRead,
    tags=["generation"],
)
def generate_story_bible(
    project_id: str,
    payload: StoryBibleGenerateRequest,
    session: Session = Depends(get_db),
) -> StoryBibleGenerateRead:
    """无正文时重新规划故事事实（设计说明 12.13）。

    只读标题、灵感、本次内容边界与内容素材；不读主题、旧故事事实、正文与台账。
    """
    project = _get_project_or_404(session, project_id)
    title = (project.title or "").strip()
    inspiration = (project.inspiration or "").strip()
    if not title or not inspiration:
        raise AppError(
            422,
            "STORY_BIBLE_TITLE_INSPIRATION_REQUIRED",
            "请先填写标题和灵感 / 一句话故事",
        )

    settings = resolve_generation_settings(project, payload.settings)
    system, user = build_story_bible_plan_prompt(
        title=title,
        inspiration=inspiration,
        constraints=settings.constraints,
        reference_text=settings.reference_text,
    )
    data, meta = _generate_json(
        project_id=project_id,
        session=session,
        endpoint="story-bible:generate",
        system=system,
        user=user,
        task="story_bible",
    )

    story = story_bible.normalize_story_bible(data)
    empty_fields = [
        field for field in STORY_BIBLE_FIELDS if not story[field].strip()
    ]
    if empty_fields:
        labels = "、".join(
            STORY_BIBLE_FIELD_LABELS.get(field, field)
            for field in empty_fields
        )
        repair_user = (
            user
            + f"\n\n【补全要求】上次输出以下字段为空：{labels}"
            f"（{ '、'.join(empty_fields) }）；"
            "请补全所有字段，六个字段都必须非空，不要输出空字符串。"
        )
        data, meta = _generate_json(
            project_id=project_id,
            session=session,
            endpoint="story-bible:generate:repair",
            system=system,
            user=repair_user,
            task="story_bible",
        )
        story = story_bible.normalize_story_bible(data)
        empty_fields = [
            field for field in STORY_BIBLE_FIELDS if not story[field].strip()
        ]
        if empty_fields:
            if len(empty_fields) == len(STORY_BIBLE_FIELDS):
                raise AppError(
                    502, "LLM_INVALID_SCHEMA", "模型未返回故事事实字段", True
                )
            labels = "、".join(
                STORY_BIBLE_FIELD_LABELS.get(field, field)
                for field in empty_fields
            )
            raise AppError(
                502,
                "STORY_BIBLE_EMPTY_FIELDS",
                f"生成结果仍有空字段：{labels}；请重试",
                True,
                details={"fields": empty_fields},
            )

    if not any(story.values()):
        raise AppError(502, "LLM_INVALID_SCHEMA", "模型未返回故事事实字段", True)

    return StoryBibleGenerateRead(story_bible=story, meta=meta)


@router.post(
    "/{project_id}/story-bible:sync",
    response_model=StoryBibleSyncRead,
    tags=["generation"],
)
def sync_story_bible(
    project_id: str,
    session: Session = Depends(get_db),
) -> StoryBibleSyncRead:
    """有正文时只从当前路径增补故事事实；不改旧值、不裁决冲突。"""
    project = _get_project_or_404(session, project_id)
    path = compute_active_path(session, project_id)
    story_bible.ensure_path_has_content(path)
    current_bible = load_json(project.story_bible_json) or {}
    system, user, context = build_story_bible_sync_prompt(path, current_bible)
    data, meta = _generate_json(
        project_id=project_id,
        session=session,
        endpoint="story-bible:sync",
        system=system,
        user=user,
        task="story_bible_sync",
    )
    additions, evidence, no_changes = story_bible.normalize_sync_result(
        data, current_bible, body_sources=context.body_sources
    )
    return StoryBibleSyncRead(
        additions=additions,
        evidence=evidence,
        no_changes=no_changes,
        chapter_count=context.chapter_count,
        content_chars=context.content_chars,
        meta=meta,
    )


@router.post(
    "/{project_id}/story-bible:audit",
    response_model=StoryBibleAuditRead,
    tags=["generation"],
)
def audit_story_bible(
    project_id: str,
    payload: StoryBibleAuditRequest,
    session: Session = Depends(get_db),
) -> StoryBibleAuditRead:
    """有正文、手动改故事事实：只审计改动字段，逐字段给裁决建议。"""
    project = _get_project_or_404(session, project_id)
    old_bible = payload.old_story_bible
    if old_bible is None:
        old_bible = load_json(project.story_bible_json) or {}
    old_normalized = story_bible.normalize_story_bible(old_bible)
    changed_fields = {
        field: str(value or "")
        for field, value in payload.changed_fields.items()
        if field in STORY_BIBLE_FIELDS
        and str(value or "").strip() != old_normalized[field]
    }
    if not changed_fields:
        return StoryBibleAuditRead(fields=[], has_conflict=False, audited_at=None)

    path = compute_active_path(session, project_id)
    story_bible.ensure_path_has_content(path)
    system, user, _context = build_story_bible_audit_prompt(
        path, old_bible, changed_fields
    )
    data, meta = _generate_json(
        project_id=project_id,
        session=session,
        endpoint="story-bible:audit",
        system=system,
        user=user,
        task="story_bible_audit",
    )
    fields = story_bible.normalize_audit_result(
        data,
        old_bible=old_bible,
        changed_fields=changed_fields,
        path=path,
    )
    has_conflict = any(field.verdict != "no_conflict" for field in fields)
    return StoryBibleAuditRead(
        fields=fields,
        has_conflict=has_conflict,
        audited_at=utc_now_iso(),
        meta=meta,
    )


@router.post(
    "/{project_id}/style-cards:generate",
    response_model=StyleCardsGenerateRead,
    tags=["generation"],
)
def generate_style_cards(
    project_id: str,
    payload: StyleCardsGenerateRequest,
    session: Session = Depends(get_db),
) -> StyleCardsGenerateRead:
    """生成文风卡/画风卡预览（设计说明 5.1 / 7）。"""
    project = _get_project_or_404(session, project_id)
    system, user = build_style_cards_prompt(
        project,
        payload.kind,
        payload.instruction,
        writing_context=payload.writing.model_dump() if payload.writing else None,
        visual_context=payload.visual.model_dump() if payload.visual else None,
    )
    user = apply_generation_settings(user, session, project, payload.settings)
    data, meta = _generate_json(
        project_id=project_id,
        session=session,
        # 同一HTTP端点有三种任务；记录真实kind供模型路由和用量统计。
        # 联合文风+画风是一条综合规划调用，保留 planning，不拆成两个收费请求。
        endpoint=f"style-cards:{payload.kind}",
        system=system,
        user=user,
        task="style_cards",
    )

    required = (
        {"writing"}
        if payload.kind == "writing"
        else {"visual"}
        if payload.kind == "visual"
        else {"writing", "visual"}
    )
    missing = sorted(key for key in required if not isinstance(data.get(key), dict))
    if missing:
        raise AppError(
            502,
            "LLM_INVALID_SCHEMA",
            f"模型未返回风格卡字段：{', '.join(missing)}",
            True,
        )

    cards = {key: data[key] for key in required}
    return StyleCardsGenerateRead(cards=cards, meta=meta)


@router.post(
    "/{project_id}/style-card:audit",
    response_model=StyleAuditRead,
    tags=["generation"],
)
def audit_project_style_card(
    project_id: str,
    payload: StyleAuditRequest,
    session: Session = Depends(get_db),
) -> StyleAuditRead:
    """只读体检：用当前表单值（或已保存值）检查文风卡冲突，不写库。"""
    project = _get_project_or_404(session, project_id)
    writing = (
        payload.writing_style
        if payload.writing_style is not None
        else (load_json(project.writing_style_json) or {})
    )
    bible = (
        payload.story_bible
        if payload.story_bible is not None
        else (load_json(project.story_bible_json) or {})
    )
    return StyleAuditRead(**audit_style_card(writing, bible))


@router.post(
    "/{project_id}/style-profile:match",
    response_model=StyleProfileMatchRead,
    tags=["generation"],
)
def match_style_profile(
    project_id: str,
    payload: StyleProfileMatchRequest,
    session: Session = Depends(get_db),
) -> StyleProfileMatchRead:
    """AI 文风匹配：只返回推荐，不写项目；结果由前端逐板块确认。"""
    project = _get_project_or_404(session, project_id)
    conflicts: list[str] = []
    for _attempt in range(2):
        system, user = build_style_match_prompt(
            project,
            payload,
            extra_instruction="\n".join(conflicts) if conflicts else None,
        )
        data, meta = _generate_json(
            project_id=project_id,
            session=session,
            endpoint="style-profile:match",
            system=system,
            user=user,
            task="style_profile_match",
        )
        normalized = validate_style_match(data, payload)
        conflicts = normalized["conflicts"]
        if not conflicts:
            return StyleProfileMatchRead(
                boards=[
                    StyleMatchBoardRead(**board)
                    for board in normalized["boards"]
                ],
                prohibitions_add=normalized["prohibitions_add"],
                sample=normalized["sample"],
                meta=meta,
            )
    raise AppError(
        502,
        "STYLE_MATCH_CONFLICT",
        "AI 匹配结果自相矛盾，请重试",
        True,
    )


@router.post(
    "/{project_id}/generation-settings:preview",
    response_model=GenerationSettingsPreviewRead,
    tags=["generation"],
)
def preview_generation_settings(
    project_id: str,
    payload: GenerationSettings,
    session: Session = Depends(get_db),
) -> GenerationSettingsPreviewRead:
    """只读预览：返回会拼进 prompt 的设置块，不写库。"""
    project = _get_project_or_404(session, project_id)
    block = render_generation_settings(session, project, payload)
    constraint_text = payload.constraints or "\n".join(
        item for item in (payload.rules, payload.limits) if item
    )
    counts = {
        "constraints": len(
            [line for line in constraint_text.splitlines() if line.strip()]
        ),
        "reference_text": len(payload.reference_text or ""),
        "nodes": len(payload.reference_node_ids),
    }
    return GenerationSettingsPreviewRead(block=block, counts=counts)


@router.patch("/{project_id}", response_model=ProjectRead)
def update_project(
    project_id: str,
    payload: ProjectUpdate,
    session: Session = Depends(get_db),
    expected_revision: str | None = Query(default=None, min_length=64, max_length=64),
) -> ProjectRead:
    project = _get_project_or_404(session, project_id)
    if expected_revision is not None:
        # 时间戳只有秒级，使用锁内内容摘要，避免同一秒的并发修改漏过。
        session.execute(update(Project).where(Project.id == project_id)
            .values(updated_at=Project.updated_at).execution_options(synchronize_session=False))
        session.refresh(project)
        if project_revision(project) != expected_revision:
            raise AppError(409, "PROJECT_STALE", "项目已发生变化，请重新加载后再采用或撤销")
    data: dict[str, Any] = payload.model_dump(exclude_unset=True)

    if "title" in data:
        # 标题列为 NOT NULL；显式传 null 视为参数错误，而不是清空。
        if data["title"] is None:
            raise AppError(422, "VALIDATION_ERROR", "标题不能为空")
        project.title = data.pop("title")

    if "inspiration" in data:
        project.inspiration = data.pop("inspiration")
    if "theme" in data:
        project.theme = data.pop("theme")
    if "writing_style" in data:
        project.writing_style_json = dump_json(data.pop("writing_style"))
    if "visual_style" in data:
        updated_visual_style = dump_json(data.pop("visual_style"))
        if updated_visual_style != project.visual_style_json:
            from app.services.shot_prompt_state import invalidate_project_prompts
            invalidate_project_prompts(session,project.id)
        project.visual_style_json = updated_visual_style

    old_bible = load_json(project.story_bible_json) or {}
    new_bible = old_bible
    if "story_bible" in data:
        raw_bible = data.pop("story_bible")
        project.story_bible_json = dump_json(raw_bible)
        new_bible = raw_bible or {}

    meta_payload = data.pop("story_bible_meta", None)
    if meta_payload is not None:
        if isinstance(meta_payload, StoryBibleMetaUpdate):
            meta_update = meta_payload
        else:
            meta_update = StoryBibleMetaUpdate.model_validate(meta_payload)
        path = compute_active_path(session, project.id)
        story_bible.apply_story_bible_meta(
            session,
            project,
            payload=meta_update,
            node=path[-1] if path else None,
            old_bible=old_bible,
            new_bible=new_bible,
        )

    if "generation_settings" in data:
        project.generation_settings_json = dump_json(data.pop("generation_settings"))

    # 3.10：状态与标签。`exclude_unset` 保证「没传」与「传 null」可区分——
    # status 不接受 null（它是四选一的枚举，没有「无状态」这个值），
    # tags 传 null 与传 [] 都表示清空。
    if "status" in data:
        new_status = data.pop("status")
        if new_status is None:
            raise AppError(422, "VALIDATION_ERROR", "项目状态不能为空")
        project.status = new_status
    if "tags" in data:
        tags = data.pop("tags")
        project.tags_json = dump_json_value(tags or [])

    # 3.1：作品类型与创作经验。`None` = 不改（已由 exclude_unset 排除），
    # 传空串 = 清空（回到未表态），传枚举值 = 设置。
    if "work_type" in data:
        project.work_type = data.pop("work_type") or ""
    if "guidance" in data:
        project.guidance = data.pop("guidance") or ""

    session.commit()
    return project_to_read(project)


@router.delete("/{project_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_project(project_id: str, session: Session = Depends(get_db)) -> Response:
    """删除项目；节点、视觉设定、分镜由外键级联清理。

    磁盘附件（`uploads/<project_id>/`）也一并收掉（方案 §9.3）：项目删了却
    留下整棵附件目录，就是没人认领的孤儿。顺序是「先提交数据库、再删磁盘」
    ——先删盘后提交失败，数据库里的引用会指向不存在的文件；先提交则最坏情况
    是留一个孤儿目录，还有孤儿清理兜底。磁盘清理失败只记日志，仍返回 204：
    项目在数据库里已经没了，卡住删除只会让人以为项目还在。

    `backups/<project_id>/` 不动：自动备份是删掉项目后唯一的找回途径。
    """
    project = _get_project_or_404(session, project_id)
    session.delete(project)
    session.commit()
    if not attachments.remove_project_dir(project_id):
        logger.info(
            "项目 %s 的附件目录未清理（目录不存在或删除失败）", project_id
        )
    return Response(status_code=status.HTTP_204_NO_CONTENT)