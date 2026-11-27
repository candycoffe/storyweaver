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
from app.llm.context import build_story_bible_prompt, build_style_cards_prompt
from app.llm.generation_settings import (
    apply_generation_settings,
    render_generation_settings,
)
from app.llm.style_contract import audit_style_card
from app.llm.style_match import build_style_match_prompt, validate_style_match
from app.models import Node, Project, Shot
from app.schemas import (
    GenerationMeta,
    GenerationSettings,
    GenerationSettingsPreviewRead,
    ProjectCreate,
    ProjectList,
    ProjectRead,
    ProjectUpdate,
    StoryBibleGenerateRead,
    StoryBibleGenerateRequest,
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
    """生成故事圣经预览（设计说明 5.1 / 7）。"""
    project = _get_project_or_404(session, project_id)
    system, user = build_story_bible_prompt(project, payload.instruction)
    user = apply_generation_settings(user, session, project, payload.settings)
    data, meta = _generate_json(
        project_id=project_id,
        session=session,
        endpoint="story-bible:generate",
        system=system,
        user=user,
        task="story_bible",
    )

    known_fields = {
        "logline",
        "characters",
        "world",
        "tone",
        "rules",
        "ending_direction",
    }
    if not (known_fields & set(data)):
        raise AppError(502, "LLM_INVALID_SCHEMA", "模型未返回故事圣经字段", True)

    return StoryBibleGenerateRead(story_bible=data, meta=meta)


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
    if "story_bible" in data:
        project.story_bible_json = dump_json(data.pop("story_bible"))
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