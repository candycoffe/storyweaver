"""正文保存与台账同步的唯一写入路径。

旧节点 PATCH 和 Agent 提案确认都通过本模块写入正文。调用方只负责参数
校验和响应映射；正文 hash、版本、补丁选择、gate/background 同步及事务
边界在这里统一处理。
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Literal

from sqlalchemy import update
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import session_factory_for
from app.errors import AppError
from app.llm.ledger_extraction import run_ledger_extraction
from app.models import LedgerSyncJob, Node, Project, utc_now_iso
from app.path_service import compute_active_path
from app.revisions import record_revision
from app.schemas import LedgerPatch
from app.services import ledger, ledger_sync, outline, summaries
from app.services.consistency_audit import audit_draft
from app.services.ledger_patch import (
    LedgerOverlay,
    build_overlay,
    clear_committed_patch,
    commit_overlay,
    filter_extraction_for_patch,
    find_unapplied_patch_events,
    patch_hash,
    save_committed_patch,
)

PatchNotAppliedAction = Literal["register", "discard", "cancel"]


@dataclass(frozen=True)
class ContentSaveCommand:
    """一次正文保存请求的领域参数。

    `commit=False` 供 Agent 提案在同一事务内继续写提案状态；调用方提交后
    再调度结果中的后台任务。手动保存默认自行提交并调度。
    """

    node_id: str
    data: dict[str, Any]
    ledger_patch: LedgerPatch | None = None
    provided_patch_hash: str | None = None
    ledger_sync_mode: Literal["gate", "background"] = "background"
    idempotency_key: str | None = None
    allow_empty: bool | None = None
    patch_not_applied_action: PatchNotAppliedAction | None = None
    base_content_hash: str | None = None
    commit: bool = True


@dataclass
class ContentSaveResult:
    node: Node
    job: LedgerSyncJob | None
    duplicate: bool = False
    background_pending: bool = False


def _project_or_404(session: Session, project_id: str) -> Project:
    project = session.get(Project, project_id)
    if project is None:
        raise AppError(404, "PROJECT_NOT_FOUND", "项目不存在")
    return project


def _node_or_404(session: Session, node_id: str) -> Node:
    node = session.get(Node, node_id)
    if node is None:
        raise AppError(404, "NODE_NOT_FOUND", "节点不存在")
    return node


def _schedule_summary_refresh(session: Session, node: Node) -> None:
    """正文保存后刷新该章已有的摘要（方案 C2 的后台部分）。

    只刷新、不首建：没有摘要说明作者还没点过，后台不该替他花钱。
    """
    settings = get_settings()
    if not settings.summary_refresh_enabled:
        return
    if not (node.content or "").strip():
        return
    if summaries.latest_summary(session, node.id) is None:
        return
    summaries.schedule_refresh(node.id, session_factory_for(session))


def _schedule_background(
    session: Session, result: ContentSaveResult
) -> ContentSaveResult:
    if result.background_pending and result.job is not None:
        ledger_sync.submit_job(result.job.id, session_factory_for(session))
        result.background_pending = False
    return result


def _duplicate_save(
    session: Session, node: Node, command: ContentSaveCommand
) -> ContentSaveResult | None:
    if not command.idempotency_key:
        return None
    patch = command.ledger_patch
    if command.patch_not_applied_action == "discard" and patch is not None:
        if find_unapplied_patch_events(command.data.get("content", node.content) or "", patch):
            patch = None
    existing_job = ledger_sync.find_job_by_idempotency(
        session, node.id, command.idempotency_key
    )
    if existing_job is not None:
        expected_content_hash = ledger_sync.content_hash(
            command.data.get("content", node.content)
        )
        expected_patch_hash = patch_hash(patch) if patch is not None else None
        if (
            existing_job.mode != command.ledger_sync_mode
            or existing_job.content_hash != expected_content_hash
            or (existing_job.patch_hash or None) != expected_patch_hash
        ):
            raise AppError(
                409,
                "IDEMPOTENCY_KEY_REUSED",
                "该幂等键已用于不同正文、补丁或同步模式，请更换 idempotency_key",
                False,
            )
        if existing_job.content_hash != ledger_sync.content_hash(node.content):
            # 保存成功之后又有更新，不能把别人的新稿误报为本次保存结果。
            raise _stale()
        return ContentSaveResult(
            node=node,
            job=existing_job,
            duplicate=True,
        )
    return None


def _stale() -> AppError:
    return AppError(
        409, "NODE_CONTENT_STALE", "正文已被其他操作修改，请核对最新版本后再保存", False
    )


def _guard_write(
    session: Session, command: ContentSaveCommand, expected: str | None
) -> ContentSaveResult | None:
    """用条件更新获取写锁，直至正文、版本、台账一起提交。等待模型时不能持锁。"""
    matched = session.execute(
        update(Node)
        .where(Node.id == command.node_id, Node.content == expected)
        .values(updated_at=Node.updated_at)
        .execution_options(synchronize_session=False)
    ).rowcount
    # 等待模型或写锁期间，同一个请求也可能已经成功。
    if not matched or command.idempotency_key:
        node = session.get(Node, command.node_id, populate_existing=True)
        if node is None:
            raise AppError(404, "NODE_NOT_FOUND", "节点不存在")
        duplicate = _duplicate_save(session, node, command)
        if duplicate:
            return duplicate
    if not matched:
        raise _stale()
    return None


def save_content(session: Session, command: ContentSaveCommand) -> ContentSaveResult:
    """保存节点字段与正文，并按既有语义同步台账。

    - `background`：正文、版本和任务同一事务，提交后调度后台提取；
    - `gate`：提取成功后才在同一事务写正文、版本、台账和补丁。
    """
    node = _node_or_404(session, command.node_id)
    data = dict(command.data)
    patch = command.ledger_patch
    provided_hash = command.provided_patch_hash
    sync_mode = command.ledger_sync_mode
    idempotency_key = command.idempotency_key
    patch_action = command.patch_not_applied_action
    for field in (
        "ledger_patch",
        "patch_hash",
        "ledger_sync",
        "idempotency_key",
        "allow_empty",
        "patch_not_applied_action",
        "base_content_hash",
    ):
        data.pop(field, None)

    if data.get("outline_item_id") is not None:
        outline.validate_item(session, node.project_id, data["outline_item_id"])

    # 响应丢失后原样重发，基线已是旧版，先核对幂等键。
    duplicate = _duplicate_save(session, node, command)
    if duplicate:
        return duplicate
    expected = node.content
    if "content" in data and command.base_content_hash:
        if ledger_sync.content_hash(expected) != command.base_content_hash:
            raise _stale()

    for field in ("title", "summary", "writing_mode", "order_index"):
        if field in data and data[field] is None:
            raise AppError(422, "VALIDATION_ERROR", "该字段不能为空")
        if field in {"title", "summary"} and field in data and not str(
            data[field]
        ).strip():
            raise AppError(422, "VALIDATION_ERROR", "该字段不能为空")

    overlay: LedgerOverlay | None = None
    if patch is not None:
        expected_hash = patch_hash(patch)
        if provided_hash and provided_hash != expected_hash:
            raise AppError(
                422,
                "LEDGER_PATCH_HASH_MISMATCH",
                "补丁指纹不一致，请重新生成补丁后再保存",
            )
        final_content = data.get("content", node.content)
        if not (final_content or "").strip():
            raise AppError(
                422,
                "LEDGER_PATCH_CONTENT_REQUIRED",
                "带补丁保存时需要正文；请先写入正文再保存",
            )
        unapplied_events = find_unapplied_patch_events(final_content, patch)
        if unapplied_events and patch_action is None:
            raise AppError(
                409,
                "LEDGER_PATCH_NOT_APPLIED",
                "补丁中的伏笔没有落到正文里，请选择是否仍然登记。",
                False,
                details={"events": unapplied_events, "can_review": True},
            )
        if unapplied_events and patch_action == "cancel":
            raise AppError(
                409,
                "LEDGER_PATCH_CANCELLED",
                "已取消保存，正文与补丁均未写入。",
                False,
                details={"events": unapplied_events},
            )
        if unapplied_events and patch_action == "discard":
            patch = None
            provided_hash = None
        if patch is not None:
            project = _project_or_404(session, node.project_id)
            active_path = compute_active_path(session, node.project_id)
            overlay = build_overlay(session, project, patch, node_id=node.id)
            conflicts = audit_draft(
                session,
                project,
                node,
                final_content,
                active_path,
                overlay=overlay,
            )
            if conflicts:
                raise AppError(
                    409,
                    "CONTENT_CONFLICTS_UNRESOLVED",
                    "最终正文仍有未放行的台账冲突，未保存；请修改正文后重试。",
                )

    content_changed = "content" in data and data["content"] != node.content

    if sync_mode == "gate":
        project = _project_or_404(session, node.project_id)
        final_content = data.get("content", node.content)
        if not (final_content or "").strip():
            raise AppError(
                422,
                "LEDGER_TEXT_REQUIRED",
                "AI 稿为空，无法同步台账；请先写入正文再保存",
                False,
            )
        context = ledger_sync.build_extraction_context(
            session,
            project,
            node,
            patch=patch,
            use_committed_marker=False,
        )
        prompt_project_id = project.id
        prompt_project_title = project.title
        prompt_node_title = node.title
        prompt_node_summary = node.summary
        prompt_text = (final_content or "").strip()
        factory = session_factory_for(session)
        session.rollback()
        try:
            outcome = run_ledger_extraction(
                project_id=prompt_project_id,
                project_title=prompt_project_title,
                node_title=prompt_node_title,
                node_summary=prompt_node_summary,
                text=prompt_text,
                existing_summary=context.existing_summary,
                strict=True,
                allow_empty=True,
                session_factory=factory,
            )
        except AppError as exc:
            session.rollback()
            if exc.code == "AI_DAILY_LIMIT":
                raise
            attempts = int(exc.details.get("attempts") or 0)
            last_code = str(exc.details.get("last_error_code") or exc.code)
            last_message = str(
                exc.details.get("last_error_message") or exc.message
            )
            raise AppError(
                502,
                "LEDGER_SYNC_FAILED",
                "台账同步失败，正文未保存；可重试同步或复制正文",
                bool(exc.details.get("retryable", exc.retryable)),
                details={
                    "mode": "gate",
                    "attempts": attempts,
                    "last_error_code": last_code,
                    "last_error_message": last_message,
                },
            ) from exc

        duplicate = _guard_write(session, command, expected)
        if duplicate:
            return duplicate
        node = _node_or_404(session, command.node_id)
        project = _project_or_404(session, node.project_id)
        revision = record_revision(session, node) if content_changed else None
        if content_changed:
            # C2：正文变了，旧摘要立刻过期。同一事务，避免出现「正文已更新、
            # 摘要还标着 active」的窗口。
            summaries.mark_stale(session, node.id)
        parsed = outcome.parsed
        dropped = 0
        if patch is not None:
            parsed, dropped = filter_extraction_for_patch(parsed, patch)
        counts = ledger.apply_extraction(
            session, project, node, parsed, source="confirmed_text"
        )
        skipped = sum(
            int(part.get("skipped", 0)) for part in counts.values()
        )
        if dropped:
            counts["facts"]["skipped"] += dropped
        deferred = ledger.mark_due_events_deferred(session, project.id, node.id)
        for field, value in data.items():
            setattr(node, field, value)
        if patch is not None:
            gate_overlay = build_overlay(
                session, project, patch, node_id=node.id
            )
            commit_overlay(session, project, node, gate_overlay)
        clear_committed_patch(session, node.id)
        ledger_sync.cancel_open_jobs(session, node.id)
        job = ledger_sync.create_job(
            session,
            project_id=node.project_id,
            node_id=node.id,
            content_hash_value=ledger_sync.content_hash(node.content),
            mode="gate",
            revision_id=revision.id if revision is not None else None,
            idempotency_key=idempotency_key,
            patch_hash_value=patch_hash(patch) if patch is not None else None,
        )
        job.status = "succeeded"
        job.attempts = outcome.attempts
        job.skipped = skipped
        job.result_json = json.dumps(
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
        job.finished_at = utc_now_iso()
        if command.commit:
            try:
                session.commit()
            except Exception:
                session.rollback()
                raise
            _schedule_summary_refresh(session, node)
        return ContentSaveResult(node=node, job=job)

    if "content" in data or patch is not None:
        duplicate = _guard_write(session, command, expected)
        if duplicate:
            return duplicate
    project = _project_or_404(session, node.project_id)
    revision = None
    if content_changed:
        ledger_sync.cancel_open_jobs(session, node.id)
        revision = record_revision(session, node)
        # C2：同上——正文变化即让旧摘要过期。
        summaries.mark_stale(session, node.id)
    for field, value in data.items():
        setattr(node, field, value)
    if patch is not None:
        if overlay is None:
            overlay = build_overlay(session, project, patch, node_id=node.id)
        commit_overlay(session, project, node, overlay)
        save_committed_patch(session, node.id, patch, patch_hash(patch))
    elif content_changed:
        clear_committed_patch(session, node.id)

    job = None
    has_text = bool((node.content or "").strip())
    if content_changed and (has_text or idempotency_key):
        job = ledger_sync.create_job(
            session,
            project_id=node.project_id,
            node_id=node.id,
            content_hash_value=ledger_sync.content_hash(node.content),
            mode="background",
            revision_id=revision.id if revision is not None else None,
            idempotency_key=idempotency_key,
            patch_hash_value=patch_hash(patch) if patch is not None else None,
        )
        if not has_text:
            # 清空章节也要保留幂等收据，但不能把空稿送给模型。
            job.status = "succeeded"
            job.finished_at = utc_now_iso()
            job.result_json = json.dumps({"no_changes": True, "reason": "empty_content"})
    if command.commit:
        try:
            session.commit()
        except Exception:
            session.rollback()
            raise
    result = ContentSaveResult(
        node=node,
        job=job,
        background_pending=bool(command.commit and job is not None and has_text),
    )
    if command.commit:
        _schedule_summary_refresh(session, node)
    return _schedule_background(session, result)


def schedule_background(session: Session, result: ContentSaveResult) -> None:
    """在调用方提交事务后调度 background 任务。"""
    _schedule_background(session, result)
