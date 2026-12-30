"""分镜 API（设计说明 2.4 / 5.4）。"""

from __future__ import annotations

from typing import Any
import hashlib
import json

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_db
from app.errors import AppError
from app.llm import LLMService, build_provider
from app.llm.generation_settings import apply_generation_settings
from app.llm.context import (
    build_narration_prompt,
    build_shots_prompt,
)
from app.llm.prompt_assembler import BLOCK_ORDER, assemble_shot
from app.llm.shot_options import BEATS
from app.models import Node, Project, SettingItem, Shot, ShotPlanJob, utc_now_iso
from app.path_service import compute_active_path, compute_path_to_node
from app.services import shot_plan_job
from app.services.reference_binding import derive_bindings
from app.services.shot_check import Report, check_shots, needs_review
from app.schemas import (
    GenerationMeta,
    NarrationRewriteRequest,
    NarrationApplyRequest,
    ShotCreate,
    ShotGenerateRead,
    ShotGenerateRequest,
    ShotList,
    ShotLockRequest,
    ShotLockResult,
    ShotMergeRequest,
    ShotPairRead,
    ShotChecks,
    ShotChecksRead,
    ShotBindingAdd,
    ShotIssue,
    ShotPlanJobRead,
    ShotPlanRequest,
    ShotPromptRequest,
    ShotRead,
    ShotReorderRequest,
    ShotSplitRequest,
    ShotUpdate,
    dump_json_value,
    load_json_value,
    shot_to_read,
    project_revision,
    row_revision,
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


def _require_active_leaf(path_ids: list[str], expected_active_leaf: str | None) -> None:
    """The node ID is the exact leaf of an immutable-parent story path.

    Empty string means the author's displayed path had no selected nodes.
    None preserves the historical API contract for old direct callers.
    """
    if expected_active_leaf is not None and expected_active_leaf != (path_ids[-1] if path_ids else ""):
        raise AppError(409, "PLAN_PATH_CHANGED", "活动路径已变化，当前操作未执行；请刷新并核对当前路径。")


def _guarded_path(
    session: Session, project_id: str, expected_active_leaf: str | None, *, write: bool = False,
) -> list[str]:
    if write and expected_active_leaf is not None:
        # Serialize selection versus branch-sensitive mutation. The no-op
        # UPDATE takes SQLite's write lock without changing project revision.
        session.execute(update(Project).where(Project.id == project_id)
                        .values(updated_at=Project.updated_at))
        session.expire_all()
    path_ids = shot_plan_job.active_shot_ids(session, project_id)
    _require_active_leaf(path_ids, expected_active_leaf)
    return path_ids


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


def _settings_maps(
    session: Session, project_id: str
) -> tuple[dict[str, SettingItem], dict[str, SettingItem], dict[str, list[dict[str, Any]]]]:
    """一次查出角色/场景/锁定词，供门禁使用。"""
    items = session.scalars(
        select(SettingItem).where(SettingItem.project_id == project_id)
    ).all()
    characters = {item.id: item for item in items if item.type == "character"}
    scenes = {item.id: item for item in items if item.type == "scene"}
    locks: dict[str, list[dict[str, Any]]] = {}
    for item in items:
        raw = load_json_value(getattr(item, "lock_words_json", None))
        if isinstance(raw, list) and raw:
            locks[item.id] = [entry for entry in raw if isinstance(entry, dict)]
    return characters, scenes, locks


def run_project_checks(
    session: Session, project: Project, *, legacy: bool = False,
    path_ids: list[str] | None = None,
) -> tuple[Report, dict[str, ShotChecks]]:
    """对当前路径（含共享未绑定镜头）跑门禁；返回总报告与逐镜结果。

    `legacy` 由调用方给：项目里存在没有装配块的老镜头时，E04/E05/E06
    降级为警告，避免老项目一打开就满屏红点。
    """
    if path_ids is None:
        path_ids = shot_plan_job.active_shot_ids(session, project.id)
    rows = shot_plan_job.scoped_shots(session, project.id, path_ids)
    characters, scenes, locks = _settings_maps(session, project.id)

    enriched: list[dict[str, Any]] = []
    for row in rows:
        payload = shot_to_read(row).model_dump()
        enriched.append(payload)

    if not legacy:
        legacy = any(
            not _truthy_blocks(item.get("prompt_blocks")) for item in enriched
        )

    report = check_shots(
        shots=enriched,
        path_node_ids=path_ids,
        characters=characters,
        scenes=scenes,
        locks_by_item=locks,
        legacy=legacy,
    )
    by_shot: dict[str, ShotChecks] = {}
    for shot_id, issues in report.by_shot().items():
        if not shot_id:
            continue
        errors = sum(1 for issue in issues if issue.level == "error")
        warnings = sum(1 for issue in issues if issue.level == "warning")
        by_shot[shot_id] = ShotChecks(
            needs_review=errors > 0,
            errors=errors,
            warnings=warnings,
            issues=[ShotIssue.model_validate(issue.as_dict()) for issue in issues],
            revision=project.updated_at,
        )
    return report, by_shot


def _truthy_blocks(value: Any) -> bool:
    return isinstance(value, dict) and any(
        (bool(item) if not isinstance(item, str) else bool(item.strip()))
        for item in value.values()
    )


def persist_checks(session: Session, checks: dict[str, ShotChecks]) -> None:
    """把逐镜结果写回 shots.checks_json；空结果也写，便于前端清掉旧红点。"""
    from app.models import utc_now_iso

    stamped = utc_now_iso()
    for shot_id, payload in checks.items():
        row = session.get(Shot, shot_id)
        if row is None:
            continue
        data = payload.model_dump()
        data["checked_at"] = data.get("checked_at") or stamped
        row.checks_json = dump_json_value(data)


@router.get("/projects/{project_id}/shots", response_model=ShotList)
def list_shots(
    project_id: str, current_path: bool = False, expected_active_leaf: str | None = None,
    session: Session = Depends(get_db),
) -> ShotList:
    _get_project_or_404(session, project_id)
    path_ids = _guarded_path(session, project_id, expected_active_leaf) if (
        current_path or expected_active_leaf is not None) else None
    rows = shot_plan_job.scoped_shots(session, project_id, path_ids)
    return ShotList(items=[shot_to_read(row) for row in rows], total=len(rows))


def _session_factory(session: Session) -> Any:
    """给后台任务用的会话工厂，指向**当前请求实际使用的数据库**。

    后台线程不能复用请求的 Session（跨线程不安全），但必须打同一个库。
    这里从请求 Session 的绑定引擎现造一个工厂：测试把 `get_db` 覆盖到
    临时库时，后台任务自然跟着落到临时库，不会污染真实数据。
    """
    from sqlalchemy.orm import sessionmaker

    bind = session.get_bind()
    return sessionmaker(bind=bind, autoflush=False, expire_on_commit=False)


@router.post(
    "/projects/{project_id}/shots:plan",
    response_model=ShotPlanJobRead,
    status_code=status.HTTP_202_ACCEPTED,
)
def plan_shots(
    project_id: str,
    payload: ShotPlanRequest,
    expected_active_leaf: str | None = None,
    session: Session = Depends(get_db),
) -> ShotPlanJobRead:
    """创建后台拆镜任务；立即返回 job_id，前端轮询进度。

    为什么必须后台：3 节点/批最坏约 45s，5 节点/批会到 67.5s 直接超过
    `llm_timeout_seconds=60`；同步接口在长路径上必然超时。
    """
    project = _get_project_or_404(session, project_id)
    # 同一作品只有一个活动拆镜任务；重载或并发点击复用它，不再增加模型调用。
    session.execute(update(Project).where(Project.id == project_id).values(updated_at=Project.updated_at))
    path_nodes = compute_active_path(session, project_id)
    path_ids = [node.id for node in path_nodes]
    _require_active_leaf(path_ids, expected_active_leaf)
    if not path_nodes:
        raise AppError(409, "EMPTY_PATH", "当前路径没有节点，先写正文再拆镜")
    existing = session.scalars(select(ShotPlanJob).where(
        ShotPlanJob.project_id == project_id, ShotPlanJob.status.in_(['pending', 'running']),
    ).order_by(ShotPlanJob.created_at.desc())).first()
    if existing is not None:
        if (load_json_value(existing.path_json) or []) != path_ids:
            raise AppError(409, "PLAN_PATH_CHANGED", "另一条路径的拆镜任务尚未结束；请稍后重试。")
        session.commit()
        return _plan_job_read(existing)
    if payload.preview:
        recent = session.scalars(select(ShotPlanJob).where(ShotPlanJob.project_id==project_id)
                    .where(ShotPlanJob.path_json == dump_json_value(path_ids))
                    .order_by(ShotPlanJob.created_at.desc(), ShotPlanJob.id.desc()).limit(20)).all()
        for item in recent:
            if shot_plan_job.preview_info(item)[0] == "ready":
                session.commit()
                return _plan_job_read(item)

    job = shot_plan_job.create_job(
        session,
        project=project,
        path_nodes=path_nodes,
        replace_existing=payload.replace_existing,
        mode=payload.mode,
        instruction=payload.instruction,
        token_budget=payload.token_budget,
        preview=payload.preview,
    )
    session.commit()

    factory = _session_factory(session)
    shot_plan_job.submit_job(job.id, factory)
    return _plan_job_read(job)


@router.get("/shots-jobs/{job_id}", response_model=ShotPlanJobRead)
def get_plan_job(job_id: str, session: Session = Depends(get_db)) -> ShotPlanJobRead:
    job = session.get(ShotPlanJob, job_id)
    if job is None:
        raise AppError(404, "JOB_NOT_FOUND", "拆镜任务不存在")
    return _plan_job_read(job)


@router.get(
    "/projects/{project_id}/shots-jobs", response_model=list[ShotPlanJobRead]
)
def list_plan_jobs(
    project_id: str,
    limit: int = Query(default=10, ge=1, le=50),
    current_path: bool = False,
    expected_active_leaf: str | None = None,
    session: Session = Depends(get_db),
) -> list[ShotPlanJobRead]:
    _get_project_or_404(session, project_id)
    query = select(ShotPlanJob).where(ShotPlanJob.project_id == project_id)
    if current_path or expected_active_leaf is not None:
        query = query.where(ShotPlanJob.path_json == dump_json_value(
            _guarded_path(session, project_id, expected_active_leaf)))
    rows = session.scalars(query.order_by(ShotPlanJob.created_at.desc(), ShotPlanJob.id.desc())
                           .limit(limit)).all()
    return [_plan_job_read(job, include_preview=False) for job in rows]


@router.post("/shots-jobs/{job_id}/cancel", response_model=ShotPlanJobRead)
def cancel_plan_job(
    job_id: str, session: Session = Depends(get_db)
) -> ShotPlanJobRead:
    job = session.get(ShotPlanJob, job_id)
    if job is None:
        raise AppError(404, "JOB_NOT_FOUND", "拆镜任务不存在")
    shot_plan_job.cancel_job(session, job)
    return _plan_job_read(job)


@router.post("/shots-jobs/{job_id}/preview/{action}", response_model=ShotPlanJobRead)
def change_plan_preview(job_id: str, action: str, expected_active_leaf: str | None = None,
                        session: Session=Depends(get_db)) -> ShotPlanJobRead:
    if action not in {"apply","discard","undo"}:
        raise AppError(422,"PLAN_PREVIEW_ACTION","未知预览操作")
    job=session.get(ShotPlanJob,job_id)
    if job is None:
        raise AppError(404,"JOB_NOT_FOUND","拆镜任务不存在")
    if action in {"apply", "undo"} and expected_active_leaf is not None:
        _guarded_path(session, job.project_id, expected_active_leaf, write=True)
    return _plan_job_read(shot_plan_job.preview_action(session,job,action))


def _plan_job_read(job: ShotPlanJob, *, include_preview: bool=True) -> ShotPlanJobRead:
    return ShotPlanJobRead(
        id=job.id,
        project_id=job.project_id,
        status=job.status,
        total_batches=job.total_batches,
        completed_batches=job.completed_batches,
        total_shots=job.total_shots,
        tokens_used=job.tokens_used,
        token_budget=job.token_budget,
        needs_review=job.needs_review,
        last_error_code=job.last_error_code,
        last_error_message=job.last_error_message,
        started_at=job.started_at,
        heartbeat_at=job.heartbeat_at,
        created_at=job.created_at,
        finished_at=job.finished_at,
        preview_state=shot_plan_job.preview_info(job)[0],
        preview_shots=shot_plan_job.preview_info(job)[1] if include_preview else [],
        replace_existing=job.replace_existing,
    )


@router.get("/projects/{project_id}/shots/checks", response_model=ShotChecksRead)
def get_shot_checks(
    project_id: str,
    persist: bool = False,
    expected_active_leaf: str | None = None,
    session: Session = Depends(get_db),
) -> ShotChecksRead:
    """跑一次分镜门禁，返回总报告与逐镜结果。

    `persist=true` 时把结果写回 `shots.checks_json`；默认只读，
    便于前端打开检查面板时不产生写操作。
    """
    project = _get_project_or_404(session, project_id)
    path_ids = _guarded_path(session, project_id, expected_active_leaf, write=persist)
    report, by_shot = run_project_checks(session, project, path_ids=path_ids)
    if persist:
        persist_checks(session, by_shot)
        session.commit()
    rows = session.scalars(
        select(Shot.node_id).where(Shot.project_id == project_id)
    ).all()
    covered = len({node_id for node_id in rows if node_id in set(path_ids)})
    overall = ShotChecks(
        needs_review=bool(report.errors),
        errors=len(report.errors),
        warnings=len(report.warnings),
        issues=[ShotIssue.model_validate(issue.as_dict()) for issue in report.issues],
        revision=project.updated_at,
    )
    return ShotChecksRead(
        checks=overall,
        shots=by_shot,
        path_covered=covered,
        path_total=len(path_ids),
    )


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
        scene_no=payload.scene_no,
        beat=payload.beat,
        camera_motion=payload.camera_motion,
        focal_length=payload.focal_length,
        start_state=payload.start_state,
        end_state=payload.end_state,
    )
    session.add(shot)
    session.commit()
    return shot_to_read(shot)


@router.patch("/shots/{shot_id}", response_model=ShotRead)
def update_shot(
    shot_id: str,
    payload: ShotUpdate,
    session: Session = Depends(get_db),
    expected_revision: str | None = Query(default=None,min_length=64,max_length=64),
) -> ShotRead:
    shot = _get_shot_or_404(session, shot_id)
    if expected_revision is not None:
        session.execute(update(Shot).where(Shot.id == shot.id)
            .values(updated_at=Shot.updated_at).execution_options(synchronize_session=False))
        session.refresh(shot)
        if row_revision(shot) != expected_revision:
            raise AppError(409,"SHOT_STALE","镜头已被修改；保留草稿，核对最新版后再保存。")
    data: dict[str, Any] = payload.model_dump(exclude_unset=True)
    if "mode" in data and data["mode"] is None:
        raise AppError(422, "VALIDATION_ERROR", "镜头模式不能为空")
    # 已锁镜头不接受内容改动。放行会让「锁定后不可改」变成只锁了个标记，
    # 而锁定存在的意义正是阻止审过的内容被覆盖。
    if shot.approved_at and data:
        raise AppError(
            409,
            "SHOT_LOCKED",
            "该镜头已锁定，先解锁再改",
            False,
        )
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

    # An explicitly changed prompt is a new author-authored value; merely
    # resending an unchanged prompt from a full form does not refresh it.
    dependencies = {"narration","visual_description","shot_type","angle","composition",
                    "lighting","mood","character_ids_json","scene_id","continuity_note",
                    "camera_motion","focal_length","start_state","end_state","beat","node_id"}
    changed = any(key in data and data[key] != getattr(shot,key) for key in dependencies)
    manual_prompt = "positive_prompt" in data and data["positive_prompt"] != shot.positive_prompt
    blocks = load_json_value(shot.prompt_blocks_json)
    if manual_prompt:
        # A manually edited prompt no longer claims to be the old generated blocks.
        shot.prompt_blocks_json = None
    elif changed and (shot.positive_prompt or shot.negative_prompt):
        shot.prompt_blocks_json = dump_json_value({**(blocks if isinstance(blocks,dict) else {}),"_stale":True})
        shot.checks_json = None
    for field, value in data.items():
        setattr(shot, field, value)
    session.commit()
    return shot_to_read(shot)


@router.post("/shots/{shot_id}/bindings", response_model=ShotRead)
def add_shot_binding(
    shot_id: str,
    payload: ShotBindingAdd,
    session: Session = Depends(get_db),
) -> ShotRead:
    """手工给一镜加一张参考图。

    记成 `source=manual`：装配只覆盖推导出来的绑定，人工加的不动。
    否则用户每加一张图，下次装配就被清掉，等于这个功能不可用。
    """
    shot = _get_shot_or_404(session, shot_id)
    if shot.approved_at:
        raise AppError(409, "SHOT_LOCKED", "该镜头已锁定，先解锁再改绑定", False)

    item = session.get(SettingItem, payload.setting_item_id)
    if item is None or item.project_id != shot.project_id:
        raise AppError(422, "INVALID_SETTING", "设定卡不存在或不属于该项目")

    stored = load_json_value(getattr(shot, "reference_bindings_json", None))
    bindings = [entry for entry in (stored or []) if isinstance(entry, dict)]
    bindings.append(
        {
            "setting_item_id": item.id,
            "image": payload.image,
            "role": payload.role or item.type,
            "controls": payload.controls or [],
            "order": len(bindings) + 1,
            "source": "manual",
        }
    )
    shot.reference_bindings_json = dump_json_value(bindings)
    session.commit()
    return shot_to_read(shot)


@router.delete("/shots/{shot_id}/bindings/{image_index}", response_model=ShotRead)
def remove_shot_binding(
    shot_id: str,
    image_index: int,
    session: Session = Depends(get_db),
) -> ShotRead:
    """按位置删一张绑定，并把后续 `order` 补齐。

    `order` 是交接包里的贴图顺序，删了中间一张不重排会留下空洞，
    README 里「按顺序贴」就说不清了。
    """
    shot = _get_shot_or_404(session, shot_id)
    if shot.approved_at:
        raise AppError(409, "SHOT_LOCKED", "该镜头已锁定，先解锁再改绑定", False)

    stored = load_json_value(getattr(shot, "reference_bindings_json", None))
    bindings = [entry for entry in (stored or []) if isinstance(entry, dict)]
    if image_index < 0 or image_index >= len(bindings):
        raise AppError(422, "INVALID_BINDING_INDEX", "绑定序号超出范围")

    bindings.pop(image_index)
    for order, entry in enumerate(bindings, start=1):
        entry["order"] = order
    shot.reference_bindings_json = dump_json_value(bindings)
    session.commit()
    return shot_to_read(shot)


@router.post("/shots/{shot_id}/lock", response_model=ShotRead)
def lock_shot(shot_id: str, session: Session = Depends(get_db)) -> ShotRead:
    """锁定一镜：`approved_at` 非空即锁。

    为什么要锁：拆镜、装配、AI 改写都可能重跑，人工审过的镜头
    一旦被覆盖就白审了。锁定是「这镜我已经看过，别再动」的承诺。
    """
    shot = _get_shot_or_404(session, shot_id)
    if not shot.approved_at:
        shot.approved_at = utc_now_iso()
        session.commit()
    return shot_to_read(shot)


@router.post("/shots/{shot_id}/unlock", response_model=ShotRead)
def unlock_shot(
    shot_id: str,
    payload: ShotLockRequest | None = None,
    session: Session = Depends(get_db),
) -> ShotRead:
    """解锁一镜。必须显式 `confirm=true`——已锁镜头可能已经出过图。"""
    shot = _get_shot_or_404(session, shot_id)
    if not shot.approved_at:
        return shot_to_read(shot)
    if not (payload and payload.confirm):
        raise AppError(
            422,
            "UNLOCK_UNCONFIRMED",
            "解锁需要二次确认：这镜已审过，解锁后重生成会覆盖它",
            False,
        )
    shot.approved_at = None
    session.commit()
    return shot_to_read(shot)


@router.post(
    "/projects/{project_id}/shots:lock", response_model=ShotLockResult
)
def lock_project_shots(
    project_id: str,
    payload: ShotLockRequest | None = None,
    current_path: bool = False,
    expected_active_leaf: str | None = None,
    session: Session = Depends(get_db),
) -> ShotLockResult:
    """批量锁定整个项目里「可锁」的镜头。

    「可锁」= 有旁白 + 没有未解决的门禁 ERROR。把带 ERROR 的镜头
    一起锁掉，等于把问题钉死在库里，后续重生成也不再修它。
    """
    _get_project_or_404(session, project_id)
    path_ids = _guarded_path(session, project_id, expected_active_leaf, write=True) if (
        current_path or expected_active_leaf is not None) else None
    rows = shot_plan_job.scoped_shots(session, project_id, path_ids)

    locked_rows: list[Shot] = []
    skipped: list[str] = []
    now = utc_now_iso()
    for shot in rows:
        if shot.approved_at:
            continue
        checks = load_json_value(getattr(shot, "checks_json", None))
        has_blocking = isinstance(checks, dict) and (
            int(checks.get("errors") or 0) > 0
        )
        if has_blocking or not (shot.narration or "").strip():
            skipped.append(shot.id)
            continue
        shot.approved_at = now
        locked_rows.append(shot)

    if locked_rows:
        session.commit()
    return ShotLockResult(
        shots=[shot_to_read(shot) for shot in locked_rows],
        locked=len(locked_rows),
        skipped=skipped,
    )


@router.delete("/shots/{shot_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_shot(shot_id: str, expected_active_leaf: str | None = None,
                session: Session = Depends(get_db)) -> Response:
    shot = _get_shot_or_404(session, shot_id)
    if expected_active_leaf is not None:
        path_ids = _guarded_path(session, shot.project_id, expected_active_leaf, write=True)
        shot = _get_shot_or_404(session, shot_id)
        if shot.node_id is not None and shot.node_id not in path_ids:
            raise AppError(409, "PLAN_PATH_CHANGED", "所选镜头不属于当前路径，未删除；请刷新并核对。")
    if shot.approved_at:
        raise AppError(
            409,
            "SHOT_LOCKED",
            "该镜头已锁定，先解锁再删",
            False,
        )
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
    current_path: bool = False,
    expected_active_leaf: str | None = None,
    session: Session = Depends(get_db),
) -> ShotList:
    _get_project_or_404(session, project_id)
    current_path = current_path or expected_active_leaf is not None
    path_ids = _guarded_path(session, project_id, expected_active_leaf, write=True) if current_path else None
    rows = shot_plan_job.scoped_shots(session, project_id, path_ids)
    by_id = {row.id: row for row in rows}
    if len(payload.order) != len(rows) or set(payload.order) != set(by_id):
        raise AppError(422, "INVALID_ORDER",
                       "排序必须包含当前路径全部镜头" if current_path else "排序必须包含项目内全部镜头")
    # Reuse only the visible slots; never move hidden sibling shots.
    slots = [row.order_index for row in rows] if current_path else range(1, len(rows) + 1)
    for index, shot_id in zip(slots, payload.order):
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
    expected_active_leaf: str | None = None,
    session: Session = Depends(get_db),
) -> ShotGenerateRead:
    project = _get_project_or_404(session, project_id)
    if expected_active_leaf is not None:
        _guarded_path(session, project_id, expected_active_leaf, write=True)
    active_path = compute_active_path(session, project_id)
    if not active_path:
        raise AppError(422, "EMPTY_PATH", "当前路径为空，先在故事树里建一条路径", False)
    path_ids = [node.id for node in active_path]
    versions = {node.id: shot_plan_job._node_fingerprint(node) for node in active_path}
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
    user = apply_generation_settings(
        user, session, project, payload.settings,
        allowed_node_ids={node.id for node in active_path},
    )
    # The validated prompt and its source versions are now frozen. Release
    # the preflight lock before a slow external call; validate again at write.
    if expected_active_leaf is not None:
        session.commit()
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
        if raw.get("beat") is not None and raw["beat"] not in BEATS:
            raise AppError(502,"SHOT_BEAT_INVALID","模型返回非法节拍，未生成分镜。",True)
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

    # The synchronous compatibility endpoint must not apply generated data
    # with a different active path after the model has returned.
    session.execute(update(Project).where(Project.id == project_id)
                    .values(updated_at=Project.updated_at))
    session.expire_all()
    current_nodes = compute_active_path(session, project_id)
    if [node.id for node in current_nodes] != path_ids or any(
        versions[node.id] != shot_plan_job._node_fingerprint(node) for node in current_nodes
    ):
        raise AppError(409, "PLAN_SOURCE_CHANGED", "拆镜期间正文或活动路径已变化，原镜头保留。")
    existing = shot_plan_job.scoped_shots(session, project_id, path_ids)
    skipped_locked = [shot.id for shot in existing if shot.approved_at]
    if payload.replace_existing:
        for old in existing:
            if not old.approved_at:
                session.delete(old)
        session.flush()
    # Allocate project-wide unique order slots before placing generated shots.
    start_index = max((r.order_index for r in shot_plan_job.scoped_shots(session, project_id)), default=0)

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
    session.flush()
    shot_plan_job.place_generated_shots(session, project_id, created)
    session.commit()
    return ShotGenerateRead(
        shots=[shot_to_read(row) for row in created],
        meta=meta,
        skipped_locked=skipped_locked,
    )


def _narration_revision(shot:Shot,project:Project,node:Node|None)->str:
    source= [shot_plan_job._shot_fingerprint(shot), project_revision(project), node.content if node else None]
    return hashlib.sha256(json.dumps(source,ensure_ascii=False).encode()).hexdigest()


@router.post("/shots/{shot_id}/narration:apply", response_model=ShotRead)
def apply_narration(shot_id:str,payload:NarrationApplyRequest,session:Session=Depends(get_db))->ShotRead:
    shot=_get_shot_or_404(session,shot_id)
    session.execute(update(Shot).where(Shot.id==shot_id).values(updated_at=Shot.updated_at).execution_options(synchronize_session=False))
    session.refresh(shot)
    project=session.get(Project,shot.project_id,populate_existing=True)
    node=session.get(Node,shot.node_id,populate_existing=True) if shot.node_id else None
    if project is None or shot.approved_at or _narration_revision(shot,project,node)!=payload.base_revision:
        raise AppError(409,"SHOT_CHANGED","镜头或原稿已有变化，未覆盖已有旁白")
    shot.narration=payload.narration
    session.commit()
    return shot_to_read(shot).model_copy(update={"narration_revision":_narration_revision(shot,project,node)})


@router.post("/shots/{shot_id}/narration:rewrite", response_model=ShotRead)
def rewrite_narration(
    shot_id: str,
    payload: NarrationRewriteRequest,
    session: Session = Depends(get_db),
) -> ShotRead:
    shot = _get_shot_or_404(session, shot_id)
    project = _get_project_or_404(session, shot.project_id)
    if shot.approved_at:
        raise AppError(
            409,
            "SHOT_LOCKED",
            "该镜头已锁定，改写会覆盖审过的旁白；先解锁",
            False,
        )
    initial = (shot.node_id, shot.narration, shot.visual_description, shot.mood, shot.updated_at)
    node = session.get(Node, shot.node_id) if shot.node_id else None
    source_content = node.content if node else None
    base_revision = _narration_revision(shot,project,node)
    system, user = build_narration_prompt(
        project=project, node=node, shot=shot, instruction=payload.instruction
    )
    user = apply_generation_settings(
        user, session, project, payload.settings, allowed_node_ids=set(),
    )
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
    if payload.preview:
        return shot_to_read(shot).model_copy(update={"narration":narration,"narration_revision":base_revision})
    # 模型等待时可能有手工编辑或锁定；写前拿锁并检查基线。
    session.execute(update(Shot).where(Shot.id == shot_id).values(updated_at=Shot.updated_at))
    latest = session.get(Shot, shot_id, populate_existing=True)
    current_node = session.get(Node, initial[0], populate_existing=True) if initial[0] else None
    if latest is None or latest.approved_at or (
        latest.node_id, latest.narration, latest.visual_description, latest.mood, latest.updated_at
    ) != initial or (current_node.content if current_node else None) != source_content:
        raise AppError(409, "SHOT_CHANGED", "镜头或原稿已被修改，本次改写未保存", False)
    latest.narration = narration
    session.commit()
    return shot_to_read(latest)


def _assemble_context(
    session: Session, shot: Shot, project: Project
) -> tuple[list[SettingItem], list[SettingItem], list[dict[str, Any]]]:
    """装配所需的三样东西：本镜角色、本镜场景、全部锁定词池。

    锁池平铺并打上 `owner_id`——装配器靠它判断锁进主体块还是环境块。
    """
    all_items = session.scalars(
        select(SettingItem).where(SettingItem.project_id == shot.project_id)
    ).all()
    raw_ids = load_json_value(shot.character_ids_json)
    character_ids = (
        {value for value in raw_ids if isinstance(value, str)}
        if isinstance(raw_ids, list)
        else set()
    )
    characters = [item for item in all_items if item.id in character_ids]
    scenes = [item for item in all_items if item.id == shot.scene_id]

    pool: list[dict[str, Any]] = []
    for item in all_items:
        raw = load_json_value(getattr(item, "lock_words_json", None))
        if not isinstance(raw, list):
            continue
        for entry in raw:
            if isinstance(entry, dict):
                pool.append({**entry, "owner_id": item.id})
    return characters, scenes, pool


def _shot_character_ids(shot: Shot) -> list[str]:
    raw = load_json_value(shot.character_ids_json)
    return [value for value in raw if isinstance(value, str)] if isinstance(raw, list) else []


def _has_manual_bindings(shot: Shot) -> bool:
    """绑定里有没有人工增删过的条目。

    靠 `source` 字段显式判断，不靠「controls 像不像推导结果」去猜——
    猜的版本会把锁定词产生的细分职责误认成人工改动，也会漏掉
    用户手工加的同职责条目。
    """
    stored = load_json_value(getattr(shot, "reference_bindings_json", None))
    if not isinstance(stored, list):
        return False
    return any(
        isinstance(entry, dict) and entry.get("source") == "manual"
        for entry in stored
    )


@router.post("/shots/{shot_id}/prompt:assemble", response_model=ShotRead)
def assemble_shot_prompt(
    shot_id: str,
    block: str | None = Query(default=None),
    session: Session = Depends(get_db),
) -> ShotRead:
    """纯代码装配 8 块提示词，不调模型。

    `block` 指定时只重生成那一块，其余块原样保留——改环境不该动主体。
    """
    shot = _get_shot_or_404(session, shot_id)
    project = _get_project_or_404(session, shot.project_id)

    if block and block not in BLOCK_ORDER:
        raise AppError(
            422,
            "INVALID_BLOCK",
            f"未知装配块：{block}；可选：{'、'.join(BLOCK_ORDER)}",
        )
    if shot.approved_at:
        raise AppError(
            409,
            "SHOT_LOCKED",
            "该镜头已锁定，装配会覆盖审过的内容；先解锁",
            False,
        )
    # A partial regeneration remains allowed, but assemble_shot preserves the
    # stale marker. Only full reassembly resolves all outdated dependencies.

    characters, scenes, pool = _assemble_context(session, shot, project)
    assemble_shot(
        project=project,
        shot=shot,
        characters=characters,
        scenes=scenes,
        locks_pool=pool,
        block=block,
    )
    # 装配同时也刷新参考图绑定：引用变了，贴哪些图就该跟着变。
    # 只在没有人工增删过时覆盖——用户调过的绑定不该被装配悄悄改回去。
    if not _has_manual_bindings(shot):
        shot.reference_bindings_json = dump_json_value(
            derive_bindings(
                character_ids=_shot_character_ids(shot),
                scene_id=shot.scene_id,
                items_by_id={
                    item.id: item for item in [*characters, *scenes]
                },
            )
        )

    session.commit()
    return shot_to_read(shot)


@router.post("/shots/{shot_id}/prompt:generate", response_model=ShotRead)
def generate_shot_prompt(
    shot_id: str,
    payload: ShotPromptRequest,
    session: Session = Depends(get_db),
) -> ShotRead:
    """兼容旧前端的入口：现在走纯代码装配，不再让模型写提示词。

    保留这个端点是因为旧前端、旧脚本、以及 E2E 都在调它；
    真正的内容来源已经换成 `prompt_assembler`。
    """
    shot = _get_shot_or_404(session, shot_id)
    project = _get_project_or_404(session, shot.project_id)
    if shot.approved_at:
        raise AppError(409,"SHOT_LOCKED","该镜头已锁定，先解锁。")
    characters, scenes, pool = _assemble_context(session, shot, project)
    assemble_shot(
        project=project,
        shot=shot,
        characters=characters,
        scenes=scenes,
        locks_pool=pool,
    )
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
