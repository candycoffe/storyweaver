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
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from sqlalchemy import literal_column, select
from sqlalchemy.orm import Session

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


def latest_jobs_by_node(
    session: Session,
    project_id: str,
    *,
    node_ids: set[str] | None = None,
    statuses: tuple[str, ...] | None = None,
) -> list[LedgerSyncJob]:
    """每个节点取最新一条任务，再按状态过滤。"""
    statement = select(LedgerSyncJob).where(
        LedgerSyncJob.project_id == project_id
    )
    if node_ids is not None:
        if not node_ids:
            return []
        statement = statement.where(LedgerSyncJob.node_id.in_(node_ids))
    statement = statement.order_by(
        LedgerSyncJob.created_at.desc(),
        literal_column("ledger_sync_jobs.rowid").desc(),
    )
    latest: dict[str, LedgerSyncJob] = {}
    for job in session.scalars(statement).all():
        latest.setdefault(job.node_id, job)
    jobs = list(latest.values())
    if statuses is not None:
        jobs = [job for job in jobs if job.status in statuses]
    return jobs


def recover_interrupted_jobs(session: Session) -> list[str]:
    """启动时把遗留 running 重置为 pending，返回所有需要补跑的 pending id。

    同时清理节点已删除的孤儿补丁提交标记。
    """
    jobs = session.scalars(
        select(LedgerSyncJob).where(LedgerSyncJob.status == "running")
    ).all()
    now = utc_now_iso()
    for job in jobs:
        job.status = "pending"
        job.next_retry_at = now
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
    """逐个执行待补跑任务；启动线程与测试共用。"""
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
        run_job(job_id, session_factory)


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
    job.skipped = 0
    job.result_json = None
    session.commit()
    return job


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


def run_job(job_id: str, session_factory: Callable[[], Session]) -> None:
    """执行一条后台同步任务；异常只落任务状态，不影响已保存正文。"""
    with session_factory() as session:
        job = session.get(LedgerSyncJob, job_id)
        if job is None or job.status != "pending":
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

        job.status = "running"
        job.next_retry_at = None
        session.commit()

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
            session.rollback()
            outcome = run_ledger_extraction(
                project_id=prompt_project_id,
                project_title=prompt_project_title,
                node_title=prompt_node_title,
                node_summary=prompt_node_summary,
                text=prompt_text,
                existing_summary=context.existing_summary,
                strict=False,
                allow_empty=False,
                session_factory=session_factory,
            )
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
        session.commit()