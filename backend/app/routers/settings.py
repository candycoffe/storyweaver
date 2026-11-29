"""设定集 API：人物/场景/道具 CRUD、AI 生成与参考图上传（设计说明 2.3 / 5.3）。"""

from __future__ import annotations

from pathlib import Path
from typing import Any
from uuid import uuid4

from fastapi import APIRouter, Depends, File, Query, UploadFile, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_db
from app.errors import AppError
from app.llm import LLMService, build_provider
from app.llm.context import build_setting_prompt
from app.llm.generation_settings import apply_generation_settings
from app.models import Project, SettingItem, utc_now_iso
from app.schemas import (
    GenerationMeta,
    SettingGenerateRead,
    SettingGenerateRequest,
    SettingItemCreate,
    SettingItemList,
    SettingItemRead,
    SettingItemUpdate,
    SettingType,
    dump_json_value,
    load_json_value,
    setting_item_to_read,
)

router = APIRouter(tags=["settings"])

MAX_REFERENCE_IMAGES = 3
MAX_REFERENCE_BYTES = 5 * 1024 * 1024
ALLOWED_IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".webp"}
CONTENT_TYPE_SUFFIXES = {
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
}


def _get_project_or_404(session: Session, project_id: str) -> Project:
    project = session.get(Project, project_id)
    if project is None:
        raise AppError(404, "PROJECT_NOT_FOUND", "项目不存在")
    return project


def _get_item_or_404(session: Session, item_id: str) -> SettingItem:
    item = session.get(SettingItem, item_id)
    if item is None:
        raise AppError(404, "SETTING_ITEM_NOT_FOUND", "设定卡不存在")
    return item


@router.get("/projects/{project_id}/setting-items", response_model=SettingItemList)
def list_setting_items(
    project_id: str,
    item_type: SettingType | None = Query(default=None, alias="type"),
    session: Session = Depends(get_db),
) -> SettingItemList:
    _get_project_or_404(session, project_id)
    query = select(SettingItem).where(SettingItem.project_id == project_id)
    if item_type is not None:
        query = query.where(SettingItem.type == item_type)
    rows = session.scalars(
        query.order_by(SettingItem.type, SettingItem.created_at, SettingItem.id)
    ).all()
    return SettingItemList(
        items=[setting_item_to_read(row) for row in rows],
        total=len(rows),
    )


@router.post(
    "/projects/{project_id}/setting-items",
    response_model=SettingItemRead,
    status_code=status.HTTP_201_CREATED,
)
def create_setting_item(
    project_id: str,
    payload: SettingItemCreate,
    session: Session = Depends(get_db),
) -> SettingItemRead:
    _get_project_or_404(session, project_id)
    item = SettingItem(
        project_id=project_id,
        type=payload.type,
        name=payload.name,
        role=payload.role,
        description=payload.description,
        appearance=payload.appearance,
        outfit=payload.outfit,
        traits_json=dump_json_value(payload.traits),
        three_view_prompt=payload.three_view_prompt,
        view_prompts_json=dump_json_value(payload.view_prompts),
        reference_images_json="[]",
        tags_json=dump_json_value(payload.tags),
    )
    session.add(item)
    session.commit()
    return setting_item_to_read(item)


@router.patch("/setting-items/{item_id}", response_model=SettingItemRead)
def update_setting_item(
    item_id: str,
    payload: SettingItemUpdate,
    session: Session = Depends(get_db),
) -> SettingItemRead:
    item = _get_item_or_404(session, item_id)
    data: dict[str, Any] = payload.model_dump(exclude_unset=True)

    for field in ("type", "name"):
        if field in data and data[field] is None:
            raise AppError(422, "VALIDATION_ERROR", "该字段不能为空")

    if "type" in data:
        item.type = data.pop("type")
    if "name" in data:
        item.name = data.pop("name")
    for field in ("role", "description", "appearance", "outfit", "three_view_prompt"):
        if field in data:
            setattr(item, field, data.pop(field))
    if "traits" in data:
        item.traits_json = dump_json_value(data.pop("traits"))
    if "view_prompts" in data:
        item.view_prompts_json = dump_json_value(data.pop("view_prompts"))
    if "tags" in data:
        item.tags_json = dump_json_value(data.pop("tags"))

    session.commit()
    return setting_item_to_read(item)


@router.delete("/setting-items/{item_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_setting_item(
    item_id: str,
    session: Session = Depends(get_db),
) -> None:
    item = _get_item_or_404(session, item_id)
    session.delete(item)
    session.commit()


@router.post(
    "/setting-items/{item_id}/generate",
    response_model=SettingGenerateRead,
)
def generate_setting_item(
    item_id: str,
    payload: SettingGenerateRequest,
    session: Session = Depends(get_db),
) -> SettingGenerateRead:
    """生成描述与视图提示词并写回设定卡（设计说明 2.3 / 7）。"""
    item = _get_item_or_404(session, item_id)
    project = _get_project_or_404(session, item.project_id)
    system, user = build_setting_prompt(
        project=project, item=item, instruction=payload.instruction
    )
    user = apply_generation_settings(user, session, project, payload.settings)

    settings = get_settings()
    provider = build_provider(settings)
    try:
        service = LLMService(
            provider=provider,
            session=session,
            project_id=item.project_id,
            max_output_tokens=settings.max_output_tokens,
        )
        parsed, result = service.generate_json(
            endpoint="setting-items:generate",
            system=system,
            user=user,
            task="setting_item",
        )
    finally:
        close = getattr(provider, "close", None)
        if callable(close):
            close()

    if not isinstance(parsed, dict):
        raise AppError(502, "LLM_INVALID_SCHEMA", "模型返回的结构不是对象", True)

    applied = 0
    for field in ("description", "appearance", "outfit", "three_view_prompt"):
        value = parsed.get(field)
        if isinstance(value, str) and value.strip():
            setattr(item, field, value.strip())
            applied += 1
    traits = parsed.get("traits")
    if isinstance(traits, dict):
        existing_traits = load_json_value(item.traits_json)
        existing_traits = (
            existing_traits if isinstance(existing_traits, dict) else {}
        )
        merged_traits = {**existing_traits, **traits}
        # aliases 是台账冲突检测的实体来源之一，模型没返回时必须保留旧值；
        # 返回了就取并集，避免生成一次抹掉手工维护的别名。
        old_aliases = existing_traits.get("aliases")
        new_aliases = traits.get("aliases")
        if isinstance(old_aliases, list):
            merged_aliases = [
                alias
                for alias in old_aliases
                if isinstance(alias, str) and alias.strip()
            ]
            if isinstance(new_aliases, list):
                for alias in new_aliases:
                    if (
                        isinstance(alias, str)
                        and alias.strip()
                        and alias not in merged_aliases
                    ):
                        merged_aliases.append(alias)
            merged_traits["aliases"] = merged_aliases
        item.traits_json = dump_json_value(merged_traits)
        applied += 1
    view_prompts = parsed.get("view_prompts")
    if isinstance(view_prompts, dict):
        item.view_prompts_json = dump_json_value(view_prompts)
        applied += 1
    tags = parsed.get("tags")
    if isinstance(tags, list):
        existing_tags = load_json_value(item.tags_json)
        existing_tags = existing_tags if isinstance(existing_tags, list) else []
        merged_tags: list[str] = []
        for tag in [*existing_tags, *tags]:
            if isinstance(tag, str) and tag.strip() and tag not in merged_tags:
                merged_tags.append(tag)
        item.tags_json = dump_json_value(merged_tags)
        applied += 1

    if applied == 0:
        raise AppError(502, "LLM_INVALID_SCHEMA", "模型未返回可用的设定字段", True)

    session.commit()
    return SettingGenerateRead(
        item=setting_item_to_read(item),
        meta=GenerationMeta(
            model=result.model,
            prompt_tokens=result.prompt_tokens,
            completion_tokens=result.completion_tokens,
        ),
    )


@router.post(
    "/setting-items/{item_id}/references",
    response_model=SettingItemRead,
    status_code=status.HTTP_201_CREATED,
)
async def upload_reference_image(
    item_id: str,
    file: UploadFile = File(...),
    session: Session = Depends(get_db),
) -> SettingItemRead:
    """上传参考图（jpg/png/webp，≤5MB，最多 3 张）。"""
    item = _get_item_or_404(session, item_id)
    raw_refs = load_json_value(item.reference_images_json)
    refs: list[dict[str, Any]] = (
        [value for value in raw_refs if isinstance(value, dict)]
        if isinstance(raw_refs, list)
        else []
    )
    if len(refs) >= MAX_REFERENCE_IMAGES:
        raise AppError(400, "TOO_MANY_REFERENCES", "参考图最多 3 张", False)

    suffix = Path(file.filename or "").suffix.lower()
    if suffix not in ALLOWED_IMAGE_SUFFIXES:
        suffix = CONTENT_TYPE_SUFFIXES.get(file.content_type or "", "")
    if not suffix:
        raise AppError(415, "UNSUPPORTED_IMAGE_TYPE", "只支持 jpg/png/webp", False)

    content = await file.read()
    if not content:
        raise AppError(422, "EMPTY_FILE", "上传文件为空", False)
    if len(content) > MAX_REFERENCE_BYTES:
        raise AppError(413, "IMAGE_TOO_LARGE", "单张参考图不能超过 5MB", False)

    settings = get_settings()
    target_dir = Path(settings.upload_dir) / item.project_id / item.id
    target_dir.mkdir(parents=True, exist_ok=True)
    stored_name = f"{uuid4().hex}{suffix}"
    (target_dir / stored_name).write_bytes(content)

    refs.append(
        {
            "path": f"/uploads/{item.project_id}/{item.id}/{stored_name}",
            "name": file.filename or stored_name,
            "uploaded_at": utc_now_iso(),
        }
    )
    item.reference_images_json = dump_json_value(refs)
    session.commit()
    return setting_item_to_read(item)