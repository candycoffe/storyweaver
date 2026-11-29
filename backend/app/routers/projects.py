"""项目 API：列表（含统计）/ 新建 / 详情 / 更新 / 删除（设计说明 5.1）。"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Response, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_db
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
    GenerationMeta,
    GenerationSettings,
    GenerationSettingsPreviewRead,
    ProjectCreate,
    ProjectList,
    ProjectRead,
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
    load_json,
    project_to_list_item,
    project_to_read,
)
from app.services import story_bible

router = APIRouter(prefix="/projects", tags=["projects"])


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
def list_projects(session: Session = Depends(get_db)) -> ProjectList:
    """项目列表，附带节点数与镜头数。"""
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

    items = [
        project_to_list_item(project, int(nodes), int(shots))
        for project, nodes, shots in rows
    ]
    return ProjectList(items=items, total=len(items))


@router.post("", response_model=ProjectRead, status_code=status.HTTP_201_CREATED)
def create_project(
    payload: ProjectCreate, session: Session = Depends(get_db)
) -> ProjectRead:
    project = Project(
        title=payload.title,
        inspiration=payload.inspiration,
        theme=payload.theme,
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
        data, current_bible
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
        endpoint="style-cards:generate",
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
        "settings": len(payload.reference_setting_ids),
    }
    return GenerationSettingsPreviewRead(block=block, counts=counts)


@router.patch("/{project_id}", response_model=ProjectRead)
def update_project(
    project_id: str,
    payload: ProjectUpdate,
    session: Session = Depends(get_db),
) -> ProjectRead:
    project = _get_project_or_404(session, project_id)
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
        project.visual_style_json = dump_json(data.pop("visual_style"))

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

    session.commit()
    return project_to_read(project)


@router.delete("/{project_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_project(project_id: str, session: Session = Depends(get_db)) -> Response:
    """删除项目；节点、设定集、分镜由外键级联清理。"""
    project = _get_project_or_404(session, project_id)
    session.delete(project)
    session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)