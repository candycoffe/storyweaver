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
from app.path_service import compute_active_path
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
from app.services import ledger, ledger_sync
from app.services.consistency_audit import Conflict, audit_ledger_update
from app.services.ledger_patch import (
    build_overlay,
    clear_committed_patch,
    extraction_note_for_patch,
    filter_extraction_for_patch,
    load_committed_patch,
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
    path = compute_active_path(session, project.id)
    current_id = node_id or project.active_node_id
    if current_id:
        node = _get_node_or_404(session, project.id, current_id)
        current_id = node.id
    indexes = ledger.path_index(path)
    current_index = (
        indexes[current_id]
        if current_id and current_id in indexes
        else (len(path) - 1 if path else -1)
    )

    facts: list[LedgerFactRead] = [
        fact_to_read(
            fact,
            ledger.valid_at_node(fact, indexes, current_index),
        )
        for fact in ledger.list_facts(
            session, project.id, include_superseded=include_superseded
        )
    ]
    relations: list[LedgerRelationRead] = [
        relation_to_read(
            relation,
            ledger.valid_at_node(relation, indexes, current_index),
        )
        for relation in ledger.list_relations(
            session, project.id, include_superseded=include_superseded
        )
    ]
    events = [
        event_to_read(event)
        for event in ledger.list_events(session, project.id)
    ]
    return LedgerRead(
        node_id=current_id,
        facts=facts,
        relations=relations,
        events=events,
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
    text = (payload.text if payload.text is not None else node.content or "").strip()
    if not text:
        raise AppError(
            422, "LEDGER_TEXT_REQUIRED", "节点正文为空，无法提取台账", False
        )

    committed_patch = payload.ledger_patch or load_committed_patch(session, node.id)
    context = ledger_sync.build_extraction_context(
        session,
        project,
        node,
        patch=committed_patch,
        use_committed_marker=False,
    )
    # 与后台同步共用同一套编排：严格 schema、修复 prompt、空提取判定。
    project_id = project.id
    project_title = project.title
    node_title = node.title
    node_summary = node.summary
    session.rollback()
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
    parsed = outcome.parsed

    dropped = 0
    if committed_patch is not None:
        # 12.11：补丁解释过的伏笔性出场不能提取成「存活/复活」事实。
        parsed, dropped = filter_extraction_for_patch(parsed, committed_patch)

    conflicts = audit_ledger_update(session, project, parsed)
    counts = ledger.apply_extraction(
        session, project, node, parsed, source=payload.source
    )
    if dropped:
        counts["facts"]["skipped"] += dropped
    deferred = ledger.mark_due_events_deferred(
        session, project.id, node.id
    )
    if committed_patch is not None and payload.ledger_patch is None:
        # 标记只服务紧挨着保存的那次提取；避免后续手改被旧补丁长期豁免。
        clear_committed_patch(session, node.id)
    session.commit()

    result = _read_ledger(session, project, node_id=node.id)
    return LedgerExtractRead(
        counts=counts,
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
            session, project.id, payload.kind, payload.id, payload.data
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