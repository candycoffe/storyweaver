"""视觉设定 API：人物/场景/道具 CRUD、AI 生成与参考图上传（设计说明 2.3 / 5.3）。"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any
from uuid import uuid4

from fastapi import APIRouter, Depends, File, Query, UploadFile, status
from sqlalchemy import select, update
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_db
from app.deps import get_current_user
from app.errors import AppError
from app.llm import LLMService, build_provider
from app.llm.context import build_setting_prompt
from app.llm.shot_context import setting_evidence
from app.path_service import compute_active_path
from app.llm.generation_settings import apply_generation_settings
from app.models import Project, SettingItem, Shot, utc_now_iso
from app.schemas import (
    GenerationMeta,
    ReferenceDeleteRead,
    ReferenceShotRef,
    SettingAIFields,
    SettingApplyRead,
    SettingApplyRequest,
    SettingBulkItem,
    SettingBulkRequest,
    SettingBulkResult,
    SettingBulkSkipped,
    SettingCandidateList,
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
    row_revision,
)
from app.services import accounts, attachments
from app.services.setting_derive import (
    derive_candidates,
    existing_index,
    normalize_name,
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


def _get_item_or_404(session: Session, item_id: str, current: accounts.CurrentUser) -> SettingItem:
    item = session.get(SettingItem, item_id)
    if item is None:
        raise AppError(404, "SETTING_ITEM_NOT_FOUND", "设定卡不存在")
    project = session.get(Project, item.project_id)
    if project is None or (not current.is_admin and project.user_id != current.id):
        raise AppError(404, "SETTING_ITEM_NOT_FOUND", "设定卡不存在")
    return item


_AI_COLUMNS = {
    "description": "description", "appearance": "appearance", "outfit": "outfit",
    "three_view_prompt": "three_view_prompt", "traits": "traits_json",
    "view_prompts": "view_prompts_json", "tags": "tags_json",
}
_JSON_AI = {"traits", "view_prompts", "tags"}


def _snapshot(item: SettingItem) -> dict[str, Any]:
    return {column.key: getattr(item, column.key) for column in SettingItem.__table__.columns}


def _fingerprint(snapshot: dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps(snapshot, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def _cas_apply(session: Session, snapshot: dict[str, Any], values: dict[str, Any]) -> SettingApplyRead:
    """Atomic compare-and-swap on all stored columns, including same-second edits.

    Only AI-owned columns are written. Never restore references, lock words or
    other fields from a stale client snapshot.
    """
    changed = {key: value for key, value in values.items() if snapshot[key] != value}
    if changed:
        changed["updated_at"] = datetime.now(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")
        try:
            result = session.execute(update(SettingItem).where(*[
                getattr(SettingItem, key) == value for key, value in snapshot.items()
            ]).values(**changed).execution_options(synchronize_session=False))
        except OperationalError as exc:
            session.rollback()
            if "locked" in str(exc).lower() or "busy" in str(exc).lower():
                raise AppError(409, "SETTING_PREVIEW_STALE", "设定卡正在变化，请重新检查") from exc
            raise
        if result.rowcount != 1:
            session.rollback()
            raise AppError(409, "SETTING_PREVIEW_STALE", "设定卡已变化，请重新生成或检查当前修改")
    else:
        # No-op still must verify the observed card before responding.
        latest = session.get(SettingItem, snapshot["id"], populate_existing=True)
        if latest is None or _snapshot(latest) != snapshot:
            raise AppError(409, "SETTING_PREVIEW_STALE", "设定卡已变化，请重新检查")
    previous = setting_item_to_read(SettingItem(**snapshot)).model_dump()
    next_values = {**snapshot, **changed}
    item = setting_item_to_read(SettingItem(**next_values))
    visual_dependencies={"description","appearance","outfit","traits_json","view_prompts_json","three_view_prompt"}
    if visual_dependencies.intersection(changed):
        from app.services.shot_prompt_state import invalidate_project_prompts
        invalidate_project_prompts(session,snapshot["project_id"],setting_id=snapshot["id"],
                                  old_lock_words=load_json_value(snapshot["lock_words_json"]))
    session.commit()
    return SettingApplyRead(item=item, fingerprint=_fingerprint(next_values),
                            previous_fields=SettingAIFields(**previous))


@router.post("/setting-items/{item_id}/apply-preview", response_model=SettingApplyRead)
def apply_setting_preview(
    item_id: str, payload: SettingApplyRequest, session: Session = Depends(get_db),
    current: accounts.CurrentUser = Depends(get_current_user),
) -> SettingApplyRead:
    item = _get_item_or_404(session, item_id, current)
    snapshot = _snapshot(item)
    if _fingerprint(snapshot) != payload.base_fingerprint:
        raise AppError(409, "SETTING_PREVIEW_STALE", "设定卡已变化，请重新生成或检查当前修改")
    fields = payload.fields.model_dump(exclude_unset=True)
    if not fields:
        raise AppError(422, "SETTING_PREVIEW_EMPTY", "请至少选择一项")
    # Normal adoption never removes author-maintained alias/tag entries.
    # Explicit undo restores only the selected AI fields under a fresh CAS.
    if not payload.undo:
        if "traits" in fields:
            old = load_json_value(snapshot["traits_json"])
            new = fields["traits"] or {}
            if isinstance(old, dict) and isinstance(old.get("aliases"), list):
                new = {**new, "aliases": list(dict.fromkeys(
                    alias for alias in [*old["aliases"], *(new.get("aliases") if isinstance(new.get("aliases"), list) else [])]
                    if isinstance(alias, str) and alias.strip()
                ))}
            fields["traits"] = new
        if "tags" in fields:
            old_tags = load_json_value(snapshot["tags_json"])
            fields["tags"] = list(dict.fromkeys(
                tag for tag in [*(old_tags if isinstance(old_tags, list) else []), *(fields["tags"] or [])]
                if isinstance(tag, str) and tag.strip()
            ))
    values = {_AI_COLUMNS[key]: dump_json_value(value) if key in _JSON_AI else value
              for key, value in fields.items()}
    return _cas_apply(session, snapshot, values)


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
        # 之前这里硬编码成 "[]"，创建时传的参考图被直接丢弃——
        # 后果是参考图绑定永远是空的，交接包也就永远没有图可贴。
        reference_images_json=dump_json_value(
            [image.model_dump() for image in (payload.reference_images or [])]
        ),
        lock_words_json=dump_json_value(
            [word.model_dump() for word in (payload.lock_words or [])]
        ),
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
    current: accounts.CurrentUser = Depends(get_current_user),
    expected_revision: str | None = Query(default=None,min_length=64,max_length=64),
) -> SettingItemRead:
    item = _get_item_or_404(session, item_id, current)
    if expected_revision is not None:
        session.execute(update(SettingItem).where(SettingItem.id == item.id)
            .values(updated_at=SettingItem.updated_at).execution_options(synchronize_session=False))
        session.refresh(item)
        if row_revision(item) != expected_revision:
            raise AppError(409,"SETTING_STALE","设定卡已被修改；保留草稿，核对最新版后再保存。")
    data: dict[str, Any] = payload.model_dump(exclude_unset=True)
    from app.services.shot_prompt_state import invalidate_project_prompts
    before_revision = row_revision(item)
    old_lock_words = load_json_value(item.lock_words_json)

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
    if "reference_images" in data:
        item.reference_images_json = dump_json_value(data.pop("reference_images") or [])
    if "lock_words" in data:
        words = data.pop("lock_words") or []
        item.lock_words_json = dump_json_value(words)
    if "tags" in data:
        item.tags_json = dump_json_value(data.pop("tags"))

    if row_revision(item) != before_revision:
        invalidate_project_prompts(session,item.project_id,setting_id=item.id,old_lock_words=old_lock_words)
    session.commit()
    return setting_item_to_read(item)


@router.delete("/setting-items/{item_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_setting_item(
    item_id: str,
    session: Session = Depends(get_db),
    current: accounts.CurrentUser = Depends(get_current_user),
) -> None:
    item = _get_item_or_404(session, item_id, current)
    from app.services.shot_prompt_state import invalidate_project_prompts
    invalidate_project_prompts(session,item.project_id,setting_id=item.id,old_lock_words=load_json_value(item.lock_words_json))
    session.delete(item)
    session.commit()


@router.get(
    "/projects/{project_id}/setting-items:derive",
    response_model=SettingCandidateList,
)
def derive_setting_candidates(
    project_id: str,
    active_path_only: bool = False,
    session: Session = Depends(get_db),
) -> SettingCandidateList:
    """从台账推导建卡候选（只读，不落库）。

    纯代码聚合，不产生 LLM 调用：台账的 `subject_type` / `subject_name`
    已经是 `ledger:extract` 的输出，「理解」这一步不需要再做一遍。
    """
    project = _get_project_or_404(session, project_id)
    path_ids = {item.id for item in compute_active_path(session, project_id)} if active_path_only else None
    items, stats = derive_candidates(session, project, path_ids=path_ids)
    return SettingCandidateList(items=items, stats=stats)


@router.post(
    "/projects/{project_id}/setting-items:bulk",
    response_model=SettingBulkResult,
)
def bulk_create_setting_items(
    project_id: str,
    payload: SettingBulkRequest,
    session: Session = Depends(get_db),
) -> SettingBulkResult:
    """批量建空壳卡：只写 type + name，其余字段留空。

    返回 200 而非 201：这是混合结果的批量操作，`created` 可能为空。
    """
    _get_project_or_404(session, project_id)

    # 事务内重新读一次已有卡：不能信任前端传来的勾选结果，也不能信任
    # 几秒前的 derive 结果（期间可能有人手工建了同名卡）。
    existing = existing_index(session, project_id)

    created: list[SettingItem] = []
    skipped: list[SettingBulkSkipped] = []
    seen: set[str] = set()
    for row in payload.items:
        key = normalize_name(row.name)
        if key in existing:
            skipped.append(
                SettingBulkSkipped(name=row.name, reason="DUPLICATE_EXISTING")
            )
            continue
        if key in seen:
            skipped.append(
                SettingBulkSkipped(name=row.name, reason="DUPLICATE_IN_REQUEST")
            )
            continue
        seen.add(key)
        item = SettingItem(
            project_id=project_id,
            type=row.type,
            name=row.name,
            # 其余字段全部留空：锁词、描述、参考图由人按镜头需要补。
            # 刻意不写 role/description/appearance——写空串会让前端
            # 「未填」判断失效，也会让「看起来填过了」误导人。
        )
        session.add(item)
        created.append(item)

    # 单事务：失败全回滚，不出现「建了 40 张然后报错」。
    session.commit()
    return SettingBulkResult(
        created=[setting_item_to_read(item) for item in created],
        skipped=skipped,
    )


@router.post(
    "/setting-items/{item_id}/generate",
    response_model=SettingGenerateRead,
)
def generate_setting_item(
    item_id: str,
    payload: SettingGenerateRequest,
    session: Session = Depends(get_db),
    current: accounts.CurrentUser = Depends(get_current_user),
) -> SettingGenerateRead:
    """生成描述与视图提示词并写回设定卡（设计说明 2.3 / 7）。"""
    item = _get_item_or_404(session, item_id, current)
    snapshot = _snapshot(item)
    base_item = setting_item_to_read(item)
    project = _get_project_or_404(session, item.project_id)
    path = compute_active_path(session, project.id)
    system, user = build_setting_prompt(
        project=project, item=item, instruction=payload.instruction,
        evidence=setting_evidence(item, path),
    )
    user = apply_generation_settings(
        user, session, project, payload.settings, allowed_node_ids=set()
    )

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

    item = SettingItem(**snapshot)  # transient proposal; not attached to ORM session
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

    if payload.preview:
        proposed = setting_item_to_read(item)
    else:
        proposed = _cas_apply(session, snapshot, {
            column: getattr(item, column) for column in _AI_COLUMNS.values()
        }).item
    return SettingGenerateRead(
        item=proposed,
        preview=payload.preview,
        base_item=base_item if payload.preview else None,
        base_fingerprint=_fingerprint(snapshot) if payload.preview else None,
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
    current: accounts.CurrentUser = Depends(get_current_user),
) -> SettingItemRead:
    """上传参考图（jpg/png/webp，≤5MB，最多 3 张）。"""
    item = _get_item_or_404(session, item_id, current)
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


@router.delete(
    "/setting-items/{item_id}/references/{filename}",
    response_model=ReferenceDeleteRead,
)
def delete_reference_image(
    item_id: str,
    filename: str,
    force: bool = Query(default=False),
    session: Session = Depends(get_db),
    current: accounts.CurrentUser = Depends(get_current_user),
) -> ReferenceDeleteRead:
    """删掉设定卡上的一张参考图（数据库引用 + 磁盘文件）。

    方案 §9.3「补参考图删除入口」。三道不能省的护栏：

    1. **被镜头引用时默认拒绝**。分镜的贴图顺序是要交给别人的东西，
       删图顺带解除绑定等于改交付内容，必须让人明确点头（`force=true`）。
    2. **已锁定的镜头不参与**。锁定是「这镜我审过了，别再动」的承诺，
       要删图先解锁，不给 `force` 开后门。
    3. **先提交数据库、再删磁盘**。反过来一旦事务回滚，就会留下指向已删
       文件的引用，交接包与导出会静默少一张图。
    """
    item = _get_item_or_404(session, item_id, current)
    if "/" in filename or "\\" in filename or filename in ("", ".", ".."):
        raise AppError(422, "INVALID_FILENAME", "文件名不合法", False)

    raw_refs = load_json_value(item.reference_images_json)
    refs: list[dict[str, Any]] = (
        [value for value in raw_refs if isinstance(value, dict)]
        if isinstance(raw_refs, list)
        else []
    )
    index = next(
        (
            position
            for position, ref in enumerate(refs)
            if PurePosixPath(str(ref.get("path") or "")).name == filename
        ),
        None,
    )
    if index is None:
        raise AppError(
            404, "REFERENCE_NOT_FOUND", "这张参考图不在该设定卡上", False
        )

    raw_path = str(refs[index].get("path") or "")
    # 外部 URL 归一化不出来 → 只清引用，不碰磁盘。
    relative = attachments.normalize_reference(raw_path)
    # 只删「这张卡自己上传的」文件：路径必须落在本卡目录下。
    # 否则卡上存着别的卡/别的项目的 `/uploads/...` 路径时（脏数据：手工 PATCH、
    # 旧备份都可能留下），按后两段推出来的相对路径会指到本项目下同名的
    # 另一个文件上去——删的是这张卡的引用，丢的是别人的图。
    owns_file = raw_path.startswith(f"/uploads/{item.project_id}/{item.id}/")

    referencing: list[tuple[Shot, list[dict[str, Any]]]] = []
    if relative is not None:
        shots = session.scalars(
            select(Shot).where(Shot.project_id == item.project_id)
        ).all()
        for shot in shots:
            raw_bindings = load_json_value(shot.reference_bindings_json)
            bindings = (
                [value for value in raw_bindings if isinstance(value, dict)]
                if isinstance(raw_bindings, list)
                else []
            )
            if any(
                attachments.normalize_reference(str(binding.get("image") or ""))
                == relative
                for binding in bindings
            ):
                referencing.append((shot, bindings))

    if referencing and not force:
        raise AppError(
            409,
            "REFERENCE_IN_USE",
            f"这张图被 {len(referencing)} 个镜头引用，删除会同时解除这些绑定",
            False,
            details={
                "shots": [
                    {"id": shot.id, "order_index": shot.order_index}
                    for shot, _ in referencing
                ]
            },
        )

    locked = [shot for shot, _ in referencing if shot.approved_at]
    if locked:
        raise AppError(
            409,
            "SHOT_LOCKED",
            f"有 {len(locked)} 个镜头已锁定，先解锁再删这张图",
            False,
            details={
                "shots": [
                    {"id": shot.id, "order_index": shot.order_index}
                    for shot in locked
                ]
            },
        )

    unbound: list[ReferenceShotRef] = []
    for shot, bindings in referencing:
        remaining = [
            binding
            for binding in bindings
            if attachments.normalize_reference(str(binding.get("image") or ""))
            != relative
        ]
        # 贴图顺序要补齐：交接包里「按 1、2、3 贴」，留空洞就说不清了
        # （与 `DELETE /shots/{id}/bindings/{index}` 同一套规则）。
        for order, binding in enumerate(remaining, start=1):
            binding["order"] = order
        shot.reference_bindings_json = dump_json_value(remaining)
        unbound.append(ReferenceShotRef(id=shot.id, order_index=shot.order_index))

    refs.pop(index)
    item.reference_images_json = dump_json_value(refs)
    session.commit()

    removed_file = False
    if relative is not None and owns_file:
        removed_file, _ = attachments.remove_file(item.project_id, relative)

    return ReferenceDeleteRead(
        item=setting_item_to_read(item),
        removed_file=removed_file,
        unbound_shots=unbound,
    )
