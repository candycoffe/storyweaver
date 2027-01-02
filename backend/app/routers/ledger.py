"""叙事台账 API（设计说明 2.2.2 / 12.3 / 12.9）。

- 列表：三类台账 + 当前节点有效性标记；
- 提取：确认正文后自动写入，无待确认/待裁决队列；
- 手动新增/编辑/作废/恢复/回收。
"""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_db, session_factory_for
from app.errors import AppError
from app.llm import LLMService, build_provider
from app.llm.context import build_ledger_extraction_prompt
from app.llm.context_pack import (
    render_event_block,
    render_fact_block,
    render_relation_block,
)
from app.models import LedgerSyncJob, Node, Project
from app.path_service import (
    compute_active_path_refs,
    compute_path_refs_to_node,
    compute_path_to_node,
)
from app.schemas import (
    ConflictRead,
    LedgerExtractRead,
    LedgerExtractRequest,
    LedgerFactRead,
    LedgerRead,
    LedgerRelationRead,
    LedgerResolveRequest,
    LedgerSyncJobList,
    LedgerSyncJobRead,
    LedgerUpdateRequest,
    event_to_read,
    fact_to_read,
    ledger_sync_job_to_read,
    relation_to_read,
)
from app.services import ledger, ledger_sync, exact_review_cache as cache
from app.llm.ledger_extraction import extraction_is_empty, validate_confirmed_extraction
from app.services.consistency_audit import Conflict, audit_ledger_update
from app.services.ledger_patch import (
    build_overlay,
    clear_committed_patch,
    extraction_note_for_patch,
    patch_hash,
)

router = APIRouter(tags=["ledger"])


def _get_project_or_404(session: Session, project_id: str) -> Project:
    project = session.get(Project, project_id)
    if project is None:
        raise AppError(404, "PROJECT_NOT_FOUND", "项目不存在")
    return project


def _get_node_or_404(session: Session, project_id: str, node_id: str) -> Node:
    node = session.get(Node, node_id)
    if node is None or node.project_id != project_id:
        raise AppError(404, "NODE_NOT_FOUND", "节点不存在")
    return node


def _conflict_reads(conflicts: list[Conflict]) -> list[ConflictRead]:
    return [
        ConflictRead(
            rule_id=item.rule_id,
            label=item.label,
            severity=item.severity,
            start=item.start,
            end=item.end,
            excerpt=item.excerpt,
            ledger_entry=item.ledger_entry,
            suggestion=item.suggestion,
        )
        for item in conflicts
    ]


def _read_ledger(
    session: Session,
    project: Project,
    *,
    node_id: str | None = None,
    include_superseded: bool = False,
) -> LedgerRead:
    """读取三类台账；`valid_at_node` 按当前路径计算。"""
    current_id = node_id or project.active_node_id
    if current_id:
        node = _get_node_or_404(session, project.id, current_id)
        current_id = node.id
        # 台账只消费路径节点 id；用轻量引用避免加载千章节点实体与正文。
        path = compute_path_refs_to_node(session, project, node)
    else:
        path = compute_active_path_refs(session, project.id)
    ledger_inputs = ledger.ledger_inputs(session, project.id)
    valid_facts, valid_relations, visible_events = ledger.collect_valid(
        session,project.id,path,current_id,include_recovered=True,
        inputs=ledger_inputs,scope_resolved=True)
    valid_fact_ids={row.id for row in valid_facts}
    valid_relation_ids={row.id for row in valid_relations}
    facts,relations=valid_facts,valid_relations
    if include_superseded:
        facts,relations,_=ledger.collect_valid(
            session,project.id,path,current_id,include_recovered=True,include_inactive=True,
            inputs=ledger_inputs,scope_resolved=True)
    facts=[fact_to_read(row,row.id in valid_fact_ids) for row in facts]
    relations=[relation_to_read(row,row.id in valid_relation_ids) for row in relations]
    events=[event_to_read(event) for event in visible_events]
    return LedgerRead(
        node_id=current_id,
        facts=facts,
        relations=relations,
        events=events,
        pending_review=ledger.list_pending_scope_reviews(session,project.id),
    )


@router.get("/projects/{project_id}/ledger", response_model=LedgerRead)
def get_ledger(
    project_id: str,
    node_id: str | None = None,
    include_superseded: bool = False,
    session: Session = Depends(get_db),
) -> LedgerRead:
    """台账列表；默认只返回 active，可带 node_id 标记当前有效性。"""
    project = _get_project_or_404(session, project_id)
    return _read_ledger(
        session,
        project,
        node_id=node_id,
        include_superseded=include_superseded,
    )


@router.post(
    "/projects/{project_id}/ledger:extract",
    response_model=LedgerExtractRead,
)
def extract_ledger(
    project_id: str,
    payload: LedgerExtractRequest,
    session: Session = Depends(get_db),
) -> LedgerExtractRead:
    """确认正文后自动提取并写入台账（无二次确认）。"""
    project = _get_project_or_404(session, project_id)
    node = _get_node_or_404(session, project.id, payload.node_id)
    raw = node.content
    generation = node.content_generation
    if payload.text is not None and payload.text != (raw or ""):
        raise AppError(409, "LEDGER_UNSAVED_TEXT", "只能正式抽取已确认正文", False)
    text = raw or ""
    if payload.source != "confirmed_text":
        raise AppError(422, "LEDGER_SOURCE_INVALID", "正式抽取的来源须为确认正文", False)
    if not text.strip():
        raise AppError(
            422, "LEDGER_TEXT_REQUIRED", "节点正文为空，无法提取台账", False
        )

    replay_patch_hash = patch_hash(payload.ledger_patch) if payload.ledger_patch is not None else None
    context = ledger_sync.build_extraction_context(
        session,
        project,
        node,
        replay_patch_hash=replay_patch_hash,
    )
    committed_patch = context.patch
    # 与后台同步共用同一套编排：严格 schema、修复 prompt、空提取判定。
    project_id = project.id
    project_title = project.title
    node_title = node.title
    node_summary = node.summary
    # Explicit extraction only: key includes exact input, target, active and
    # target lineage, full valid ledger state and patch, routing configuration.
    # Background/gate saves intentionally stay on their own transaction path.
    lineage = compute_path_to_node(session, project, node)
    facts, relations, events = ledger.collect_valid(session, project.id, lineage, node.id, phase="before")
    key = cache.fingerprint("ledger:explicit:v1", project.id, project.user_id, node.id,
                            payload.text if payload.text is not None else node.content,
                            project_title,node_title,node_summary,text,
                            generation, context.fingerprint,cache.node_scope(lineage),
                            cache.row_scope(facts),cache.row_scope(relations),cache.row_scope(events),
                            context.existing_summary, payload.source,
                            committed_patch.model_dump() if committed_patch is not None else None,
                            cache.config_identity(get_settings(),"ledger:extract"), payload.ledger_candidate_policy or "strict")
    session.rollback()
    outcome = cache.get(key)
    reused = outcome is not None
    if outcome is None:
        outcome = ledger_sync.run_ledger_extraction(
            project_id=project_id,
            project_title=project_title,
            node_title=node_title,
            node_summary=node_summary,
            text=text,
            existing_summary=context.existing_summary,
            strict=True,
            allow_empty=True,
            session_factory=session_factory_for(session),
        )
    session.rollback()
    node = ledger_sync.lock_manuscript(session, payload.node_id, project_id, generation, raw)
    project = session.get(Project, project_id, populate_existing=True)
    current_context = ledger_sync.require_context(session, project, node, context, replay_patch_hash=replay_patch_hash)
    ledger.validate_extraction_scope(session, project, node, outcome.parsed)
    uncertain_rejections: dict[str, int] = {}
    invalid_rejections: dict[str, int] = {}
    invalid_reasons: dict[str, int] = {}
    parsed = validate_confirmed_extraction(
        outcome.parsed, raw or "", strict=True,
        uncertain_rejections=uncertain_rejections,
        invalid_rejections=(invalid_rejections if payload.ledger_candidate_policy == "safe_partial" else None),
        invalid_reasons=invalid_reasons,
    )

    parsed, dropped = ledger_sync.filter_extraction_with_context(
        session, project, node, parsed, current_context)

    conflicts = audit_ledger_update(session, project, parsed, node=node)
    counts = ledger.apply_extraction(
        session, project, node, parsed, source=payload.source
    )
    # Expected patch suppression is not invalid/partial extraction; preserve
    # its user-visible skipped count without mistaking success for a failure.
    actual_skipped = sum(int(part.get("skipped", 0)) for part in counts.values())
    if dropped:
        counts["facts"]["skipped"] += dropped
    deferred = ledger.mark_due_events_deferred(
        session, project.id, node.id
    )
    if committed_patch is not None and payload.ledger_patch is None:
        # A matching unsynced background job still needs this immutable marker.
        latest_job=ledger_sync.latest_job_for_node(session,node.id)
        marker_still_required=(latest_job is not None
            and latest_job.status in ledger_sync.UNSYNCED_STATUSES
            and latest_job.content_generation==node.content_generation
            and latest_job.content_hash==ledger_sync.content_hash(node.content)
            and latest_job.patch_hash==patch_hash(committed_patch))
        if not marker_still_required and not actual_skipped and not outcome.accepted_empty:
            ledger_sync.save_confirmed_patch_snapshot(session, node.id, committed_patch, patch_hash(committed_patch))
            clear_committed_patch(session, node.id)
    session.commit()
    # Cache only a clearly declared no-change extraction with no ledger changes,
    # no retry/error/ambiguous empty/patch. Actual apply and audit always run.
    if (not reused and committed_patch is None and outcome.attempts == 1
            and outcome.no_changes and not outcome.accepted_empty
            and isinstance(outcome.reason, str) and outcome.reason
            and extraction_is_empty(outcome.parsed) and not conflicts and not deferred
            and all(not any(part.values()) for part in counts.values())):
        cache.put(key, outcome)

    result = _read_ledger(session, project, node_id=node.id)
    return LedgerExtractRead(
        counts=counts,
        status="partial" if actual_skipped or uncertain_rejections or invalid_rejections or outcome.accepted_empty else "succeeded",
        uncertain_skipped=uncertain_rejections,
        invalid_evidence_skipped=invalid_rejections,
        invalid_evidence_reasons=invalid_reasons,
        deferred_count=deferred,
        conflicts=_conflict_reads(conflicts),
        facts=result.facts,
        relations=result.relations,
        events=result.events,
    )


@router.post("/projects/{project_id}/ledger:update", response_model=LedgerRead)
def update_ledger(
    project_id: str,
    payload: LedgerUpdateRequest,
    session: Session = Depends(get_db),
) -> LedgerRead:
    """手动新增/编辑台账条目；写来源记为 author。"""
    project = _get_project_or_404(session, project_id)
    node_id = payload.node_id or payload.data.get("valid_from_node")
    node = (
        _get_node_or_404(session, project.id, str(node_id))
        if node_id
        else None
    )

    if payload.id:
        ledger.update_entry(
            session, project.id, payload.kind, payload.id, payload.data, node_id=payload.node_id
        )
    else:
        ledger.create_entry(
            session, project, payload.kind, payload.data, node=node
        )
    session.commit()
    return _read_ledger(
        session,
        project,
        node_id=str(node_id) if node_id else project.active_node_id,
    )


@router.post("/projects/{project_id}/ledger:resolve", response_model=LedgerRead)
def resolve_ledger(
    project_id: str,
    payload: LedgerResolveRequest,
    session: Session = Depends(get_db),
) -> LedgerRead:
    """作废/恢复事实或关系；埋设/回收/评估未回收伏笔。"""
    project = _get_project_or_404(session, project_id)
    if payload.node_id:
        _get_node_or_404(session, project.id, payload.node_id)
    ledger.resolve_entry(
        session,
        project.id,
        payload.kind,
        payload.id,
        payload.action,
        node_id=payload.node_id,
        reason=payload.reason,
    )
    session.commit()
    return _read_ledger(
        session,
        project,
        node_id=payload.node_id or project.active_node_id,
    )


@router.get(
    "/projects/{project_id}/ledger:sync-jobs",
    response_model=LedgerSyncJobList,
)
def list_ledger_sync_jobs(
    project_id: str,
    include_finished: bool = False,
    session: Session = Depends(get_db),
) -> LedgerSyncJobList:
    """每个章节最新一条同步任务；默认只列未同步完成的状态。"""
    project = _get_project_or_404(session, project_id)
    jobs = ledger_sync.latest_jobs_by_node(
        session,
        project.id,
        statuses=None if include_finished else ledger_sync.UNSYNCED_STATUSES,
    )
    node_ids = {job.node_id for job in jobs}
    nodes: dict[str, Node] = {}
    if node_ids:
        nodes = {
            node.id: node
            for node in session.scalars(
                select(Node).where(Node.id.in_(node_ids))
            ).all()
        }
    return LedgerSyncJobList(
        jobs=[
            ledger_sync_job_to_read(
                job,
                node_title=nodes[job.node_id].title
                if job.node_id in nodes
                else None,
            )
            for job in jobs
        ]
    )


@router.post(
    "/projects/{project_id}/ledger:sync-jobs/{job_id}:retry",
    response_model=LedgerSyncJobRead,
)
def retry_ledger_sync_job(
    project_id: str,
    job_id: str,
    session: Session = Depends(get_db),
) -> LedgerSyncJobRead:
    """手动重试失败/部分成功的后台任务；失败等用户动作，不自动重试。"""
    project = _get_project_or_404(session, project_id)
    job = session.get(LedgerSyncJob, job_id)
    if job is None or job.project_id != project.id:
        raise AppError(404, "LEDGER_SYNC_JOB_NOT_FOUND", "同步任务不存在")
    ledger_sync.retry_job(session, job)
    node = session.get(Node, job.node_id)
    factory = session_factory_for(session)
    ledger_sync.submit_job(job.id, factory)
    return ledger_sync_job_to_read(
        job, node_title=node.title if node is not None else None
    )