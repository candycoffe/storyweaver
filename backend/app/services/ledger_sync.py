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
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import delete, func, literal_column, select, update
from sqlalchemy.orm import Session

from app.config import get_settings
from app.errors import AppError
from app.llm.context_pack import (
    render_event_block,
    render_fact_block,
    render_relation_block,
)
from app.llm.ledger_extraction import run_ledger_extraction
from app.models import LedgerSyncJob, Node, Project, utc_now_iso
from app.path_service import compute_active_path
from app.services import ledger
from app.services.ledger_patch import (
    LedgerOverlay,
    build_overlay,
    cleanup_orphan_committed_patches,
    clear_committed_patch_if_matches,
    extraction_note_for_patch,
    filter_extraction_for_patch,
    load_committed_patch,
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


def _touch(job: LedgerSyncJob, *, started: bool = False) -> None:
    """更新任务心跳；running 期间看门狗据此判断是否卡死。"""
    now = utc_now_iso()
    job.heartbeat_at = now
    if started and job.started_at is None:
        job.started_at = now


def content_hash(text: str | None) -> str:
    """正文快照 hash；用于任务完成时判断结果是否已过期。"""
    return hashlib.sha256((text or "").encode("utf-8")).hexdigest()


@dataclass
class ExtractionContext:
    """一次提取所需的已有台账摘要与补丁 overlay。"""

    existing_summary: str
    patch: Any | None = None
    overlay: LedgerOverlay | None = None


def build_extraction_context(
    session: Session,
    project: Project,
    node: Node,
    *,
    patch: Any | None = None,
    use_committed_marker: bool = True,
) -> ExtractionContext:
    """与 `ledger:extract` 相同的台账摘要构造；gate 时显式忽略旧提交标记。"""
    effective_patch = patch
    if effective_patch is None and use_committed_marker:
        effective_patch = load_committed_patch(session, node.id)
    overlay = (
        build_overlay(session, project, effective_patch, node_id=node.id)
        if effective_patch is not None
        else None
    )
    path = compute_active_path(session, project.id)
    valid_facts, valid_relations, open_events = ledger.collect_valid(
        session, project.id, path, node.id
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
    return ExtractionContext(
        existing_summary=existing_summary,
        patch=effective_patch,
        overlay=overlay,
    )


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
) -> LedgerSyncJob:
    """创建 pending 任务；调用方负责与正文同一事务提交。"""
    job = LedgerSyncJob(
        project_id=project_id,
        node_id=node_id,
        revision_id=revision_id,
        content_hash=content_hash_value,
        patch_hash=patch_hash_value,
        mode=mode,
        status="pending",
        attempts=0,
        idempotency_key=idempotency_key,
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
    )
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
        statement = statement.where(LedgerSyncJob.status.in_(statuses))
    return list(session.scalars(statement).all())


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
        if int(job.attempts or 0) >= MAX_SYNC_ATTEMPTS:
            _finish(
                job,
                "failed",
                code="LEDGER_SYNC_RETRY_EXHAUSTED",
                message="补跑次数已达上限，任务标记失败",
            )
        else:
            job.status = "pending"
            job.next_retry_at = now
            job.started_at = None
            job.heartbeat_at = None
    pending = session.scalars(
        select(LedgerSyncJob).where(LedgerSyncJob.status == "pending")
    ).all()
    for job in pending:
        if int(job.attempts or 0) >= MAX_SYNC_ATTEMPTS:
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
            logger.exception("ledger sync job %s failed before run_job", job_id)


def retry_job(session: Session, job: LedgerSyncJob) -> LedgerSyncJob:
    """用户手动重试失败/部分成功的任务，再调度一次后台执行。"""
    if job.status not in ("failed", "partial", "cancelled"):
        raise AppError(
            409,
            "LEDGER_SYNC_JOB_NOT_RETRYABLE",
            "只有未同步完成或已取消的任务可以手动重试",
        )
    newer = session.scalar(
        select(LedgerSyncJob)
        .where(
            LedgerSyncJob.node_id == job.node_id,
            LedgerSyncJob.id != job.id,
            LedgerSyncJob.status.in_(("pending", "running")),
        )
        .limit(1)
    )
    if newer is not None:
        raise AppError(
            409,
            "LEDGER_SYNC_JOB_SUPERSEDED",
            "该章节已有更新的同步任务，请刷新后重试",
        )
    job.status = "pending"
    job.last_error_code = None
    job.last_error_message = None
    job.next_retry_at = None
    job.finished_at = None
    job.started_at = None
    job.heartbeat_at = None
    job.skipped = 0
    job.result_json = None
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
            logger.exception("ledger sync watchdog tick failed")


def cleanup_old_jobs(session: Session, retention_days: int | None = None) -> int:
    """删除超过保留期、且不是该节点最新一条的终态任务。"""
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
            if job is None or job.status not in ("pending", "running"):
                return
            _finish(
                job,
                "failed",
                code="LEDGER_SYNC_UNEXPECTED",
                message=f"台账同步异常：{exc}",
            )
            job.heartbeat_at = utc_now_iso()
            session.commit()
    except Exception:  # noqa: BLE001 - 兜底不能再抛
        logger.exception("failed to mark ledger sync job %s failed", job_id)


def run_job(job_id: str, session_factory: Callable[[], Session]) -> None:
    """执行一条后台同步任务；异常只落任务状态，不影响已保存正文或整批补跑。"""
    try:
        _run_job(job_id, session_factory)
    except Exception as exc:  # noqa: BLE001 - 单条任务异常不能中断整批
        logger.exception("ledger sync job %s crashed", job_id)
        _mark_unexpected_failure(job_id, session_factory, exc)


def _claim_job(session: Session, job_id: str) -> bool:
    """原子认领：只有把 pending 改成 running 的那个进程能执行。

    多 worker 部署时，两个进程会同时看到同一条 pending。「先读再判断」在
    提交前有窗口，会把同一章提取两遍（双份 llm_calls、双份台账写入）；
    这里用一条 UPDATE 的 rowcount 做裁决，谁改到 1 行谁执行。
    """
    now = utc_now_iso()
    result = session.execute(
        update(LedgerSyncJob)
        .where(
            LedgerSyncJob.id == job_id,
            LedgerSyncJob.status == "pending",
        )
        .values(
            status="running",
            next_retry_at=None,
            # 重试时保留第一次进入 running 的时间，与旧 _touch 的语义一致。
            started_at=func.coalesce(LedgerSyncJob.started_at, now),
            heartbeat_at=now,
        )
    )
    claimed = result.rowcount == 1
    session.commit()
    return claimed


def _run_job(job_id: str, session_factory: Callable[[], Session]) -> None:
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

        if content_hash(node.content) != job.content_hash:
            _finish(
                job,
                "cancelled",
                code="LEDGER_SYNC_STALE",
                message="正文已变化，旧提取结果丢弃",
            )
            clear_committed_patch_if_matches(
                session, job.node_id, job.patch_hash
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
            prompt_project_id = project.id
            prompt_project_title = project.title
            prompt_node_title = node.title
            prompt_node_summary = node.summary
            prompt_text = node.content or ""
            # 提取期间不持有 SQLite 读事务：独立日志 session 需要写入
            # llm_calls；这里的 rollback 不撤销任何业务写入（只提交过 running 状态）。
            _touch(job)
            session.commit()
            session.rollback()

            def keep_going() -> bool:
                """取消检查 + 心跳；每次模型尝试前调用。"""
                with session_factory() as check:
                    row = check.get(LedgerSyncJob, job_id)
                    if row is None or row.status != "running":
                        return False
                    row.heartbeat_at = utc_now_iso()
                    check.commit()
                    return True

            # 同一节点只允许一个提取任务并行；重复任务直接取消。
            with _RUNNING_LOCK:
                if job.node_id in _RUNNING_NODES:
                    _finish(
                        job,
                        "cancelled",
                        code="LEDGER_SYNC_SUPERSEDED",
                        message="该章节已有运行中的同步任务",
                    )
                    session.commit()
                    return
                _RUNNING_NODES.add(job.node_id)
            try:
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
            finally:
                with _RUNNING_LOCK:
                    _RUNNING_NODES.discard(job.node_id)
            # 提取期间可能有新保存：重新读库后再决定是否落库。
            session.expire_all()
            node_now = session.get(Node, job.node_id)
            job_now = session.get(LedgerSyncJob, job.id)
            if job_now is None or job_now.status != "running":
                return
            if node_now is None or content_hash(node_now.content) != job.content_hash:
                _finish(
                    job_now,
                    "cancelled",
                    code="LEDGER_SYNC_STALE",
                    message="正文已变化，旧提取结果丢弃",
                )
                clear_committed_patch_if_matches(
                    session, job_now.node_id, job_now.patch_hash
                )
                session.commit()
                return

            parsed = outcome.parsed
            dropped = 0
            if context.patch is not None:
                parsed, dropped = filter_extraction_for_patch(
                    parsed, context.patch
                )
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
            job_now.result_json = json.dumps(
                {
                    "counts": counts,
                    "deferred_count": deferred,
                    "no_changes": outcome.no_changes,
                    "reason": outcome.reason,
                    "accepted_empty": outcome.accepted_empty,
                    "skipped": skipped,
                },
                ensure_ascii=False,
            )
            job_now.last_error_code = None
            job_now.last_error_message = None
            job_now.next_retry_at = None
            job_now.heartbeat_at = utc_now_iso()
            job_now.finished_at = utc_now_iso()
            job_now.status = "partial" if skipped > 0 else "succeeded"
            # 提取成功（含 partial）后补丁已消费；只清属于自己的 marker，
            # 避免误删并发新保存写入的另一个补丁。失败/回滚时保留。
            clear_committed_patch_if_matches(
                session, node_now.id, job_now.patch_hash
            )
            session.commit()
            return
        except AppError as exc:
            error = exc
        except Exception as exc:  # noqa: BLE001 - 任务失败必须可见
            error = AppError(
                500,
                "LEDGER_SYNC_UNEXPECTED",
                f"台账同步异常：{exc}",
                True,
                details={"attempts": 1},
            )

        session.rollback()
        job_now = session.get(LedgerSyncJob, job_id)
        if job_now is None or job_now.status != "running":
            return
        attempts = int(error.details.get("attempts") or 1)
        job_now.attempts += attempts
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