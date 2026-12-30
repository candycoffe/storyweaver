"""后台分批拆镜执行器（总方案 §7.1）。

设计要点：
- **3 节点/批**：单次最坏 3240 tok、约 45s，留足 `llm_timeout_seconds=60` 的余量；
  5 节点/批最坏 5400 tok 且单次 67.5s 必然超时。
- **断点续跑**：`completed_batches` 是唯一依据。进程重启后从这一批之后补跑，
  已落库的批次不重做——否则会生成重复镜头。
- **批次独立事务**：每批落库一次，中途失败不影响已完成批次。
- **四件套上限**：max_batches（由 ceil(N/3) 决定）、max_repair_rounds=2、
  token_budget=60000、deadline=900s。超预算/超时标 `partial` 并保留已完成部分。
- **路径快照校验**：任务期间用户改了活动路径，结果作废——镜头是挂在节点上的，
  路径变了就挂错了地方。
"""

from __future__ import annotations

import hashlib
import json
import logging
import threading
import time
from datetime import datetime, timedelta, timezone
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import SessionLocal
from app.errors import AppError
from app.llm import LLMService, build_provider
from app.llm.prompt_assembler import assemble_prompt_blocks
from app.llm.shot_options import BEATS
from app.llm.generation_settings import render_author_constraints, resolve_generation_settings
from app.llm.shot_plan import (
    batch_nodes,
    build_plan_prompt,
    build_repair_prompt,
    estimate_tokens,
    parse_plan_output,
)
from app.models import Node, Project, SettingItem, Shot, ShotPlanJob, utc_now_iso
from app.path_service import compute_active_path
from app.schemas import dump_json_value, load_json_value, project_revision
from app.services.shot_check import Report, check_shots
from app.services.reference_binding import derive_bindings

logger = logging.getLogger(__name__)

BATCH_SIZE = 3
MAX_REPAIR_ROUNDS = 2
DEFAULT_TOKEN_BUDGET = 60_000
DEFAULT_DEADLINE_SECONDS = 900
# 连续多少批失败后判整个任务失败（而不是继续空转）。
MAX_CONSECUTIVE_BATCH_FAILURES = 2

_EXECUTOR: ThreadPoolExecutor | None = None
_EXECUTOR_LOCK = threading.Lock()


def _executor() -> ThreadPoolExecutor | None:
    """后台执行器；inline 模式（测试）返回 None，由 submit_job 同步执行。"""
    if get_settings().ledger_sync_inline:
        return None
    global _EXECUTOR
    with _EXECUTOR_LOCK:
        if _EXECUTOR is None:
            _EXECUTOR = ThreadPoolExecutor(
                max_workers=2, thread_name_prefix="shot-plan"
            )
        return _EXECUTOR


def submit_job(job_id: str, session_factory: Callable[[], Session]) -> None:
    executor = _executor()
    if executor is None:
        run_job(job_id, session_factory)
        return
    executor.submit(run_job, job_id, session_factory)


def shutdown_executor() -> None:
    global _EXECUTOR
    with _EXECUTOR_LOCK:
        executor = _EXECUTOR
        _EXECUTOR = None
    if executor is not None:
        executor.shutdown(wait=False, cancel_futures=True)


# ---------- 任务创建 ----------


def _shot_fingerprint(shot: Shot) -> str:
    """旧镜头完整内容指纹，防止用户生成期间的新修改被替换。"""
    data = [getattr(shot, column.name) for column in Shot.__table__.columns]
    return hashlib.sha256(json.dumps(data, ensure_ascii=False, default=str).encode()).hexdigest()


def _node_fingerprint(node: Node) -> str:
    data = [node.title, node.summary, node.core, node.content]
    return hashlib.sha256(json.dumps(data, ensure_ascii=False).encode()).hexdigest()


def _snapshot(job: ShotPlanJob) -> dict[str, Any]:
    value = load_json_value(job.result_json)
    return value if isinstance(value, dict) else {}


def _fingerprints(session: Session, project_id: str) -> dict[str, str]:
    rows = session.scalars(select(Shot).where(Shot.project_id == project_id)).all()
    return {row.id: _shot_fingerprint(row) for row in rows}


def shot_scope(project_id: str, path_ids: list[str] | None = None):
    """Bound shots belong to their node; legacy unbound shots remain shared."""
    scope = Shot.project_id == project_id
    if path_ids is not None:
        scope = scope & or_(Shot.node_id.is_(None), Shot.node_id.in_(path_ids))
    return scope


def scoped_shots(session: Session, project_id: str, path_ids: list[str] | None = None):
    return list(session.scalars(
        select(Shot).where(shot_scope(project_id, path_ids))
        .order_by(Shot.order_index, Shot.created_at, Shot.id)
    ))


def active_shot_ids(session: Session, project_id: str) -> list[str]:
    return [node.id for node in compute_active_path(session, project_id)]


def place_generated_shots(session: Session, project_id: str, created: list[Shot]) -> None:
    """Insert generated shots near their own chapter, preserving retained order.

    Appending a new common-root shot globally after an old sibling's ending
    would make the sibling timeline invalid. Keep every retained shot in its
    relative order, insert only new rows ahead of their actual descendants,
    and adjust ordinal slots without touching retained content or timestamps.
    """
    if not created:
        return
    session.flush()
    created_ids = {shot.id for shot in created}
    retained = [row for row in scoped_shots(session, project_id) if row.id not in created_ids]
    parents = dict(session.execute(select(Node.id, Node.parent_id)
                                  .where(Node.project_id == project_id)).all())
    ancestors = {}
    for node_id in parents:
        seen = set()
        parent = parents.get(node_id)
        while parent and parent not in seen:
            seen.add(parent)
            parent = parents.get(parent)
        ancestors[node_id] = seen

    # Use input order within each node (not random IDs or timestamp ties).
    groups: dict[str | None, list[Shot]] = {}
    for row in created:
        groups.setdefault(row.node_id, []).append(row)
    for node_id, group in groups.items():
        if node_id is None:
            retained.extend(group)
            continue
        descendants = [i for i, row in enumerate(retained)
                       if node_id in ancestors.get(row.node_id, set())]
        same = [i for i, row in enumerate(retained) if row.node_id == node_id]
        if descendants:
            index = min(descendants)
        elif same:
            index = max(same) + 1
        else:
            index = len(retained)
        retained[index:index] = group
    for index, shot in enumerate(retained, start=1):
        if shot.order_index != index:
            # Ordering is distinct from content revision timestamps. Full row
            # revision still changes, and preview undo can restore exact slots.
            session.execute(update(Shot).where(Shot.id == shot.id)
                .values(order_index=index, updated_at=shot.updated_at))
    session.flush()


def _place_job_created(session: Session, job: ShotPlanJob, snapshot=None) -> None:
    stored = snapshot if snapshot is not None else _snapshot(job)
    ids = stored.get("created_ids", [])
    if not ids:
        return
    fingerprints = stored.get("created_fingerprints", {})
    path_ids = load_json_value(job.path_json) or []
    by_id = {row.id: row for row in scoped_shots(session, job.project_id, path_ids)
             if row.id in fingerprints and fingerprints[row.id] == _shot_fingerprint(row)}
    place_generated_shots(session, job.project_id, [by_id[sid] for sid in ids if sid in by_id])


def _setting_revision(session: Session, project_id: str) -> str:
    rows = session.scalars(select(SettingItem).where(SettingItem.project_id == project_id)
                           .order_by(SettingItem.id)).all()
    raw = [[getattr(row, col.name) for col in SettingItem.__table__.columns] for row in rows]
    return hashlib.sha256(json.dumps(raw,ensure_ascii=False,default=str).encode()).hexdigest()


def _add_shot(session: Session, payload: dict[str, Any]) -> Shot:
    data = dict(payload)
    if data.get("beat") is not None and data["beat"] not in BEATS:
        raise AppError(422,"SHOT_BEAT_INVALID","分镜节拍不在受控词表中。")
    character_ids = data.pop("character_ids", [])
    blocks = data.pop("prompt_blocks", None)
    bindings = data.pop("reference_bindings", None)
    row = Shot(**data, character_ids_json=dump_json_value(character_ids),
               prompt_blocks_json=dump_json_value(blocks), reference_bindings_json=dump_json_value(bindings))
    session.add(row)
    return row


def preview_info(job: ShotPlanJob) -> tuple[str | None, list[dict[str, Any]]]:
    stored = _snapshot(job)
    state = stored.get("preview_state")
    if state == "generating" and job.status not in {"pending","running"}:
        state = "incomplete"
    return state, stored.get("staged_shots", []) if state in {"ready","incomplete"} else []


def preview_action(session: Session, job: ShotPlanJob, action: str) -> ShotPlanJob:
    # Acquire database write lock before reading input or old shot fingerprints.
    session.execute(update(ShotPlanJob).where(ShotPlanJob.id == job.id)
                    .values(heartbeat_at=ShotPlanJob.heartbeat_at).execution_options(synchronize_session=False))
    session.refresh(job)
    snapshot = _snapshot(job)
    state, _ = preview_info(job)
    if action == "discard":
        if state == "discarded": return job
        if state not in {"ready","incomplete"}:
            raise AppError(409,"PLAN_PREVIEW_STATE","当前拆镜预览不能丢弃")
        job.result_json=dump_json_value({"preview_state":"discarded"})
        session.commit()
        return job
    if action == "apply" and state == "applied" or action == "undo" and state == "undone":
        return job  # Retry remains idempotent.
    # An existing staged preview may predate this validation. Refuse
    # adoption before *any* deletion, with the same actionable error.
    if action=="apply" and state in {"ready","incomplete"} and any(
            row.get("beat") is not None and row["beat"] not in BEATS
            for row in snapshot.get("staged_shots",[])):
        raise AppError(409,"PLAN_BEAT_INVALID","分镜预览仍含非法节拍；未采用，请重新生成。")
    if (action,state) not in {("apply","ready"),("undo","applied")}:
        raise AppError(409,"PLAN_PREVIEW_STATE","当前拆镜预览不能执行此操作")
    project=session.get(Project,job.project_id,populate_existing=True)
    path=compute_active_path(session,job.project_id)
    versions=snapshot.get("source_versions",{})
    if project is None or [row.id for row in path] != (load_json_value(job.path_json) or []) or any(
         versions.get(row.id) != _node_fingerprint(row) for row in path) or        snapshot.get("project_revision") != project_revision(project) or        snapshot.get("setting_revision") != _setting_revision(session,job.project_id):
        raise AppError(409,"PLAN_PREVIEW_STALE","正文、项目或视觉设定已变化，请重新拆镜")
    path_ids = [row.id for row in path]
    current=_fingerprints(session,job.project_id)
    if action == "apply":
        active = scoped_shots(session, job.project_id, path_ids)
        if snapshot.get("branch_scope_version") != 1 and len(active) != len(current):
            raise AppError(409,"PLAN_PREVIEW_STALE","旧版本预览可能混入其他分支，未采用；请重新拆镜。")
        if any(row.get("node_id") is None or row["node_id"] not in path_ids
               for row in snapshot.get("staged_shots", [])):
            raise AppError(409,"PLAN_PREVIEW_STALE","预览镜头与当前路径不符，未采用。")
        if current != snapshot.get("all_shots"):
            raise AppError(409,"PLAN_PREVIEW_STALE","正式镜头已修改，预览未覆盖任何旧镜头")
        old=[]
        original_orders = {r.id: r.order_index for r in scoped_shots(session, job.project_id)}
        if job.replace_existing:
            for row in active:
                if row.approved_at:
                    continue
                old.append({col.name:getattr(row,col.name) for col in Shot.__table__.columns})
                session.delete(row)
        session.flush()
        max_order=session.scalar(select(func.max(Shot.order_index)).where(Shot.project_id==job.project_id)) or 0
        created=[]
        for index,payload in enumerate(snapshot.get("staged_shots",[]),start=1):
            created.append(_add_shot(session,{**payload,"order_index":max_order+index}))
        session.flush()
        place_generated_shots(session, job.project_id, created)
        snapshot.update({"preview_state":"applied","staged_shots":[],"replaced_rows":old,
                         "original_orders":original_orders,
                         "created_ids":[row.id for row in created],"after_shots":_fingerprints(session,job.project_id)})
    else:
        if current != snapshot.get("after_shots"):
            raise AppError(409,"PLAN_PREVIEW_STALE","采用之后镜头已有修改，拒绝覆盖")
        for row in session.scalars(select(Shot).where(Shot.project_id==job.project_id,Shot.id.in_(snapshot.get("created_ids",[])))).all():
            session.delete(row)
        session.flush()
        for old in snapshot.get("replaced_rows",[]): session.add(Shot(**old))
        session.flush()
        for row in scoped_shots(session, job.project_id):
            order = snapshot.get("original_orders", {}).get(row.id)
            if order is not None and order != row.order_index:
                session.execute(update(Shot).where(Shot.id == row.id)
                    .values(order_index=order, updated_at=row.updated_at))
        snapshot={"preview_state":"undone"}
    job.result_json=dump_json_value(snapshot)
    session.commit()
    return job


def create_job(
    session: Session,
    *,
    project: Project,
    path_nodes: list[Node],
    replace_existing: bool = True,
    mode: str = "handoff",
    instruction: str | None = None,
    token_budget: int = DEFAULT_TOKEN_BUDGET,
    preview: bool = False,
) -> ShotPlanJob:
    """创建任务行；调用方负责 commit 与提交执行。"""
    batches = batch_nodes(path_nodes, BATCH_SIZE)
    job = ShotPlanJob(
        project_id=project.id,
        status="pending",
        total_batches=len(batches),
        completed_batches=0,
        total_shots=0,
        path_json=dump_json_value([node.id for node in path_nodes]),
        replace_existing=replace_existing,
        mode=mode,
        instruction=instruction,
        token_budget=token_budget,
        tokens_used=0,
    )
    snapshot = {
        "source_versions": {item.id: _node_fingerprint(item) for item in path_nodes},
        "replace_snapshot": {},
        "branch_scope_version": 1,
        "created_ids": [],
    }
    if preview:
        snapshot.update({"preview_state":"generating", "staged_shots":[],
                         "all_shots": _fingerprints(session, project.id),
                         "project_revision": project_revision(project),
                         "setting_revision": _setting_revision(session, project.id)})
    if replace_existing:
        old = session.scalars(select(Shot).where(
            shot_scope(project.id, [node.id for node in path_nodes]), Shot.approved_at.is_(None),
        )).all()
        snapshot["replace_snapshot"] = {shot.id: _shot_fingerprint(shot) for shot in old}
    job.result_json = dump_json_value(snapshot)
    session.add(job)
    session.flush()
    return job


def _parse_iso(value: str | None):
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def recover_interrupted_jobs(session: Session) -> list[str]:
    """把遗留 running 重置为 pending；心跳还新鲜的留给它的持有者。"""
    stale_before = datetime.now(timezone.utc) - timedelta(
        seconds=max(1, int(get_settings().shot_plan_stale_seconds))
    )
    rows = session.scalars(
        select(ShotPlanJob).where(ShotPlanJob.status == "running")
    ).all()
    recovered: list[str] = []
    for job in rows:
        stamp = _parse_iso(job.heartbeat_at or job.started_at)
        if stamp is not None and stamp > stale_before:
            continue
        job.status = "pending"
        job.last_error_code = None
        job.last_error_message = None
        recovered.append(job.id)
    if recovered:
        session.commit()
    return recovered


# ---------- 执行 ----------


def run_job(job_id: str, session_factory: Callable[[], Session]) -> None:
    try:
        _run_job(job_id, session_factory)
    except Exception as exc:  # noqa: BLE001 - 单任务异常不能拖垮进程
        logger.exception("shot plan job %s crashed", job_id)
        _mark_failed(session_factory, job_id, "PLAN_CRASHED", f"拆镜任务异常：{exc}")


def _mark_failed(
    session_factory: Callable[[], Session],
    job_id: str,
    code: str,
    message: str,
) -> None:
    try:
        with session_factory() as session:
            job = session.get(ShotPlanJob, job_id)
            if job is None or job.status in ("succeeded", "cancelled"):
                return
            job.status = "failed"
            job.last_error_code = code
            job.last_error_message = message
            job.heartbeat_at = utc_now_iso()
            job.finished_at = utc_now_iso()
            session.commit()
    except Exception:  # noqa: BLE001 - 兜底不能再抛
        logger.exception("failed to mark shot plan job %s failed", job_id)


def _claim_job(session: Session, job_id: str) -> bool:
    """原子认领，语义与 ledger_sync._claim_job 一致。

    只接受 pending：启动补跑前 recover_interrupted_jobs 已把遗留 running
    重置为 pending，所以正常路径不会在 running 上调用；把 running 也放进来
    会让两个进程同时接手同一条任务，重复拆镜。
    """
    now = utc_now_iso()
    result = session.execute(
        update(ShotPlanJob)
        .where(ShotPlanJob.id == job_id, ShotPlanJob.status == "pending")
        .values(
            status="running",
            started_at=func.coalesce(ShotPlanJob.started_at, now),
            heartbeat_at=now,
        )
    )
    claimed = result.rowcount == 1
    session.commit()
    return claimed


def _run_job(job_id: str, session_factory: Callable[[], Session]) -> None:
    with session_factory() as session:
        if not _claim_job(session, job_id):
            return
        job = session.get(ShotPlanJob, job_id)
        if job is None:  # 认领后读不到只可能是并发删除，防御
            return

        project = session.get(Project, job.project_id)
        if project is None:
            job.status = "cancelled"
            job.last_error_code = "PROJECT_NOT_FOUND"
            job.last_error_message = "项目不存在，任务取消"
            job.finished_at = utc_now_iso()
            session.commit()
            return

        # 路径快照校验：任务期间路径变了，镜头会挂错节点。
        path_ids = load_json_value(job.path_json) or []
        current_nodes = compute_active_path(session, project.id)
        current_ids = [node.id for node in current_nodes]
        if path_ids and current_ids != list(path_ids):
            job.status = "cancelled"
            job.last_error_code = "PLAN_PATH_CHANGED"
            job.last_error_message = "活动路径已变化，本次拆镜结果作废"
            job.finished_at = utc_now_iso()
            session.commit()
            return

        nodes_by_id = {node.id: node for node in current_nodes}
        ordered_nodes = [nodes_by_id[nid] for nid in path_ids if nid in nodes_by_id]
        if not ordered_nodes:
            job.status = "cancelled"
            job.last_error_code = "PLAN_EMPTY_PATH"
            job.last_error_message = "当前路径没有节点"
            job.finished_at = utc_now_iso()
            session.commit()
            return

        # A historical job may predate source fingerprints (including a
        # recovered legacy checkpoint). Freeze the *current* verified path
        # before its next model call. Such a job cannot delete old rows if it
        # lacks the original replacement snapshot.
        snapshot = _snapshot(job)
        if not snapshot.get("source_versions") and snapshot.get("branch_scope_version") != 1:
            snapshot["source_versions"] = {item.id: _node_fingerprint(item) for item in ordered_nodes}
            snapshot.setdefault("replace_snapshot", {})
            job.result_json = dump_json_value(snapshot)
        # status/started_at 已由 _claim_job 原子写入；这里只续心跳。
        job.heartbeat_at = utc_now_iso()
        # 生成期间不动旧镜头。仅全部成功后，原子替换创建任务时已确认且未手改、未锁定的旧镜头。
        session.commit()

    batches = batch_nodes(ordered_nodes, BATCH_SIZE)
    start_batch = job.completed_batches
    deadline = time.monotonic() + DEFAULT_DEADLINE_SECONDS
    consecutive_failures = 0
    order_cursor = _next_order_index(session_factory, job.project_id)
    if _snapshot(job).get("preview_state") == "generating":
        order_cursor += job.total_shots

    for batch_index in range(start_batch, len(batches)):
        if (batch_state := _job_state(session_factory, job_id)) is None:
            return
        if batch_state["status"] == "cancelled":
            return
        if time.monotonic() > deadline:
            _finish_partial(
                session_factory,
                job_id,
                "PLAN_DEADLINE",
                f"超过 {DEFAULT_DEADLINE_SECONDS}s 未跑完，已保留前 {batch_index} 批",
            )
            return
        if batch_state["tokens_used"] >= batch_state["token_budget"]:
            _finish_partial(
                session_factory,
                job_id,
                "PLAN_TOKEN_BUDGET",
                f"token 预算用尽，已保留前 {batch_index} 批",
            )
            return

        batch = batches[batch_index]
        try:
            shots, needs_review, tokens = _run_batch(
                session_factory=session_factory,
                job_id=job_id,
                project_id=job.project_id,
                nodes=batch,
                start_index=batch_index * BATCH_SIZE + 1,
                order_start=order_cursor,
                instruction=job.instruction,
                mode=job.mode,
            )
        except AppError as exc:
            consecutive_failures += 1
            logger.warning("plan batch %s failed: %s", batch_index, exc.message)
            _record_batch_failure(session_factory, job_id, exc.code, exc.message)
            if consecutive_failures >= MAX_CONSECUTIVE_BATCH_FAILURES:
                _finish_partial(
                    session_factory,
                    job_id,
                    "PLAN_BATCH_FAILED",
                    f"连续 {consecutive_failures} 批失败，请手动拆镜",
                )
                return
            continue

        order_cursor += len(shots)
        consecutive_failures = 0
        _commit_batch(
            session_factory,
            job_id,
            shot_payloads=shots,
            needs_review=needs_review,
            tokens=tokens,
        )

    _finish_succeeded(session_factory, job_id)


def _job_state(
    session_factory: Callable[[], Session], job_id: str
) -> dict[str, Any] | None:
    with session_factory() as session:
        job = session.get(ShotPlanJob, job_id)
        if job is None:
            return None
        return {
            "status": job.status,
            "tokens_used": job.tokens_used,
            "token_budget": job.token_budget,
        }


def _next_order_index(
    session_factory: Callable[[], Session], project_id: str
) -> int:
    with session_factory() as session:
        rows = session.scalars(
            select(Shot.order_index).where(Shot.project_id == project_id)
        ).all()
    return (max(rows) if rows else 0) + 1


def _normalize_node_indices(
    shots: list[dict[str, Any]], *, start_index: int, count: int
) -> tuple[list[dict[str, Any]], int]:
    """把模型给的 node_index 收敛进本批的合法区间。

    返回 (归一后的镜头, 被改动的镜头数)。

    模型越界有两种实际形态，处理方式不同：
    1. **用批次内的局部序号**（写 1、2、3 而忽略全局的 start_index）——
       此时整体平移 `start_index - 1` 就能还原它的本意，比硬钳到批首好得多；
    2. **彻底写错**（恒返回 1，或写出批次外的绝对序号）——钳到本批边界。

    为什么必须收敛：`node_index` 查不到映射时 `node_id` 会落成 None，
    镜头成了游离数据。导出时 E01 只会说「第 N 个节点没有任何镜头」，
    人看不出是哪一镜跑偏了，也修不了。
    """
    if not shots or count <= 0:
        return shots, 0

    lo = start_index
    hi = start_index + count - 1
    raw_values = [shot.get("node_index") for shot in shots]
    ints = [value for value in raw_values if isinstance(value, int)]
    # 全员落在 1..count 且无一落在本批区间 → 判定为局部序号
    local_numbering = (
        bool(ints)
        and len(ints) == len(raw_values)
        and all(1 <= value <= count for value in ints)
        and not any(lo <= value <= hi for value in ints)
    )
    shift = (lo - 1) if local_numbering else 0

    normalized: list[dict[str, Any]] = []
    changed = 0
    for shot, raw_value in zip(shots, raw_values):
        mapped = (raw_value + shift) if isinstance(raw_value, int) else lo
        mapped = min(max(mapped, lo), hi)
        if mapped != raw_value:
            changed += 1
        normalized.append({**shot, "node_index": mapped})
    return normalized, changed


def _fill_uncovered_nodes(
    shots: list[dict[str, Any]], nodes: list[Node], start_index: int
) -> list[dict[str, Any]]:
    """给完全没有镜头的节点补一个过渡镜。

    为什么必须补：漏一整个场次会让导出直接阻断（E01），而模型很难
    靠「修复」补回来——它认为自己已经说完了。与其让人工发现，
    不如补一个合规的空镜占位，标 needs_review 让人决定要不要细化。
    """
    if not shots or not nodes:
        return shots
    covered = {shot.get("node_index") for shot in shots}
    filled = list(shots)
    for offset, node in enumerate(nodes):
        index = start_index + offset
        if index in covered:
            continue
        filled.append(
            {
                "node_index": index,
                "beat": "establish",
                "shot_type": "全景",
                "angle": "平视",
                "composition": "三分",
                "camera_motion": "固定",
                "focal_length": "35mm",
                "lighting": "顺光",
                "mood": "平静",
                "framing": "建立该场次的空间关系",
                "subject": (getattr(node, "title", "") or "本场空间"),
                "expression": "",
                "environment": (
                    (getattr(node, "summary", None) or getattr(node, "content", None) or "")
                    .strip()[:80]
                    or "（待补充环境）"
                ),
                "start_state": "承接上一场结束时的位置",
                "end_state": "本场人物位置已建立",
                "character_ids": [],
                "scene_id": None,
                "lock_ids": [],
                "narration": (getattr(node, "title", "") or "").strip() or "（待补旁白）",
                "_auto_filled": True,
            }
        )
    # 按 node_index 稳定排序，顺序错乱会触发 E09
    filled.sort(key=lambda item: item.get("node_index") or 0)
    return filled


def _run_batch(
    *,
    session_factory: Callable[[], Session],
    job_id: str,
    project_id: str,
    nodes: list[Node],
    start_index: int,
    order_start: int,
    instruction: str | None,
    mode: str,
) -> tuple[list[dict[str, Any]], int, int]:
    """跑一批：拆镜 → 门禁 → 有 ERROR 就带清单修，最多 2 轮。

    返回 (镜头载荷列表, 待人工确认数, 消耗的 token 估算)。
    """
    with session_factory() as session:
        project = session.get(Project, project_id)
        if project is None:
            raise AppError(404, "PROJECT_NOT_FOUND", "项目不存在")
        items = session.scalars(
            select(SettingItem).where(SettingItem.project_id == project_id)
        ).all()
        characters = [item for item in items if item.type == "character"]
        scenes = [item for item in items if item.type == "scene"]
        props = [item for item in items if item.type == "prop"]

        locks_by_item: dict[str, list[dict[str, Any]]] = {}
        for item in items:
            raw = load_json_value(getattr(item, "lock_words_json", None))
            if isinstance(raw, list) and raw:
                locks_by_item[item.id] = [
                    entry for entry in raw if isinstance(entry, dict)
                ]
        names = {item.id: item.name for item in items}

        job = session.get(ShotPlanJob, job_id)
        path_ids = (load_json_value(job.path_json) or []) if job else active_shot_ids(session, project_id)
        previous_end = None if job and job.replace_existing and job.completed_batches == 0 else (
            # The batch starts at start_index (1-based). A later chapter's
            # ending, even on the same path, cannot precede this batch's root.
            _previous_end_state(session, project_id, order_start, path_ids[:start_index])
        )
        staged = _snapshot(job).get("staged_shots", []) if job else []
        if staged:
            previous_end = staged[-1].get("end_state")
        style_hint = _style_hint(project)

        system, user = build_plan_prompt(
            project=project,
            nodes=nodes,
            start_index=start_index,
            characters=characters,
            scenes=scenes,
            props=props,
            locks_by_item=locks_by_item,
            instruction=instruction,
            previous_end_state=previous_end,
            style_hint=style_hint,
            author_boundary=render_author_constraints(resolve_generation_settings(project)),
        )

        node_index_map = {
            start_index + offset: node.id for offset, node in enumerate(nodes)
        }
        tokens = estimate_tokens(nodes)

        shots = _call_plan_model(
            session_factory=session_factory,
            project_id=project_id,
            system=system,
            user=user,
        )
        # 先把 node_index 收敛进本批区间，再做门禁——
        # 否则越界序号会让 E01 误报「本批节点都没被覆盖」，修复轮次也修不对。
        shots, reindexed = _normalize_node_indices(
            shots, start_index=start_index, count=len(nodes)
        )
        if reindexed:
            logger.info(
                "batch start=%s: %s/%s 镜的 node_index 越界，已收敛到 %s–%s",
                start_index,
                reindexed,
                len(shots),
                start_index,
                start_index + len(nodes) - 1,
            )

        # 门禁 + 修复回环
        for round_index in range(1, MAX_REPAIR_ROUNDS + 1):
            report = _check_batch(
                shots,
                nodes,
                characters,
                scenes,
                locks_by_item,
                start_index=start_index,
            )
            if report.ok:
                break
            if round_index == MAX_REPAIR_ROUNDS:
                break
            repair_system, repair_user = build_repair_prompt(
                previous_shots=shots,
                issues=[issue.as_dict() for issue in report.errors],
                locks_by_item=locks_by_item,
                names=names,
                round_index=round_index,
            )
            shots = _apply_repair(
                session_factory=session_factory,
                project_id=project_id,
                system=repair_system,
                user=repair_user,
                previous=shots,
            )
            # 修复输出同样可能越界，逐轮收敛，别把脏序号带进下一轮门禁。
            shots, _ = _normalize_node_indices(
                shots, start_index=start_index, count=len(nodes)
            )
            tokens += estimate_tokens(nodes)

        # 兜底补镜：模型常常漏掉某个节点且「修」不回来（它认为自己已输出完）。
        # 漏一整个场次是导出阻断项，与其等人工发现，不如补一个过渡空镜。
        shots = _fill_uncovered_nodes(shots, nodes, start_index)
        final_report = _check_batch(
            shots,
            nodes,
            characters,
            scenes,
            locks_by_item,
            start_index=start_index,
        )
        needs_review = len({issue.shot_index for issue in final_report.errors if issue.shot_index})

        payloads = _to_shot_payloads(
            shots,
            project_id=project_id,
            nodes=nodes,
            start_index=start_index,
            order_start=order_start,
            project=project,
            characters=characters,
            scenes=scenes,
            locks_by_item=locks_by_item,
            mode=mode,
        )
        return payloads, needs_review, tokens


def _previous_end_state(
    session: Session, project_id: str, order_start: int, path_ids: list[str]
) -> str | None:
    """上一镜的结束状态；本批首镜要靠它接力。"""
    row = session.scalars(
        select(Shot.end_state)
        .where(shot_scope(project_id, path_ids), Shot.order_index < order_start)
        .order_by(Shot.order_index.desc(), Shot.created_at.desc(), Shot.id.desc())
        .limit(1)
    ).first()
    return row or None


def _style_hint(project: Project) -> str:
    from app.llm.prompt_assembler import _visual_style  # 复用同一套解析

    style = _visual_style(project)
    parts = [
        str(style.get(key) or "").strip()
        for key in ("medium", "palette", "texture")
    ]
    return "，".join([part for part in parts if part])


def _call_plan_model(
    *,
    session_factory: Callable[[], Session],
    project_id: str,
    system: str,
    user: str,
) -> list[dict[str, Any]]:
    """调模型拆镜。独立开 session 写 llm_calls，不占用业务事务。

    `session_factory` 必须由调用方传入（而不是用全局 `SessionLocal`）：
    测试里数据库是临时文件，用全局工厂会写到真实库。
    """
    settings = get_settings()
    provider = build_provider(settings)
    try:
        with session_factory() as log_session:
            service = LLMService(
                provider=provider,
                session=log_session,
                project_id=project_id,
                max_output_tokens=max(settings.max_output_tokens, 6000),
            )
            payload, _ = service.generate_json(
                endpoint="shots:plan",
                system=system,
                user=user,
                task="shot_plan",
            )
    except AppError:
        raise
    except Exception as exc:  # noqa: BLE001 - 模型层异常统一转业务错
        raise AppError(502, "LLM_CALL_FAILED", f"拆镜调用失败：{exc}", True) from exc
    finally:
        close = getattr(provider, "close", None)
        if callable(close):
            close()
    return parse_plan_output(payload)


def _apply_repair(
    *,
    session_factory: Callable[[], Session],
    project_id: str,
    system: str,
    user: str,
    previous: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """把修复输出合并回原批；只覆盖返回了的镜头。"""
    repaired = _call_plan_model(
        session_factory=session_factory,
        project_id=project_id,
        system=system,
        user=user,
    )
    if not repaired:
        return previous
    # 按 (node_index, 出现次序) 对齐覆盖；模型只回改动过的镜头。
    merged = list(previous)
    cursor = 0
    for entry in repaired:
        target_index = entry.get("node_index")
        replaced = False
        for offset in range(cursor, len(merged)):
            if merged[offset].get("node_index") == target_index:
                merged[offset] = {**merged[offset], **entry}
                cursor = offset + 1
                replaced = True
                break
        if not replaced:
            merged.append(entry)
    return merged


def _check_batch(
    shots: list[dict[str, Any]],
    nodes: list[Node],
    characters: list[SettingItem],
    scenes: list[SettingItem],
    locks_by_item: dict[str, list[dict[str, Any]]],
    *,
    start_index: int = 1,
) -> Report:
    """批次内门禁。

    E04/E05/E06 在拆镜阶段必然触发（提示词还没装配），所以这里只查结构性
    问题：枚举、引用、状态、覆盖。

    **必须先把 `node_index` 译成 `node_id`**：`check_shots` 读的是 `node_id`，
    而模型只给序号。直接传原始 dict 会让 E01 覆盖检查退化成「全都没挂节点」
    的一条警告，漏掉真正的缺口，E09 序号单调也一并失效。
    """
    node_index_map = {
        start_index + offset: node.id for offset, node in enumerate(nodes)
    }
    mapped = [
        {**shot, "node_id": node_index_map.get(shot.get("node_index"))}
        for shot in shots
    ]
    node_ids = [node.id for node in nodes]
    return check_shots(
        shots=mapped,
        path_node_ids=node_ids,
        characters={item.id: item.name for item in characters},
        scenes={item.id: item.name for item in scenes},
        locks_by_item=locks_by_item,
        legacy=True,  # 提示词未装配，长度与块齐全留给装配后的检查
    )


def _to_shot_payloads(
    shots: list[dict[str, Any]],
    *,
    project_id: str,
    nodes: list[Node],
    start_index: int,
    order_start: int,
    project: Project,
    characters: list[SettingItem],
    scenes: list[SettingItem],
    locks_by_item: dict[str, list[dict[str, Any]]],
    mode: str,
) -> list[dict[str, Any]]:
    """把模型输出转成可落库的载荷，并顺手装配提示词。"""
    char_by_id = {item.id: item for item in characters}
    scene_by_id = {item.id: item for item in scenes}
    node_index_map = {
        start_index + offset: node.id for offset, node in enumerate(nodes)
    }
    pool: list[dict[str, Any]] = []
    for item_id, entries in locks_by_item.items():
        for entry in entries:
            pool.append({**entry, "owner_id": item_id})

    payloads: list[dict[str, Any]] = []
    lo = start_index
    hi = start_index + len(nodes) - 1 if nodes else start_index
    # 推导参考图绑定要按 id 找卡；只建一次，别每镜重建。
    items_by_id = {item.id: item for item in [*characters, *scenes]}
    for offset, shot in enumerate(shots):
        raw_index = shot.get("node_index")
        # 正常路径上 `_run_batch` 已收敛过序号；这里再钳一次是防御性的：
        # 一旦落下 node_id=None 的游离镜头，导出只会报「某节点没有镜头」，
        # 谁也看不出是哪一镜跑偏了。
        node_index = (
            min(max(raw_index, lo), hi) if isinstance(raw_index, int) else lo
        )
        node_id = node_index_map.get(node_index)
        character_ids = [
            value
            for value in (shot.get("character_ids") or [])
            if isinstance(value, str) and value in char_by_id
        ]
        scene_id = shot.get("scene_id")
        if not isinstance(scene_id, str) or scene_id not in scene_by_id:
            scene_id = None
        lock_ids = [
            value
            for value in (shot.get("lock_ids") or [])
            if isinstance(value, str)
        ]

        # 装配用临时对象，避免为了让装配器工作而先落库再回读。
        scratch = _Scratch(
            shot_type=_str(shot.get("shot_type")),
            angle=_str(shot.get("angle")),
            composition=_str(shot.get("composition")),
            camera_motion=_str(shot.get("camera_motion")),
            focal_length=_str(shot.get("focal_length")),
            lighting=_str(shot.get("lighting")),
            mood=_str(shot.get("mood")),
            visual_description=_str(shot.get("subject")),
            negative_prompt=None,
            lock_ids=lock_ids,
        )
        built = assemble_prompt_blocks(
            project=project,
            shot=scratch,
            characters=[char_by_id[cid] for cid in character_ids],
            scenes=[scene_by_id[scene_id]] if scene_id else [],
            locks_pool=pool,
        )

        payloads.append(
            {
                "project_id": project_id,
                "node_id": node_id,
                "order_index": order_start + offset,
                "narration": _str(shot.get("narration")),
                "visual_description": _str(shot.get("subject")),
                "shot_type": _str(shot.get("shot_type")),
                "angle": _str(shot.get("angle")),
                "composition": _str(shot.get("composition")),
                "lighting": _str(shot.get("lighting")),
                "mood": _str(shot.get("mood")),
                "character_ids": character_ids,
                "scene_id": scene_id,
                "positive_prompt": built["positive"],
                "negative_prompt": built["negative"],
                "mode": mode,
                "scene_no": node_index if isinstance(node_index, int) else None,
                "beat": _str(shot.get("beat")),
                "camera_motion": _str(shot.get("camera_motion")),
                "focal_length": _str(shot.get("focal_length")),
                "start_state": _str(shot.get("start_state")),
                "end_state": _str(shot.get("end_state")),
                "prompt_blocks": built["blocks"],
                "reference_bindings": derive_bindings(
                    character_ids=character_ids,
                    scene_id=scene_id,
                    items_by_id=items_by_id,
                ),
            }
        )
    return payloads


class _Scratch:
    """装配器需要的字段子集；避免为了装配而先写库。"""

    __slots__ = (
        "shot_type",
        "angle",
        "composition",
        "camera_motion",
        "focal_length",
        "lighting",
        "mood",
        "visual_description",
        "negative_prompt",
        "lock_ids",
    )

    def __init__(self, **kwargs: Any) -> None:
        for key in self.__slots__:
            setattr(self, key, kwargs.get(key))


def _str(value: Any) -> str | None:
    text = str(value or "").strip()
    return text or None


def _commit_batch(
    session_factory: Callable[[], Session],
    job_id: str,
    *,
    shot_payloads: list[dict[str, Any]],
    needs_review: int,
    tokens: int,
) -> None:
    """一批一个事务：落镜头 + 更新进度。失败不影响已完成批次。"""
    with session_factory() as session:
        # 先拿 SQLite 写锁，再复查取消、路径与原稿版本：不提交过时结果。
        session.execute(update(ShotPlanJob).where(ShotPlanJob.id == job_id).values(
            heartbeat_at=ShotPlanJob.heartbeat_at))
        job = session.get(ShotPlanJob, job_id, populate_existing=True)
        if job is None or job.status != "running":
            return
        path = compute_active_path(session, job.project_id)
        ids = load_json_value(job.path_json) or []
        stored = load_json_value(job.result_json) or {}
        versions = stored.get("source_versions", {}) if isinstance(stored, dict) else {}
        if [item.id for item in path] != ids or any(
            versions.get(item.id) != _node_fingerprint(item) for item in path
        ) or any(payload.get("node_id") not in ids for payload in shot_payloads):
            job.status = "cancelled"
            job.last_error_code = "PLAN_SOURCE_CHANGED"
            job.last_error_message = "拆镜期间原稿或活动路径已变化，旧镜头保留"
            job.finished_at = utc_now_iso()
            _place_job_created(session, job, stored)
            session.commit()
            return
        if stored.get("preview_state") == "generating":
            stored["staged_shots"].extend(shot_payloads)
            job.result_json = dump_json_value(stored)
        else:
            created = [_add_shot(session, payload) for payload in shot_payloads]
            session.flush()
            stored.setdefault("created_ids", []).extend(row.id for row in created)
            stored.setdefault("created_fingerprints", {}).update(
                {row.id: _shot_fingerprint(row) for row in created})
            job.result_json = dump_json_value(stored)
        job.completed_batches += 1
        job.total_shots += len(shot_payloads)
        job.tokens_used += tokens
        job.needs_review += needs_review
        job.heartbeat_at = utc_now_iso()
        session.commit()


def _record_batch_failure(
    session_factory: Callable[[], Session],
    job_id: str,
    code: str,
    message: str,
) -> None:
    with session_factory() as session:
        job = session.get(ShotPlanJob, job_id)
        if job is None:
            return
        job.last_error_code = code
        job.last_error_message = message
        job.heartbeat_at = utc_now_iso()
        session.commit()


def _finish_succeeded(
    session_factory: Callable[[], Session], job_id: str
) -> None:
    with session_factory() as session:
        # 全部成功才完成替换，使用原始指纹与锁状态判断，避免等待期间作者修改被删除。
        session.execute(update(ShotPlanJob).where(ShotPlanJob.id == job_id).values(
            heartbeat_at=ShotPlanJob.heartbeat_at))
        job = session.get(ShotPlanJob, job_id, populate_existing=True)
        if job is None or job.status == "cancelled":
            return
        if job.completed_batches != job.total_batches:
            job.status = "partial"
            job.last_error_code = "PLAN_BATCH_FAILED"
            job.last_error_message = "有批次未完成，旧镜头保留，已生成镜头可继续编辑"
            _place_job_created(session, job)
        else:
            snapshot = load_json_value(job.result_json) or {}
            old = snapshot.get("replace_snapshot", {}) if isinstance(snapshot, dict) else {}
            if snapshot.get("preview_state") == "generating":
                invalid = [index for index,row in enumerate(snapshot.get("staged_shots",[]),start=1)
                           if row.get("beat") is not None and row["beat"] not in BEATS]
                if invalid:
                    snapshot["preview_state"]="incomplete"
                    job.status="partial"
                    job.last_error_code="PLAN_BEAT_INVALID"
                    indices="、".join(map(str,invalid[:12]))
                    job.last_error_message=f"第 {indices} 镜含非法节拍；旧镜头保留，请丢弃本稿并重新拆镜。"
                else:
                    snapshot["preview_state"] = "ready"
                    job.status = "succeeded"
                job.result_json = dump_json_value(snapshot)
                job.heartbeat_at = utc_now_iso()
                job.finished_at = utc_now_iso()
                session.commit()
                return
            target_ids = load_json_value(job.path_json) or []
            path = compute_active_path(session, job.project_id)
            versions = snapshot.get("source_versions", {})
            if [node.id for node in path] != target_ids or any(
                versions.get(node.id) != _node_fingerprint(node) for node in path
            ):
                job.status = "cancelled"
                job.last_error_code = "PLAN_SOURCE_CHANGED"
                job.last_error_message = "拆镜期间原稿或活动路径已变化，旧镜头保留。"
                job.finished_at = utc_now_iso()
                _place_job_created(session, job, snapshot)
                session.commit()
                return
            if job.replace_existing and old:
                rows = session.scalars(select(Shot).where(
                    shot_scope(job.project_id, target_ids), Shot.id.in_(list(old)),
                    Shot.approved_at.is_(None),
                )).all()
                for shot in rows:
                    if old.get(shot.id) == _shot_fingerprint(shot):
                        session.delete(shot)
            session.flush()
            _place_job_created(session, job, snapshot)
            job.status = "succeeded"
            # 保留计数，不再保留旧快照。
            job.result_json = dump_json_value({"needs_review": job.needs_review})
        job.heartbeat_at = utc_now_iso()
        job.finished_at = utc_now_iso()
        session.commit()


def _finish_partial(
    session_factory: Callable[[], Session],
    job_id: str,
    code: str,
    message: str,
) -> None:
    with session_factory() as session:
        job = session.get(ShotPlanJob, job_id)
        if job is None or job.status == "cancelled":
            return
        job.status = "partial"
        job.last_error_code = code
        job.last_error_message = message
        _place_job_created(session, job)
        job.heartbeat_at = utc_now_iso()
        job.finished_at = utc_now_iso()
        session.commit()


def cancel_job(session: Session, job: ShotPlanJob) -> ShotPlanJob:
    """取消任务；已完成的批次保留（删了会连带删掉镜头，更糟）。"""
    session.execute(update(ShotPlanJob).where(ShotPlanJob.id == job.id)
                    .values(heartbeat_at=ShotPlanJob.heartbeat_at))
    session.refresh(job)
    if job.status in ("succeeded", "failed", "partial", "cancelled"):
        session.commit()
        return job
    _place_job_created(session, job)
    job.status = "cancelled"
    job.last_error_code = "PLAN_CANCELLED"
    job.last_error_message = "用户取消"
    job.finished_at = utc_now_iso()
    session.commit()
    return job