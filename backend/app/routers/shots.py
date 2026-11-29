"""分镜 API（设计说明 2.4 / 5.4）。"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_db
from app.errors import AppError
from app.llm import LLMService, build_provider
from app.llm.generation_settings import apply_generation_settings
from app.llm.context import (
    build_narration_prompt,
    build_shot_prompt_prompt,
    build_shots_prompt,
)
from app.models import Node, Project, SettingItem, Shot
from app.path_service import compute_active_path
from app.schemas import (
    GenerationMeta,
    NarrationRewriteRequest,
    ShotCreate,
    ShotGenerateRead,
    ShotGenerateRequest,
    ShotList,
    ShotMergeRequest,
    ShotPairRead,
    ShotPromptRequest,
    ShotRead,
    ShotReorderRequest,
    ShotSplitRequest,
    ShotUpdate,
    dump_json_value,
    load_json_value,
    shot_to_read,
)

router = APIRouter(tags=["shots"])

SHOT_MAX_OUTPUT_TOKENS = 6000


def _get_project_or_404(session: Session, project_id: str) -> Project:
    project = session.get(Project, project_id)
    if project is None:
        raise AppError(404, "PROJECT_NOT_FOUND", "项目不存在")
    return project


def _get_shot_or_404(session: Session, shot_id: str) -> Shot:
    shot = session.get(Shot, shot_id)
    if shot is None:
        raise AppError(404, "SHOT_NOT_FOUND", "镜头不存在")
    return shot


def _str_or_none(value: Any) -> str | None:
    return value.strip() if isinstance(value, str) and value.strip() else None


def _node_or_error(session: Session, project_id: str, node_id: str | None) -> Node | None:
    if node_id is None:
        return None
    node = session.get(Node, node_id)
    if node is None or node.project_id != project_id:
        raise AppError(422, "INVALID_NODE", "关联节点不存在或不属于该项目")
    return node


def _valid_setting_ids(
    session: Session, project_id: str, item_type: str, ids: list[str]
) -> set[str]:
    if not ids:
        return set()
    rows = session.scalars(
        select(SettingItem.id).where(
            SettingItem.project_id == project_id,
            SettingItem.type == item_type,
            SettingItem.id.in_(ids),
        )
    ).all()
    return set(rows)


def _renumber(session: Session, project_id: str) -> None:
    rows = session.scalars(
        select(Shot)
        .where(Shot.project_id == project_id)
        .order_by(Shot.order_index, Shot.created_at, Shot.id)
    ).all()
    for index, row in enumerate(rows, start=1):
        row.order_index = index


def _next_order(session: Session, project_id: str) -> int:
    rows = session.scalars(select(Shot.order_index).where(Shot.project_id == project_id)).all()
    return (max(rows) if rows else 0) + 1


def _generate_json(
    *,
    project_id: str,
    session: Session,
    endpoint: str,
    system: str,
    user: str,
    task: str,
) -> tuple[dict[str, Any], GenerationMeta]:
    settings = get_settings()
    provider = build_provider(settings)
    try:
        service = LLMService(
            provider=provider,
            session=session,
            project_id=project_id,
            max_output_tokens=max(settings.max_output_tokens, SHOT_MAX_OUTPUT_TOKENS),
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


@router.get("/projects/{project_id}/shots", response_model=ShotList)
def list_shots(project_id: str, session: Session = Depends(get_db)) -> ShotList:
    _get_project_or_404(session, project_id)
    rows = session.scalars(
        select(Shot)
        .where(Shot.project_id == project_id)
        .order_by(Shot.order_index, Shot.created_at, Shot.id)
    ).all()
    return ShotList(items=[shot_to_read(row) for row in rows], total=len(rows))


@router.post(
    "/projects/{project_id}/shots",
    response_model=ShotRead,
    status_code=status.HTTP_201_CREATED,
)
def create_shot(
    project_id: str,
    payload: ShotCreate,
    session: Session = Depends(get_db),
) -> ShotRead:
    _get_project_or_404(session, project_id)
    _node_or_error(session, project_id, payload.node_id)
    character_ids = payload.character_ids or []
    valid = _valid_setting_ids(session, project_id, "character", character_ids)
    if set(character_ids) - valid:
        raise AppError(422, "INVALID_CHARACTER", "人物引用不存在")
    if payload.scene_id:
        if payload.scene_id not in _valid_setting_ids(
            session, project_id, "scene", [payload.scene_id]
        ):
            raise AppError(422, "INVALID_SCENE", "场景引用不存在")

    shot = Shot(
        project_id=project_id,
        node_id=payload.node_id,
        order_index=_next_order(session, project_id),
        narration=payload.narration,
        visual_description=payload.visual_description,
        shot_type=payload.shot_type,
        angle=payload.angle,
        composition=payload.composition,
        lighting=payload.lighting,
        mood=payload.mood,
        character_ids_json=dump_json_value(character_ids),
        scene_id=payload.scene_id,
        positive_prompt=payload.positive_prompt,
        negative_prompt=payload.negative_prompt,
        mode=payload.mode,
        continuity_note=payload.continuity_note,
    )
    session.add(shot)
    session.commit()
    return shot_to_read(shot)


@router.patch("/shots/{shot_id}", response_model=ShotRead)
def update_shot(
    shot_id: str,
    payload: ShotUpdate,
    session: Session = Depends(get_db),
) -> ShotRead:
    shot = _get_shot_or_404(session, shot_id)
    data: dict[str, Any] = payload.model_dump(exclude_unset=True)
    if "mode" in data and data["mode"] is None:
        raise AppError(422, "VALIDATION_ERROR", "镜头模式不能为空")
    if "node_id" in data:
        _node_or_error(session, shot.project_id, data["node_id"])
    if "character_ids" in data:
        ids = data["character_ids"] or []
        valid = _valid_setting_ids(session, shot.project_id, "character", ids)
        if set(ids) - valid:
            raise AppError(422, "INVALID_CHARACTER", "人物引用不存在")
        data["character_ids_json"] = dump_json_value(ids)
        data.pop("character_ids")
    if "scene_id" in data and data["scene_id"]:
        if data["scene_id"] not in _valid_setting_ids(
            session, shot.project_id, "scene", [data["scene_id"]]
        ):
            raise AppError(422, "INVALID_SCENE", "场景引用不存在")

    for field, value in data.items():
        setattr(shot, field, value)
    session.commit()
    return shot_to_read(shot)


@router.delete("/shots/{shot_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_shot(shot_id: str, session: Session = Depends(get_db)) -> Response:
    shot = _get_shot_or_404(session, shot_id)
    project_id = shot.project_id
    session.delete(shot)
    session.flush()
    _renumber(session, project_id)
    session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/projects/{project_id}/shots/reorder", response_model=ShotList)
def reorder_shots(
    project_id: str,
    payload: ShotReorderRequest,
    session: Session = Depends(get_db),
) -> ShotList:
    _get_project_or_404(session, project_id)
    rows = session.scalars(select(Shot).where(Shot.project_id == project_id)).all()
    by_id = {row.id: row for row in rows}
    if len(payload.order) != len(rows) or set(payload.order) != set(by_id):
        raise AppError(422, "INVALID_ORDER", "排序必须包含项目内全部镜头")
    for index, shot_id in enumerate(payload.order, start=1):
        by_id[shot_id].order_index = index
    session.commit()
    ordered = sorted(rows, key=lambda row: row.order_index)
    return ShotList(items=[shot_to_read(row) for row in ordered], total=len(ordered))


@router.post(
    "/projects/{project_id}/shots:generate",
    response_model=ShotGenerateRead,
)
def generate_shots(
    project_id: str,
    payload: ShotGenerateRequest,
    session: Session = Depends(get_db),
) -> ShotGenerateRead:
    project = _get_project_or_404(session, project_id)
    active_path = compute_active_path(session, project_id)
    if not active_path:
        raise AppError(422, "EMPTY_PATH", "当前路径为空，先在故事树里建一条路径", False)
    settings_items = session.scalars(
        select(SettingItem).where(SettingItem.project_id == project_id)
    ).all()
    system, user = build_shots_prompt(
        project=project,
        active_path=active_path,
        setting_items=list(settings_items),
        mode=payload.mode,
        instruction=payload.instruction,
    )
    user = apply_generation_settings(user, session, project, payload.settings)
    parsed, meta = _generate_json(
        project_id=project_id,
        session=session,
        endpoint="projects:shots:generate",
        system=system,
        user=user,
        task="shots",
    )
    raw_shots = parsed.get("shots")
    if not isinstance(raw_shots, list) or not raw_shots:
        raise AppError(502, "LLM_INVALID_SCHEMA", "模型未返回分镜列表", True)

    all_items = list(settings_items)
    valid_characters = {item.id for item in all_items if item.type == "character"}
    valid_scenes = {item.id for item in all_items if item.type == "scene"}

    drafts: list[dict[str, Any]] = []
    for raw in raw_shots:
        if not isinstance(raw, dict):
            raise AppError(502, "LLM_INVALID_SCHEMA", "模型返回了无效镜头", True)
        char_ids = raw.get("character_ids")
        char_ids = (
            [value for value in char_ids if isinstance(value, str) and value in valid_characters]
            if isinstance(char_ids, list)
            else []
        )
        scene_id = raw.get("scene_id")
        scene_id = scene_id if isinstance(scene_id, str) and scene_id in valid_scenes else None
        node_index = raw.get("node_index")
        node_id = None
        if isinstance(node_index, int) and 1 <= node_index <= len(active_path):
            node_id = active_path[node_index - 1].id
        drafts.append(
            {
                "node_id": node_id,
                "narration": _str_or_none(raw.get("narration")),
                "visual_description": _str_or_none(raw.get("visual_description")),
                "shot_type": _str_or_none(raw.get("shot_type")),
                "angle": _str_or_none(raw.get("angle")),
                "composition": _str_or_none(raw.get("composition")),
                "lighting": _str_or_none(raw.get("lighting")),
                "mood": _str_or_none(raw.get("mood")),
                "character_ids_json": dump_json_value(char_ids),
                "scene_id": scene_id,
                "positive_prompt": _str_or_none(raw.get("positive_prompt")),
                "negative_prompt": _str_or_none(raw.get("negative_prompt")),
                "continuity_note": _str_or_none(raw.get("continuity_note")),
            }
        )

    existing = session.scalars(select(Shot).where(Shot.project_id == project_id)).all()
    if payload.replace_existing:
        for old in existing:
            session.delete(old)
        session.flush()
        start_index = 0
    else:
        # 追加模式：保留旧镜头，新镜头排在现有最大序号之后。
        start_index = max(
            (int(shot.order_index or 0) for shot in existing), default=0
        )

    created = [
        Shot(
            project_id=project_id,
            order_index=start_index + index,
            mode=payload.mode,
            **draft,
        )
        for index, draft in enumerate(drafts, start=1)
    ]
    session.add_all(created)
    session.commit()
    return ShotGenerateRead(
        shots=[shot_to_read(row) for row in created],
        meta=meta,
    )


@router.post("/shots/{shot_id}/narration:rewrite", response_model=ShotRead)
def rewrite_narration(
    shot_id: str,
    payload: NarrationRewriteRequest,
    session: Session = Depends(get_db),
) -> ShotRead:
    shot = _get_shot_or_404(session, shot_id)
    project = _get_project_or_404(session, shot.project_id)
    node = session.get(Node, shot.node_id) if shot.node_id else None
    system, user = build_narration_prompt(
        project=project, node=node, shot=shot, instruction=payload.instruction
    )
    user = apply_generation_settings(user, session, project, payload.settings)
    parsed, _ = _generate_json(
        project_id=shot.project_id,
        session=session,
        endpoint="shots:narration:rewrite",
        system=system,
        user=user,
        task="shot_narration",
    )
    narration = _str_or_none(parsed.get("narration"))
    if not narration:
        raise AppError(502, "LLM_INVALID_SCHEMA", "模型未返回旁白", True)
    shot.narration = narration
    session.commit()
    return shot_to_read(shot)


@router.post("/shots/{shot_id}/prompt:generate", response_model=ShotRead)
def generate_shot_prompt(
    shot_id: str,
    payload: ShotPromptRequest,
    session: Session = Depends(get_db),
) -> ShotRead:
    shot = _get_shot_or_404(session, shot_id)
    project = _get_project_or_404(session, shot.project_id)
    all_items = session.scalars(
        select(SettingItem).where(SettingItem.project_id == shot.project_id)
    ).all()
    # 从 JSON 列读取引用，避免依赖 ShotRead 的转换。
    raw_ids = load_json_value(shot.character_ids_json)
    character_ids = {value for value in raw_ids if isinstance(value, str)} if isinstance(raw_ids, list) else set()
    characters = [item for item in all_items if item.id in character_ids]
    scenes = [item for item in all_items if item.id == shot.scene_id]
    system, user = build_shot_prompt_prompt(
        project=project,
        shot=shot,
        characters=characters,
        scenes=scenes,
        instruction=payload.instruction,
    )
    user = apply_generation_settings(user, session, project, payload.settings)
    parsed, _ = _generate_json(
        project_id=shot.project_id,
        session=session,
        endpoint="shots:prompt:generate",
        system=system,
        user=user,
        task="shot_prompt",
    )
    positive = _str_or_none(parsed.get("positive_prompt"))
    negative = _str_or_none(parsed.get("negative_prompt"))
    if not positive:
        raise AppError(502, "LLM_INVALID_SCHEMA", "模型未返回正向提示词", True)
    shot.positive_prompt = positive
    shot.negative_prompt = negative
    session.commit()
    return shot_to_read(shot)


@router.post("/shots/{shot_id}/split", response_model=ShotPairRead)
def split_shot(
    shot_id: str,
    payload: ShotSplitRequest,
    session: Session = Depends(get_db),
) -> ShotPairRead:
    shot = _get_shot_or_404(session, shot_id)
    siblings = session.scalars(
        select(Shot)
        .where(Shot.project_id == shot.project_id, Shot.order_index > shot.order_index)
        .order_by(Shot.order_index)
    ).all()
    for sibling in siblings:
        sibling.order_index += 1

    copy = Shot(
        project_id=shot.project_id,
        node_id=shot.node_id,
        order_index=shot.order_index + 1,
        narration=payload.narration
        if payload.narration is not None
        else shot.narration,
        visual_description=payload.visual_description
        if payload.visual_description is not None
        else shot.visual_description,
        shot_type=shot.shot_type,
        angle=shot.angle,
        composition=shot.composition,
        lighting=shot.lighting,
        mood=shot.mood,
        character_ids_json=shot.character_ids_json,
        scene_id=shot.scene_id,
        positive_prompt=shot.positive_prompt,
        negative_prompt=shot.negative_prompt,
        mode=shot.mode,
        continuity_note=shot.continuity_note,
    )
    session.add(copy)
    session.commit()
    return ShotPairRead(shots=[shot_to_read(shot), shot_to_read(copy)])


@router.post("/shots:merge", response_model=ShotRead)
def merge_shots(
    payload: ShotMergeRequest,
    session: Session = Depends(get_db),
) -> ShotRead:
    shots = [session.get(Shot, shot_id) for shot_id in payload.shot_ids]
    if any(shot is None for shot in shots):
        raise AppError(404, "SHOT_NOT_FOUND", "镜头不存在")
    first, second = sorted(shots, key=lambda shot: shot.order_index)  # type: ignore[arg-type]
    if first.project_id != second.project_id:
        raise AppError(422, "INVALID_MERGE", "只能合并同一项目的镜头")

    def joined(left: str | None, right: str | None) -> str | None:
        values = [value.strip() for value in (left, right) if value and value.strip()]
        return "\n".join(values) if values else None

    first.narration = joined(first.narration, second.narration)
    first.visual_description = joined(first.visual_description, second.visual_description)
    first.positive_prompt = joined(first.positive_prompt, second.positive_prompt)
    first.negative_prompt = joined(first.negative_prompt, second.negative_prompt)
    first.continuity_note = joined(first.continuity_note, second.continuity_note)
    project_id = first.project_id
    session.delete(second)
    session.flush()
    _renumber(session, project_id)
    session.commit()
    return shot_to_read(first)