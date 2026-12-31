"""台账同步任务（设计说明 12.12）。

- 手动保存：正文 + 任务行同事务；任务在响应后由 BackgroundTasks 执行；
- 同一章新保存取消旧任务；完成前校验节点当前正文 hash；
- 启动时把遗留 running 重置为 pending 并补跑；
- AI 门禁由路由同步调用提取，本模块的 run_job 只处理后台任务。

失败尝试的 `llm_calls` 由 `run_ledger_extraction` 用独立 session 写入，
不会随业务事务回滚消失。
"""

from __future__ import annotations

import hashlib
import json
import logging
import threading
from uuid import uuid4
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import case, delete, func, literal_column, select, update
from sqlalchemy.orm import Session

from app.config import get_settings
from app.errors import AppError
from app.llm.context_pack import (
    render_event_block,
    render_fact_block,
    render_relation_block,
)
from app.llm.ledger_extraction import run_ledger_extraction, validate_confirmed_extraction
from app.models import AppConfig, LedgerSyncJob, Node, Project, utc_now_iso
from app.path_service import compute_path_to_node
from app.services import ledger, exact_review_cache as cache
from app.services.ledger_patch import (
    LedgerOverlay,
    OverlayFact,
    PATCH_COMMIT_KEY_PREFIX,
    build_overlay,
    cleanup_orphan_committed_patches,
    clear_committed_patch_if_matches,
    extraction_note_for_patch,
    filter_extraction_for_patch,
    resolve_patch_revoked_facts,
    load_committed_patch,
    load_confirmed_patch_snapshots,
    save_confirmed_patch_snapshot,
    patch_hash,
)

UNSYNCED_STATUSES = ("pending", "running", "failed", "partial")
TERMINAL_STATUSES = ("succeeded", "failed", "partial", "cancelled")
MAX_SYNC_ATTEMPTS = 3

logger = logging.getLogger(__name__)

# 进程内同一节点只允许一个提取任务；避免旧任务被取消后仍与新任务并行。
_RUNNING_NODES: set[str] = set()
_RUNNING_LOCK = threading.Lock()

# 后台提取并发上限；避免多个任务同时打模型把线程/额度占满。
_SEMAPHORE: threading.BoundedSemaphore | None = None
_SEMAPHORE_LOCK = threading.Lock()


def _sync_semaphore() -> threading.BoundedSemaphore:
    global _SEMAPHORE
    with _SEMAPHORE_LOCK:
        if _SEMAPHORE is None:
            _SEMAPHORE = threading.BoundedSemaphore(
                max(1, int(get_settings().ledger_sync_max_concurrency))
            )
        return _SEMAPHORE


# 后台台账任务独立执行器：不占 FastAPI/anyio 的前台线程池。
_EXECUTOR: ThreadPoolExecutor | None = None
_EXECUTOR_LOCK = threading.Lock()


def _executor() -> ThreadPoolExecutor | None:
    """返回后台执行器；inline 模式返回 None，由 submit_job 同步执行。"""
    if get_settings().ledger_sync_inline:
        return None
    global _EXECUTOR
    with _EXECUTOR_LOCK:
        if _EXECUTOR is None:
            _EXECUTOR = ThreadPoolExecutor(
                max_workers=max(1, int(get_settings().ledger_sync_max_concurrency)),
                thread_name_prefix="ledger-sync",
            )
        return _EXECUTOR


def submit_job(job_id: str, session_factory: Callable[[], Session]) -> None:
    """提交后台提取任务；inline 模式（测试）同步执行。"""
    executor = _executor()
    if executor is None:
        run_job(job_id, session_factory)
        return
    executor.submit(run_job, job_id, session_factory)


def shutdown_executor() -> None:
    """应用关闭时停止接收新任务；排队任务取消，运行中的任务自然结束。"""
    global _EXECUTOR
    with _EXECUTOR_LOCK:
        executor = _EXECUTOR
        _EXECUTOR = None
    if executor is not None:
        executor.shutdown(wait=False, cancel_futures=True)


def _parse_iso(value: str | None) -> datetime | None:
    """解析项目里的 ISO 时间戳；兼容末尾 Z。"""
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def content_hash(text: str | None) -> str:
    """正文快照 hash；用于任务完成时判断结果是否已过期。"""
    return hashlib.sha256((text or "").encode("utf-8")).hexdigest()


@dataclass
class ExtractionContext:
    """一次提取所需的已有台账摘要与补丁 overlay。"""

    existing_summary: str
    patch: Any | None = None
    overlay: LedgerOverlay | None = None
    fingerprint: str = ""
    adopted_patches: tuple = ()
    effective_author_facts: frozenset = frozenset()


def build_extraction_context(
    session: Session,
    project: Project,
    node: Node,
    *,
    patch: Any | None = None,
    use_committed_marker: bool = True,
    include_confirmed_history: bool = True,
    replay_patch_hash: str | None = None,
) -> ExtractionContext:
    """与 `ledger:extract` 相同的台账摘要构造；gate 时显式忽略旧提交标记。"""
    effective_patch = patch
    adopted_patches = load_confirmed_patch_snapshots(session, node.id) if include_confirmed_history else ()
    if effective_patch is None and use_committed_marker:
        effective_patch = committed_patch_for_extraction(session, node)
        if replay_patch_hash is not None:
            if effective_patch is not None and patch_hash(effective_patch) != replay_patch_hash:
                raise AppError(409, "LEDGER_PATCH_UNCONFIRMED", "当前仍有其他待同步补丁", False)
            effective_patch = effective_patch or next(
                (item for item in adopted_patches if patch_hash(item) == replay_patch_hash), None
            )
            if effective_patch is None:
                raise AppError(409, "LEDGER_PATCH_UNCONFIRMED", "提取补丁尚未采用", False)
    # 显式 patch 是 gate 的尚未采用的临时覆盖；提交标记则已由保存事务写入
    # 作者版本。后者在 phase=before 中有效，不能再套 overlay（撤销目标已不存在，
    # 新增事件也会重复）。marker 仅为提取理由/过滤保留。
    overlay = (
        build_overlay(session, project, patch, node_id=node.id)
        if patch is not None
        else None
    )
    path = compute_path_to_node(session, project, node)
    valid_facts, valid_relations, open_events = ledger.collect_valid(
        session, project.id, path, node.id, phase="before"
    )
    signature = cache.fingerprint(
        project.id, project.title,
        [(n.id, n.parent_id, n.title, n.summary, n.content_generation, content_hash(n.content)) for n in path],
        cache.row_scope(valid_facts), cache.row_scope(valid_relations), cache.row_scope(open_events),
        effective_patch.model_dump() if effective_patch is not None else None,
        [item.model_dump() for item in adopted_patches],
    )
    if overlay is not None:
        valid_facts = overlay.apply_facts(valid_facts)
        valid_relations = overlay.apply_relations(valid_relations)
        open_events = overlay.apply_events(open_events)
    existing_summary = "\n\n".join(
        part
        for part in (
            render_fact_block(valid_facts, path),
            render_relation_block(
                valid_relations, path, events=open_events, node=node
            ),
            render_event_block(open_events, path, node=node),
            extraction_note_for_patch(effective_patch)
            if effective_patch is not None
            else "",
        )
        if part
    )
    author_facts = frozenset(
        _fact_key(row) for row in valid_facts
        if isinstance(row, OverlayFact) or (getattr(row, "_resolved_source", None) or getattr(row, "source", None)) == "author"
    )
    return ExtractionContext(
        existing_summary=existing_summary,
        patch=effective_patch,
        overlay=overlay,
        fingerprint=signature,
        adopted_patches=adopted_patches,
        effective_author_facts=author_facts,
    )


def _fact_key(row):
    getter = row.get if isinstance(row, dict) else lambda key, default=None: getattr(row, key, default)
    def norm(value):
        return str(value or "").strip().casefold()
    subject_id = norm(getter("subject_id"))
    return (norm(getter("subject_type") or "character"),
            "id:" + subject_id if subject_id else "name:" + norm(getter("subject_name")),
            norm(getter("predicate")), norm(getter("value")))


def filter_extraction_with_context(session, project, node, parsed, context):
    """Keep durable author edits effective for same confirmed manuscript.

    Temporary framing/review waivers expire when the pending marker is
    consumed; explicit, exact adopted-patch replay may opt into them again.
    """
    dropped = 0
    patches = list(context.adopted_patches)
    active_digest = patch_hash(context.patch) if context.patch is not None else None
    if context.patch is not None and active_digest not in {patch_hash(item) for item in patches}:
        patches.append(context.patch)

    facts = parsed.get("facts") if isinstance(parsed, dict) else None
    if patches and isinstance(facts, list):
        # A later author correction in this same confirmed chapter overrides a
        # formerly adopted AddFact/void. Base this on precise current effective
        # author identity and value, never on the older patch order alone.
        protected = {id(item) for item in facts
                     if isinstance(item, dict) and _fact_key(item) in context.effective_author_facts}
        filtered = {**parsed, "facts": [item for item in facts if id(item) not in protected]}
        for adopted in patches:
            filtered, count = filter_extraction_for_patch(
                filtered, adopted, revoked_facts=resolve_patch_revoked_facts(session, project, node, adopted),
                apply_temporary_rules=False,
            )
            dropped += count
        kept = {id(item) for item in filtered["facts"]} | protected
        parsed = {**filtered, "facts": [item for item in facts if id(item) in kept]}

    if context.patch is not None:
        # Only the active/requested patch supplies one-time framing; author
        # facts were already resolved against the full adopted sequence above.
        parsed, count = filter_extraction_for_patch(
            parsed, context.patch, apply_durable_rules=False,
        )
        dropped += count
    return parsed, dropped


def require_context(session, project, node, expected, **kwargs):
    """写锁内再次计算完整目标依赖，不相信进程内旧 ORM 快照。"""
    session.expire_all()
    current = build_extraction_context(session, project, node, **kwargs)
    if current.fingerprint != expected.fingerprint:
        raise AppError(409, "LEDGER_CONTEXT_STALE", "正文或依赖的台账已变化，请重试", True)
    return current


def lock_manuscript(session, node_id, project_id, generation, expected_content):
    """SQLite 条件写：锁持续到事务完成，因此读依赖后不能被另一个写事务抢先修改。"""
    result = session.execute(
        update(Node).where(Node.id == node_id, Node.project_id == project_id,
                           Node.content_generation == generation, Node.content == expected_content)
        .values(updated_at=Node.updated_at).execution_options(synchronize_session=False)
    )
    if result.rowcount != 1:
        raise AppError(409, "NODE_CONTENT_STALE", "正文已变化，请重新读取", True)
    return session.get(Node, node_id, populate_existing=True)


def get_request_fingerprint(job: LedgerSyncJob) -> str | None:
    """Read the immutable request receipt, independent of attempt/result status."""
    try:
        result = json.loads(job.result_json or "{}")
        value = result.get("request_fingerprint")
        return value if isinstance(value, str) else None
    except (AttributeError, ValueError, TypeError):
        return None


def store_job_result(job: LedgerSyncJob, result: dict | None) -> None:
    fingerprint = get_request_fingerprint(job)
    if fingerprint is None and result is None:
        job.result_json = None
    else:
        data = dict(result or {})
        if fingerprint is not None:
            data["request_fingerprint"] = fingerprint
        job.result_json = json.dumps(data, ensure_ascii=False)


def create_job(
    session: Session,
    *,
    project_id: str,
    node_id: str,
    content_hash_value: str,
    mode: str,
    revision_id: str | None = None,
    idempotency_key: str | None = None,
    patch_hash_value: str | None = None,
    request_fingerprint: str | None = None,
) -> LedgerSyncJob:
    """创建 pending 任务；调用方负责与正文同一事务提交。"""
    node = session.get(Node, node_id)
    if node is None or node.project_id != project_id:
        raise AppError(404, "NODE_NOT_FOUND", "节点不存在或不属于项目")
    job = LedgerSyncJob(
        project_id=project_id,
        node_id=node_id,
        revision_id=revision_id,
        content_hash=content_hash_value,
        content_generation=node.content_generation,
        patch_hash=patch_hash_value,
        mode=mode,
        status="pending",
        attempts=0,
        idempotency_key=idempotency_key,
        result_json=json.dumps({"request_fingerprint": request_fingerprint}) if request_fingerprint else None,
    )
    session.add(job)
    session.flush()
    return job


def find_job_by_idempotency(
    session: Session, node_id: str, idempotency_key: str
) -> LedgerSyncJob | None:
    """同一节点 + 同一幂等键只允许一条任务。"""
    return session.scalar(
        select(LedgerSyncJob).where(
            LedgerSyncJob.node_id == node_id,
            LedgerSyncJob.idempotency_key == idempotency_key,
        )
    )


def _is_sync_job():
    """Metadata/no-op receipts shouldn't mask the actual latest sync task."""
    reason = case(
        (func.json_valid(LedgerSyncJob.result_json), func.json_extract(LedgerSyncJob.result_json, "$.reason")),
        else_=None,
    )
    # reason 也可能来自模型，不能让它单独决定任务是否隐藏。纯元数据收据
    # 在保存事务内直接完成，无提取尝试，也不携带方向补丁。
    return ~(
        (LedgerSyncJob.mode == "background")
        & (LedgerSyncJob.status == "succeeded")
        & (LedgerSyncJob.attempts == 0)
        & LedgerSyncJob.patch_hash.is_(None)
        & (func.coalesce(reason, "") == "metadata_only")
    )


def latest_job_for_node(session: Session, node_id: str) -> LedgerSyncJob | None:
    """按任务同秒插入顺序查询最新收据，不允许旧版或旧补丁重新认领。"""
    return session.scalar(
        select(LedgerSyncJob).where(LedgerSyncJob.node_id == node_id, _is_sync_job()).order_by(
            LedgerSyncJob.created_at.desc(),
            literal_column("ledger_sync_jobs.rowid").desc(),
        ).limit(1)
    )


def committed_patch_for_extraction(session: Session, node: Node):
    """Resolve the single current manuscript marker, with a proven legacy-job fallback."""
    # No marker means nothing to apply. If one exists but cannot be verified,
    # preserve it for audit and refuse the model call instead of silently losing
    # authors' confirmed patch semantics.
    if session.get(AppConfig, f"{PATCH_COMMIT_KEY_PREFIX}{node.id}") is None:
        return None
    patch = load_committed_patch(session, node.id, require_current_version=True)
    if patch is None:
        patch = load_committed_patch(
            session, node.id, require_current_version=True,
            legacy_job=latest_job_for_node(session, node.id),
        )
    if patch is None:
        raise AppError(409, "LEDGER_PATCH_SNAPSHOT_STALE",
                       "已提交补丁的稿件来源无法确认，请核对后重新保存", False)
    return patch


def cancel_open_jobs(
    session: Session,
    node_id: str,
    *,
    reason: str = "已被同一章节的新保存取代",
) -> int:
    """同一章新保存时取消未结束的旧任务。"""
    jobs = session.scalars(
        select(LedgerSyncJob).where(
            LedgerSyncJob.node_id == node_id,
            LedgerSyncJob.status.in_(("pending", "running")),
        )
    ).all()
    now = utc_now_iso()
    for job in jobs:
        job.status = "cancelled"
        job.last_error_code = "LEDGER_SYNC_SUPERSEDED"
        job.last_error_message = reason
        job.finished_at = now
    return len(jobs)


def _latest_ids_select(
    *,
    project_id: str | None = None,
    node_ids: set[str] | None = None,
):
    """每节点最新一条任务的 id 子查询；用窗口函数避免全量载入历史。"""
    ranked = select(
        LedgerSyncJob.id.label("id"),
        func.row_number()
        .over(
            partition_by=LedgerSyncJob.node_id,
            order_by=(
                LedgerSyncJob.created_at.desc(),
                literal_column("ledger_sync_jobs.rowid").desc(),
            ),
        )
        .label("rn"),
    ).where(_is_sync_job())
    if project_id is not None:
        ranked = ranked.where(LedgerSyncJob.project_id == project_id)
    if node_ids is not None:
        ranked = ranked.where(LedgerSyncJob.node_id.in_(node_ids))
    sub = ranked.subquery()
    return select(sub.c.id).where(sub.c.rn == 1)


def latest_jobs_by_node(
    session: Session,
    project_id: str,
    *,
    node_ids: set[str] | None = None,
    statuses: tuple[str, ...] | None = None,
) -> list[LedgerSyncJob]:
    """每个节点取最新一条任务，再按状态过滤。"""
    if node_ids is not None and not node_ids:
        return []
    statement = select(LedgerSyncJob).where(
        LedgerSyncJob.project_id == project_id,
        LedgerSyncJob.id.in_(
            _latest_ids_select(project_id=project_id, node_ids=node_ids)
        ),
    )
    if statuses is not None:
        # 清空正文不产生提取任务。旧稿的失败收据仍留档，不能再向作者
        # 提示重试已经过期的任务。
        statement = statement.join(Node, Node.id == LedgerSyncJob.node_id).where(
            LedgerSyncJob.status.in_(statuses),
            LedgerSyncJob.content_generation == Node.content_generation,
        )
    return list(session.scalars(statement).all())


def _hold_job_snapshot(session: Session, job: LedgerSyncJob) -> bool:
    """Read-then-decide maintenance must not overwrite a newer worker/heartbeat."""
    matched = session.execute(update(LedgerSyncJob).where(
        LedgerSyncJob.id == job.id,
        LedgerSyncJob.status == job.status,
        LedgerSyncJob.claim_token == job.claim_token,
        LedgerSyncJob.heartbeat_at == job.heartbeat_at,
        LedgerSyncJob.started_at == job.started_at,
        LedgerSyncJob.attempts == job.attempts,
    ).values(heartbeat_at=LedgerSyncJob.heartbeat_at).execution_options(synchronize_session=False))
    return matched.rowcount == 1


def recover_interrupted_jobs(session: Session) -> list[str]:
    """启动时把遗留 running 重置为 pending，返回所有需要补跑的 pending id。

    attempts 已达上限的任务直接 failed，不再无限补跑；同时清理孤儿补丁标记。
    """
    now = utc_now_iso()
    stale_before = datetime.now(timezone.utc) - timedelta(
        seconds=max(1, int(get_settings().ledger_sync_stale_seconds))
    )
    interrupted = session.scalars(
        select(LedgerSyncJob).where(LedgerSyncJob.status == "running")
    ).all()
    for job in interrupted:
        # 只看心跳/启动时间：created_at 是「建任务」的时间，不代表有人持有；
        # 用它兜底会把「刚建好、还在队列里」的 running 误判成新鲜。
        stamp = _parse_iso(job.heartbeat_at or job.started_at)
        if stamp is not None and stamp > stale_before:
            # 心跳还新鲜：另一个进程正在跑，启动恢复不能抢。
            continue
        if not _hold_job_snapshot(session, job):
            continue
        if int(job.attempts or 0) >= MAX_SYNC_ATTEMPTS:
            _finish(
                job,
                "failed",
                code="LEDGER_SYNC_RETRY_EXHAUSTED",
                message="补跑次数已达上限，任务标记失败",
            )
        else:
            job.status = "pending"
            job.claim_token = None
            job.next_retry_at = now
            job.started_at = None
            job.heartbeat_at = None
    pending = session.scalars(
        select(LedgerSyncJob).where(LedgerSyncJob.status == "pending")
    ).all()
    for job in pending:
        if int(job.attempts or 0) >= MAX_SYNC_ATTEMPTS and _hold_job_snapshot(session, job):
            _finish(
                job,
                "failed",
                code="LEDGER_SYNC_RETRY_EXHAUSTED",
                message="补跑次数已达上限，任务标记失败",
            )
    cleanup_orphan_committed_patches(session)
    session.commit()
    return list(
        session.scalars(
            select(LedgerSyncJob.id).where(LedgerSyncJob.status == "pending")
        ).all()
    )


def process_pending_jobs(
    session_factory: Callable[[], Session],
    job_ids: list[str] | None = None,
) -> None:
    """逐个执行待补跑任务；单条异常不影响后续任务。"""
    if job_ids is None:
        with session_factory() as session:
            job_ids = list(
                session.scalars(
                    select(LedgerSyncJob.id).where(
                        LedgerSyncJob.status == "pending"
                    )
                ).all()
            )
    for job_id in job_ids:
        try:
            run_job(job_id, session_factory)
        except Exception:  # noqa: BLE001 - 一条任务失败不能中断整批
            logger.error("ledger sync job %s failed before run_job", job_id)


def retry_job(session: Session, job: LedgerSyncJob) -> LedgerSyncJob:
    """用户手动重试失败/部分成功的任务，再调度一次后台执行。"""
    if job.status not in ("failed", "partial", "cancelled"):
        raise AppError(
            409,
            "LEDGER_SYNC_JOB_NOT_RETRYABLE",
            "只有未同步完成或已取消的任务可以手动重试",
        )
    node = session.get(Node, job.node_id)
    if node is None or node.project_id != job.project_id or node.content_generation != job.content_generation or content_hash(node.content) != job.content_hash:
        raise AppError(409, "LEDGER_SYNC_JOB_SUPERSEDED", "任务稿件已过期")
    # 获取当前稿写锁后重新判断状态和最新任务，防止别人保存新稿/新补丁
    # 或重复点击重试时，把旧任务从 cancelled/failed 又改成 pending。
    lock_manuscript(session, node.id, job.project_id, job.content_generation, node.content)
    session.expire_all()
    if job.status not in ("failed", "partial", "cancelled"):
        raise AppError(409, "LEDGER_SYNC_JOB_NOT_RETRYABLE",
                       "只有未同步完成或已取消的任务可以手动重试")
    newest = latest_job_for_node(session, job.node_id)
    if newest is not None and newest.id != job.id:
        raise AppError(
            409,
            "LEDGER_SYNC_JOB_SUPERSEDED",
            "该章节已有更新的同步任务，请刷新后重试",
        )
    job.status = "pending"
    job.claim_token = None
    job.last_error_code = None
    job.last_error_message = None
    job.next_retry_at = None
    job.finished_at = None
    job.started_at = None
    job.heartbeat_at = None
    job.skipped = 0
    store_job_result(job, None)
    session.commit()
    return job


def fail_stale_running_jobs(
    session: Session, timeout_seconds: int | None = None
) -> int:
    """把超过 timeout 无心跳的 running 任务标 failed；不自动重试。"""
    timeout = (
        timeout_seconds
        if timeout_seconds is not None
        else int(get_settings().ledger_sync_stale_seconds)
    )
    cutoff = datetime.now(timezone.utc) - timedelta(seconds=max(1, timeout))
    stale: list[LedgerSyncJob] = []
    for job in session.scalars(
        select(LedgerSyncJob).where(LedgerSyncJob.status == "running")
    ).all():
        stamp = _parse_iso(job.heartbeat_at or job.started_at or job.created_at)
        if stamp is None or stamp > cutoff:
            continue
        if not _hold_job_snapshot(session, job):
            continue
        _finish(
            job,
            "failed",
            code="LEDGER_SYNC_STALE",
            message=f"任务超过 {timeout} 秒无心跳，已标记失败",
        )
        job.heartbeat_at = utc_now_iso()
        stale.append(job)
    if stale:
        session.commit()
    return len(stale)


def watchdog_loop(
    session_factory: Callable[[], Session],
    stop_event: threading.Event,
    *,
    interval_seconds: int | None = None,
    timeout_seconds: int | None = None,
) -> None:
    """周期清理卡死任务；线程异常只记日志，不终止循环。"""
    settings = get_settings()
    interval = (
        interval_seconds
        if interval_seconds is not None
        else int(settings.ledger_sync_watchdog_interval_seconds)
    )
    timeout = (
        timeout_seconds
        if timeout_seconds is not None
        else int(settings.ledger_sync_stale_seconds)
    )
    while not stop_event.wait(max(1, interval)):
        try:
            with session_factory() as session:
                fail_stale_running_jobs(session, timeout)
        except Exception:  # noqa: BLE001 - 看门狗不能因单次失败退出
            logger.error("ledger sync watchdog tick failed")


def cleanup_old_jobs(session: Session, retention_days: int | None = None) -> int:
    """清理旧的无幂等键任务；带键收据保留至节点删除，避免历史补丁再次应用。"""
    days = (
        retention_days
        if retention_days is not None
        else int(get_settings().ledger_sync_retention_days)
    )
    cutoff_dt = datetime.now(timezone.utc) - timedelta(days=max(1, days))
    cutoff = cutoff_dt.replace(microsecond=0).isoformat().replace("+00:00", "Z")
    result = session.execute(
        delete(LedgerSyncJob).where(
            LedgerSyncJob.created_at < cutoff,
            LedgerSyncJob.status.in_(TERMINAL_STATUSES),
            LedgerSyncJob.idempotency_key.is_(None),
            LedgerSyncJob.id.not_in(_latest_ids_select()),
        )
    )
    session.commit()
    return int(result.rowcount or 0)


def _finish(
    job: LedgerSyncJob,
    status: str,
    *,
    code: str | None = None,
    message: str | None = None,
) -> None:
    job.status = status
    job.last_error_code = code
    job.last_error_message = message
    job.next_retry_at = None
    job.finished_at = utc_now_iso()


def _mark_unexpected_failure(
    job_id: str,
    session_factory: Callable[[], Session],
    exc: Exception,
) -> None:
    """兜底：任务在进入主 try 之前/之外抛错时，也要把状态落到 failed。"""
    try:
        with session_factory() as session:
            job = session.get(LedgerSyncJob, job_id)
            # 无认领令牌的异常兜底不得覆盖别的 worker 正在持有的任务。
            if job is None or job.status != "pending" or not _hold_job_snapshot(session, job):
                return
            _finish(
                job,
                "failed",
                code="LEDGER_SYNC_UNEXPECTED",
                message=f"台账同步异常（{type(exc).__name__}）",
            )
            job.heartbeat_at = utc_now_iso()
            session.commit()
    except Exception:  # noqa: BLE001 - 兜底不能再抛
        logger.error("failed to mark ledger sync job %s failed", job_id)


def run_job(job_id: str, session_factory: Callable[[], Session]) -> None:
    """执行一条后台同步任务；异常只落任务状态，不影响已保存正文或整批补跑。"""
    try:
        for _ in range(MAX_SYNC_ATTEMPTS):
            if not _run_job(job_id, session_factory):
                break
    except Exception as exc:  # noqa: BLE001 - 单条任务异常不能中断整批
        logger.error("ledger sync job %s crashed (%s)", job_id, type(exc).__name__)
        _mark_unexpected_failure(job_id, session_factory, exc)


def _claim_job(session: Session, job_id: str) -> bool:
    """原子认领：只有把 pending 改成 running 的那个进程能执行。

    多 worker 部署时，两个进程会同时看到同一条 pending。「先读再判断」在
    提交前有窗口，会把同一章提取两遍（双份 llm_calls、双份台账写入）；
    这里用一条 UPDATE 的 rowcount 做裁决，谁改到 1 行谁执行。
    """
    now = utc_now_iso()
    token = uuid4().hex
    result = session.execute(
        update(LedgerSyncJob)
        .where(
            LedgerSyncJob.id == job_id,
            LedgerSyncJob.status == "pending",
        )
        .values(
            status="running",
            claim_token=token,
            next_retry_at=None,
            # 重试时保留第一次进入 running 的时间，与旧 _touch 的语义一致。
            started_at=func.coalesce(LedgerSyncJob.started_at, now),
            heartbeat_at=now,
        )
    )
    claimed = result.rowcount == 1
    session.commit()
    return claimed


def _hold_running_claim(session: Session, job_id: str, claim: str) -> bool:
    """条件写取得当前认领权和 SQLite 写锁；调用方处理 commit/rollback。"""
    result = session.execute(update(LedgerSyncJob).where(
        LedgerSyncJob.id == job_id,
        LedgerSyncJob.status == "running",
        LedgerSyncJob.claim_token == claim,
    ).values(heartbeat_at=utc_now_iso()).execution_options(synchronize_session=False))
    return result.rowcount == 1


def _run_job(job_id: str, session_factory: Callable[[], Session]) -> bool | None:
    with session_factory() as session:
        # 先认领再干活：认领失败说明另一个进程已经接手，直接退出。
        if not _claim_job(session, job_id):
            return
        job = session.get(LedgerSyncJob, job_id)
        if job is None:  # 认领成功却读不到只可能是数据被并发删除，防御
            return

        node = session.get(Node, job.node_id)
        if node is None:
            _finish(job, "cancelled", code="LEDGER_NODE_DELETED", message="节点已删除，任务取消")
            clear_committed_patch_if_matches(
                session, job.node_id, job.patch_hash
            )
            session.commit()
            return

        claim = job.claim_token
        generation = job.content_generation
        patch_digest = job.patch_hash
        if node.project_id != job.project_id or node.content_generation != generation or content_hash(node.content) != job.content_hash:
            _finish(
                job,
                "cancelled",
                code="LEDGER_SYNC_STALE",
                message="正文已变化，旧提取结果丢弃",
            )
            session.commit()
            return

        project = session.get(Project, job.project_id)
        if project is None:
            _finish(job, "cancelled", code="PROJECT_NOT_FOUND", message="项目不存在，任务取消")
            clear_committed_patch_if_matches(
                session, job.node_id, job.patch_hash
            )
            session.commit()
            return

        # 状态与 started_at 已在 _claim_job 里原子写入，这里不再重复提交。

        error: AppError | None = None
        try:
            context = build_extraction_context(session, project, node)
            context_digest = patch_hash(context.patch) if context.patch is not None else None
            if context_digest != patch_digest:
                raise AppError(409, "LEDGER_PATCH_SNAPSHOT_STALE",
                               "本任务的已提交补丁缺失或已变化，请核对当前稿件", False)
            prompt_project_id = project.id
            prompt_project_title = project.title
            prompt_node_title = node.title
            prompt_node_summary = node.summary
            raw_content = node.content
            prompt_text = raw_content or ""
            # 提取期间不持有 SQLite 读事务：独立日志 session 需要写入
            # llm_calls；这里的 rollback 不撤销任何业务写入（只提交过 running 状态）。
            if not _hold_running_claim(session, job_id, claim):
                session.rollback()
                return
            session.commit()
            session.rollback()

            def keep_going() -> bool:
                """取消检查 + 心跳；每次模型尝试前调用。"""
                with session_factory() as check:
                    owned = _hold_running_claim(check, job_id, claim)
                    check.commit()
                    return owned

            # 旧任务即使还在等待模型，也不能吞掉新代次任务。
            with _sync_semaphore():
                outcome = run_ledger_extraction(
                    project_id=prompt_project_id,
                    project_title=prompt_project_title,
                    node_title=prompt_node_title,
                    node_summary=prompt_node_summary,
                    text=prompt_text,
                    existing_summary=context.existing_summary,
                    strict=False,
                    allow_empty=True,
                    session_factory=session_factory,
                    should_continue=keep_going,
                )
            session.rollback()
            # 原子认领所有权 + 持有 SQLite 写锁；后续依赖重算和业务写入一起提交。
            if not _hold_running_claim(session, job_id, claim):
                session.rollback()
                return
            job_now = session.get(LedgerSyncJob, job_id, populate_existing=True)
            node_now = lock_manuscript(session, job_now.node_id, prompt_project_id, generation, raw_content)
            project = session.get(Project, prompt_project_id, populate_existing=True)
            require_context(session, project, node_now, context)
            if job_now.patch_hash != patch_digest:
                raise AppError(409, "LEDGER_CONTEXT_STALE", "任务补丁已变更", True)

            ledger.validate_extraction_scope(session, project, node_now, outcome.parsed,
                                             source="confirmed_text")
            uncertain_rejections: dict[str, int] = {}
            invalid_rejections: dict[str, int] = {}
            invalid_reasons: dict[str, int] = {}
            parsed = validate_confirmed_extraction(
                outcome.parsed, node_now.content or "", strict=False,
                uncertain_rejections=uncertain_rejections,
                invalid_rejections=invalid_rejections, invalid_reasons=invalid_reasons,
            )
            parsed, dropped = filter_extraction_with_context(session, project, node_now, parsed, context)
            counts = ledger.apply_extraction(
                session, project, node_now, parsed, source="confirmed_text"
            )
            # 只有「字段无效被跳过」才算 partial；补丁解释掉的条目是预期行为。
            skipped = sum(
                int(part.get("skipped", 0)) for part in counts.values()
            )
            if dropped:
                counts["facts"]["skipped"] += dropped
            deferred = ledger.mark_due_events_deferred(
                session, project.id, node_now.id
            )
            job_now.attempts += outcome.attempts
            job_now.skipped = skipped
            store_job_result(job_now, {
                    "counts": counts,
                    "deferred_count": deferred,
                    "no_changes": outcome.no_changes,
                    "reason": outcome.reason,
                    "accepted_empty": outcome.accepted_empty,
                    "skipped": skipped,
                    "uncertain_skipped": uncertain_rejections,
                    "invalid_evidence_skipped": invalid_rejections,
                    "invalid_evidence_reasons": invalid_reasons,
                })
            job_now.last_error_code = None
            job_now.last_error_message = None
            job_now.next_retry_at = None
            job_now.heartbeat_at = utc_now_iso()
            job_now.finished_at = utc_now_iso()
            job_now.status = "partial" if skipped > 0 or uncertain_rejections or invalid_rejections or outcome.accepted_empty else "succeeded"
            # 只有完整成功才消费 marker。partial 重试同稿仍需保留过滤语义；
            # 同一个任务认领/版本/hash 在写锁内核验后才可清除。
            if job_now.status == "succeeded":
                if context.patch is not None:
                    # A verified old pending marker may predate durable snapshots.
                    save_confirmed_patch_snapshot(session, node_now.id, context.patch, patch_hash(context.patch))
                clear_committed_patch_if_matches(session, node_now.id, job_now.patch_hash)
            session.commit()
            return
        except AppError as exc:
            error = exc
        except Exception as exc:  # noqa: BLE001 - 任务失败必须可见
            error = AppError(
                500,
                "LEDGER_SYNC_UNEXPECTED",
                f"台账同步异常（{type(exc).__name__}）",
                True,
                details={"attempts": 1},
            )

        session.rollback()
        # 失败结算同样要持有认领权；不能在 SELECT 后另一个 worker 已经
        # 认领的窗口覆盖其 running/succeeded 状态。
        if not _hold_running_claim(session, job_id, claim):
            session.rollback()
            return
        job_now = session.get(LedgerSyncJob, job_id, populate_existing=True)
        attempts = int(error.details.get("attempts") or 1)
        job_now.attempts += attempts
        # 祖先或作者状态在本次提取期间变了，但当前稿仍有效：重新认领、
        # 重新构造依赖并限次补跑，而不是吞掉最后一版任务。
        if error.code == "LEDGER_CONTEXT_STALE" and job_now.attempts < MAX_SYNC_ATTEMPTS:
            job_now.status = "pending"
            job_now.claim_token = None
            job_now.started_at = None
            job_now.heartbeat_at = None
            session.commit()
            return True
        last_code = str(error.details.get("last_error_code") or error.code)
        last_message = str(
            error.details.get("last_error_message") or error.message
        )
        _finish(
            job_now,
            "failed",
            code=last_code,
            message=last_message,
        )
        job_now.heartbeat_at = utc_now_iso()
        session.commit()
