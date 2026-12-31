"""项目级 Agent API：对话、Run、取消、恢复与提案确认。"""

from __future__ import annotations

import json
import threading

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.agent.runtime import (
    ALLOWED_TOOL_NAMES,
    load_prompt,
    recover_interrupted_runs,
    run_agent,
    stop_for_transcript_limit,
)
from app.agent.context import context_fingerprint
from app.agent.transcript import (
    append_message,
    transcript_at_limit,
    transcript_usage,
)
from app.agent.schemas import (
    ContextSnapshotList,
    ContextSnapshotRead,
    SnapshotDiffRead,
    ContinueRun,
    ConversationCreate,
    ConversationDetailRead,
    ConversationListRead,
    ConversationRead,
    MessageRead,
    HandoffListRead,
    HandoffSummaryRead,
    ProposalAction,
    ProposalApplyRead,
    ProposalListRead,
    ProposalRead,
    RunRead,
    TurnCreate,
    TurnRead,
    conversation_to_read,
    proposal_to_read,
    run_to_read,
    snapshot_to_read,
)
from app.db import SessionLocal, get_db, session_factory_for
from app.errors import AppError
from app.models import (
    AgentContextSnapshot,
    AgentConversation,
    AgentDraft,
    AgentMessage,
    AgentProposal,
    AgentRun,
    AgentRunStep,
    Node,
    Project,
    utc_now_iso,
)
from app.revisions import unpin_revision
from app.llm.context_manifest import ALL_SOURCES, SCOPE_TARGET_PATH, ContextPolicy
from app.path_service import compute_path_to_node
from app.services.agent_save import ProposalApplication, apply_content_proposal
from app.services import agent_handoff, ledger_sync, snapshot_diff

router = APIRouter(tags=["agent"])

# 交接进 prompt 的字数上限（方案 C3 的 2000 tokens 预留，按 1.5 token/字折算）。
HANDOFF_INJECT_MAX_CHARS = 1300


def _project(session: Session, project_id: str) -> Project:
    project = session.get(Project, project_id)
    if project is None:
        raise AppError(404, "PROJECT_NOT_FOUND", "项目不存在")
    return project


def _conversation(session: Session, project_id: str, conversation_id: str) -> AgentConversation:
    conversation = session.get(AgentConversation, conversation_id)
    if conversation is None or conversation.project_id != project_id:
        raise AppError(404, "AGENT_CONVERSATION_NOT_FOUND", "对话不存在")
    return conversation


def _run(session: Session, project_id: str, run_id: str) -> AgentRun:
    run = session.get(AgentRun, run_id)
    if run is None or run.project_id != project_id:
        raise AppError(404, "AGENT_RUN_NOT_FOUND", "Agent 运行不存在")
    return run


def _proposal(session: Session, project_id: str, proposal_id: str) -> AgentProposal:
    proposal = session.get(AgentProposal, proposal_id)
    if proposal is None or proposal.project_id != project_id:
        raise AppError(404, "AGENT_PROPOSAL_NOT_FOUND", "提案不存在")
    return proposal


def _run_read(session: Session, run: AgentRun) -> RunRead:
    steps = list(
        session.scalars(
            select(AgentRunStep)
            .where(AgentRunStep.run_id == run.id)
            .order_by(AgentRunStep.sequence, AgentRunStep.id)
        )
    )
    proposals = list(
        session.scalars(
            select(AgentProposal)
            .where(AgentProposal.run_id == run.id)
            .order_by(AgentProposal.created_at, AgentProposal.id)
        )
    )
    return run_to_read(run, steps, proposals)


def _start(run_id: str, session: Session) -> None:
    """单 worker 后台执行；HTTP 创建请求只负责排队和返回 run_id。"""
    factory = session_factory_for(session)

    def worker() -> None:
        with factory() as worker_session:
            run_agent(worker_session, run_id)

    threading.Thread(
        target=worker,
        daemon=True,
        name=f"agent-run-{run_id[:8]}",
    ).start()


def recover_runs_on_startup() -> None:
    """启动时保留未完成状态，并重新排队尚未开始的 run。"""
    with SessionLocal() as session:
        queued_ids = recover_interrupted_runs(session)
    for run_id in queued_ids:
        start_with_session_factory(run_id)


def start_with_session_factory(run_id: str) -> None:
    def worker() -> None:
        with SessionLocal() as session:
            run_agent(session, run_id)

    threading.Thread(
        target=worker,
        daemon=True,
        name=f"agent-run-{run_id[:8]}",
    ).start()


@router.post(
    "/projects/{project_id}/agent/conversations",
    response_model=ConversationRead,
    status_code=status.HTTP_201_CREATED,
)
def create_conversation(
    project_id: str,
    payload: ConversationCreate,
    session: Session = Depends(get_db),
) -> ConversationRead:
    _project(session, project_id)
    conversation = AgentConversation(
        project_id=project_id,
        title=payload.title or "新的创作任务",
    )
    session.add(conversation)
    session.commit()
    return conversation_to_read(conversation)


@router.get(
    "/projects/{project_id}/agent/conversations",
    response_model=ConversationListRead,
)
def list_conversations(
    project_id: str,
    session: Session = Depends(get_db),
) -> ConversationListRead:
    _project(session, project_id)
    rows = session.scalars(
        select(AgentConversation)
        .where(AgentConversation.project_id == project_id)
        .order_by(AgentConversation.updated_at.desc())
        .limit(20)
    ).all()
    return ConversationListRead(items=[conversation_to_read(row) for row in rows])


@router.get(
    "/projects/{project_id}/agent/conversations/{conversation_id}",
    response_model=ConversationDetailRead,
)
def get_conversation(
    project_id: str,
    conversation_id: str,
    session: Session = Depends(get_db),
) -> ConversationDetailRead:
    conversation = _conversation(session, project_id, conversation_id)
    messages = session.scalars(
        select(AgentMessage)
        .where(AgentMessage.conversation_id == conversation.id)
        .order_by(AgentMessage.created_at, AgentMessage.sequence)
    ).all()
    runs = session.scalars(
        select(AgentRun)
        .where(AgentRun.conversation_id == conversation.id)
        .order_by(AgentRun.created_at)
    ).all()
    return ConversationDetailRead(
        conversation=conversation_to_read(conversation),
        messages=[
            MessageRead(
                role=message.role,
                run_id=message.run_id,
                created_at=message.created_at,
                payload=json.loads(message.provider_message_json),
            )
            for message in messages
        ],
        runs=[_run_read(session, run) for run in runs],
    )


@router.post(
    "/projects/{project_id}/agent/conversations/{conversation_id}/turns",
    response_model=TurnRead,
    status_code=status.HTTP_202_ACCEPTED,
)
def create_turn(
    project_id: str,
    conversation_id: str,
    payload: TurnCreate,
    session: Session = Depends(get_db),
) -> TurnRead:
    project = _project(session, project_id)
    _conversation(session, project_id, conversation_id)
    goal = payload.goal.strip()
    target_node_id = payload.node_id
    if target_node_id:
        node = session.get(Node, target_node_id)
        if node is None or node.project_id != project_id:
            raise AppError(422, "NODE_NOT_FOUND", "目标节点不属于当前项目")
    if payload.idempotency_key:
        candidates = session.scalars(
            select(AgentRun)
            .where(AgentRun.conversation_id == conversation_id)
            .order_by(AgentRun.created_at.desc())
        ).all()
        for existing in candidates:
            try:
                scope = json.loads(existing.write_scope_json or "{}")
            except ValueError:
                scope = {}
            if scope.get("idempotency_key") == payload.idempotency_key:
                if (
                    existing.user_goal != goal
                    or existing.target_node_id != target_node_id
                ):
                    raise AppError(
                        409,
                        "IDEMPOTENCY_KEY_REUSED",
                        "该幂等键已用于不同目标或章节，请更换 idempotency_key",
                        False,
                    )
                return TurnRead(run_id=existing.id, status=existing.status)

    prompt, prompt_hash = load_prompt()
    # 方案 §4.3 / §9.2：策略在 Run 启动时固定，之后不再变；pin/exclude 只对
    # 本次 Run 生效，不隐式延续。跨分支范围必须显式授权才允许。
    target_path: list[Node] = []
    if target_node_id:
        node = session.get(Node, target_node_id)
        if node is not None:
            target_path = compute_path_to_node(session, project, node)
    policy = ContextPolicy(
        project_id=project_id,
        target_node_id=target_node_id,
        path_ids=[item.id for item in target_path],
        scope=payload.scope,
        # 不传 = 不限制（ALL_SOURCES）；传了就是硬过滤，装配与检索都会遵守。
        included_sources=list(payload.included_sources) or list(ALL_SOURCES),
        excluded_sources=list(payload.excluded_sources),
        author_pins=list(payload.author_pins),
        author_excludes=list(payload.author_excludes),
        scope_authorized_by=(
            "author" if payload.scope != SCOPE_TARGET_PATH else None
        ),
    )
    try:
        policy.validate()
    except ValueError as exc:
        raise AppError(422, "AGENT_POLICY_INVALID", str(exc)) from exc

    # C3：本轮引用的上一轮交接。它在启动时固定进 write_scope，
    # 之后别人改了交接单也不影响这一轮（保证可重放、可审计）。
    handoff_payload: dict[str, object] | None = None
    if payload.handoff_run_id:
        source_run = session.get(AgentRun, payload.handoff_run_id)
        if source_run is None or source_run.project_id != project_id:
            raise AppError(
                404, "AGENT_HANDOFF_NOT_FOUND", "用于交接的上一轮不存在"
            )
        stored = agent_handoff.decode(source_run)
        if stored is None:
            raise AppError(
                422, "AGENT_HANDOFF_EMPTY", "这一轮还没有保存过交接单"
            )
        stale, _report = agent_handoff.stale_report(session, stored)
        text = agent_handoff.to_markdown(stored, project_title=project.title)
        if stale is True:
            text = (
                "（注意：这份交接引用的正文已经改过，下面的结论可能对不上"
                "现在的稿子；涉及具体事实时以正文与台账为准。）\n\n" + text
            )
        elif stale is None:
            text = "（注意：无法核对这份交接的来源是否仍然有效。）\n\n" + text
        handoff_payload = {
            "run_id": source_run.id,
            "stale": stale,
            "text": text[:HANDOFF_INJECT_MAX_CHARS],
        }

    run = AgentRun(
        conversation_id=conversation_id,
        project_id=project_id,
        user_goal=goal,
        target_node_id=target_node_id,
        status="queued",
        authorized_tools_json=json.dumps(list(ALLOWED_TOOL_NAMES)),
        write_scope_json=json.dumps(
            {
                "draft": True,
                "proposal": "node_content",
                "idempotency_key": payload.idempotency_key or "",
                # 策略随 Run 一起持久化；工具与恢复都读同一份。
                "context_policy": policy.as_dict(),
                # C3：本轮引用的交接（None 表示没引用）。
                "handoff": handoff_payload,
            },
            ensure_ascii=False,
        ),
        prompt_version="v2",
        prompt_hash=prompt_hash,
        model="configured",
        max_tool_calls=16,
        # 与 AgentRun 的默认值保持一致：14 轮 / 12 万 token 是真实纵切
        # 校准的结果（见 models.AgentRun 的注释）。这里必须显式写，
        # 因为创建 Run 时不会读模型列的 default。
        max_agent_decisions=14,
        max_provider_calls=20,
        max_tokens=120000,
    )
    conversation = _conversation(session, project_id, conversation_id)
    conversation.updated_at = utc_now_iso()
    session.add(run)
    session.commit()
    # 测试可直接注入 ScriptedAgentProvider；生产路径把 run 放后台线程。
    from app.config import get_settings
    if get_settings().agent_inline:
        run_agent(session, run.id)
        return TurnRead(run_id=run.id, status=run.status)
    _start(run.id, session)
    return TurnRead(run_id=run.id, status="queued")


@router.get(
    "/projects/{project_id}/agent/runs/{run_id}",
    response_model=RunRead,
)
def get_run(
    project_id: str,
    run_id: str,
    session: Session = Depends(get_db),
) -> RunRead:
    return _run_read(session, _run(session, project_id, run_id))


@router.post(
    "/projects/{project_id}/agent/runs/{run_id}:cancel",
    status_code=status.HTTP_204_NO_CONTENT,
)
def cancel_run(
    project_id: str,
    run_id: str,
    session: Session = Depends(get_db),
) -> Response:
    run = _run(session, project_id, run_id)
    run.cancel_requested = 1
    if run.status == "queued":
        run.status = "cancelled"
        run.finished_at = utc_now_iso()
    session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/projects/{project_id}/agent/runs/{run_id}:resume",
    response_model=RunRead,
    status_code=status.HTTP_202_ACCEPTED,
)
def resume_run(
    project_id: str,
    run_id: str,
    session: Session = Depends(get_db),
) -> RunRead:
    run = _run(session, project_id, run_id)
    if run.status not in {"partial", "failed", "waiting_for_user"}:
        raise AppError(409, "AGENT_NOT_RESUMABLE", "当前运行不能继续")
    if run.status == "waiting_for_user":
        last_user = session.scalar(
            select(AgentMessage)
            .where(AgentMessage.run_id == run.id, AgentMessage.role == "user")
            .order_by(AgentMessage.sequence.desc())
            .limit(1)
        )
        if last_user is None:
            raise AppError(409, "AGENT_NOT_RESUMABLE", "缺少可继续的目标")
    if transcript_at_limit(transcript_usage(session, run.id)):
        raise AppError(
            409,
            "AGENT_TRANSCRIPT_LIMIT",
            "当前运行的协议消息已达到上限，请开始新一轮对话",
        )
    if run.resume_count >= 3:
        raise AppError(409, "AGENT_RESUME_LIMIT", "该运行已达到恢复次数上限")
    run.resume_count += 1
    run.status = "queued"
    run.cancel_requested = 0
    session.commit()
    _start(run.id, session)
    return _run_read(session, run)


@router.post(
    "/projects/{project_id}/agent/runs/{run_id}:continue",
    response_model=RunRead,
    status_code=status.HTTP_202_ACCEPTED,
)
def continue_run(
    project_id: str,
    run_id: str,
    payload: ContinueRun,
    session: Session = Depends(get_db),
) -> RunRead:
    """用户澄清作为当前 Run 的新输入，不另起无关任务。"""
    run = _run(session, project_id, run_id)
    if run.status != "waiting_for_user":
        raise AppError(409, "AGENT_NOT_WAITING", "当前运行没有等待用户回答")
    if run.tool_calls >= run.max_tool_calls:
        raise AppError(409, "AGENT_TOOL_BUDGET", "工具调用预算已耗尽")
    appended = append_message(
        session,
        run,
        "user",
        {"role": "user", "content": payload.message.strip()},
        commit=False,
    )
    if appended.rejected or appended.limit_reached:
        stop_for_transcript_limit(session, run)
        return _run_read(session, run)
    run.status = "queued"
    run.waiting_reason = None
    run.cancel_requested = 0
    session.commit()
    _start(run.id, session)
    return _run_read(session, run)


@router.get(
    "/projects/{project_id}/agent/handoffs",
    response_model=HandoffListRead,
)
def list_handoffs(
    project_id: str,
    limit: int = Query(20, ge=1, le=100),
    session: Session = Depends(get_db),
) -> HandoffListRead:
    """可被新 Run 引用的交接单（按保存先后倒序）。

    只列已保存的：草稿不算——引用一份没确认过的交接，等于把不确定的东西
    固化成下一轮的已知信息。
    """
    _project(session, project_id)
    statement = select(AgentRun).where(
        AgentRun.project_id == project_id,
        AgentRun.handoff_json.is_not(None),
    )
    if session.get_bind().dialect.name == "sqlite":
        # 同一秒保存的两份交接按 uuid 排会乱序，用插入顺序才是「最新的」。
        statement = statement.order_by(text("rowid DESC"))
    else:
        statement = statement.order_by(AgentRun.created_at.desc())
    rows = session.scalars(statement.limit(limit)).all()

    items: list[HandoffSummaryRead] = []
    for row in rows:
        payload = agent_handoff.decode(row)
        if payload is None:
            continue
        stale, _report = agent_handoff.stale_report(session, payload)
        items.append(
            HandoffSummaryRead(
                run_id=row.id,
                goal=str(payload.get("goal") or ""),
                saved_at=payload.get("saved_at"),
                stale=stale,
            )
        )
    return HandoffListRead(items=items)


def _proposal_freshness(
    session: Session, proposal: AgentProposal, project: Project
) -> tuple[str, str]:
    """提案的生成依据现在还算不算数。

    返回 (状态, 一句说明)，状态是 fresh / unverifiable / unusable / changed。
    应用与列表共用这一份判定：两边各写一套，就会出现「列表说有效、应用说
    过期」的分裂。
    """
    if not proposal.context_fingerprint:
        return "unverifiable", "提案没有可校验的生成上下文"
    try:
        raw = json.loads(proposal.payload_json or "{}")
    except ValueError:
        raw = {}
    draft_id = raw.get("draft_id") if isinstance(raw, dict) else None
    if not isinstance(draft_id, str):
        return "unverifiable", "提案缺少可校验的生成上下文"
    draft = session.get(AgentDraft, draft_id)
    node = session.get(Node, proposal.target_id)
    if (
        draft is None
        or draft.run_id != proposal.run_id
        or draft.node_id != proposal.target_id
        or node is None
        or node.project_id != project.id
    ):
        return "unusable", "提案生成依据已不可用"
    path = compute_path_to_node(session, project, node)
    if context_fingerprint(session, project, node, path) != proposal.context_fingerprint:
        return "changed", "生成依据已经变化"
    return "fresh", ""


@router.get(
    "/projects/{project_id}/agent/proposals",
    response_model=ProposalListRead,
)
def list_proposals(
    project_id: str,
    node_id: str | None = None,
    status_filter: str = Query("proposed", alias="status", max_length=16),
    limit: int = Query(50, ge=1, le=200),
    session: Session = Depends(get_db),
) -> ProposalListRead:
    """列出待确认（或指定状态）的正文提案。

    作者在节点详情里写东西时最需要看到「这一章有没有等我确认的提案」；
    只看 Agent 面板的话，得先想起是哪个 Run 产出的。status=all 表示不筛状态。
    """
    project = _project(session, project_id)
    statement = select(AgentProposal).where(
        AgentProposal.project_id == project_id
    )
    if node_id:
        statement = statement.where(AgentProposal.target_id == node_id)
    if status_filter and status_filter != "all":
        statement = statement.where(AgentProposal.status == status_filter)
    rows = session.scalars(
        statement.order_by(
            AgentProposal.created_at.desc(), AgentProposal.id.desc()
        ).limit(limit)
    ).all()

    items: list[ProposalRead] = []
    for row in rows:
        state, _message = _proposal_freshness(session, row, project)
        stale = {
            "fresh": False,
            "changed": True,
            "unusable": True,
        }.get(state)
        items.append(proposal_to_read(row, stale=stale))
    return ProposalListRead(items=items)


def _snapshot_stale(
    session: Session, snapshot: AgentContextSnapshot, project: Project
) -> bool | None:
    """快照是否仍与当前作品状态一致。

    与提案过期判定复用同一个 `context_fingerprint`：两边口径必须相同，
    否则会出现「提案说过期、快照说有效」的分裂。目标节点已删除时无法判定，
    返回 None 而不是谎报有效。
    """
    if not snapshot.node_id:
        return None
    node = session.get(Node, snapshot.node_id)
    if node is None or node.project_id != project.id:
        return None
    path = compute_path_to_node(session, project, node)
    current = context_fingerprint(session, project, node, path)
    return current != snapshot.context_fingerprint


def _snapshot(session: Session, project_id: str, snapshot_id: str) -> AgentContextSnapshot:
    snapshot = session.get(AgentContextSnapshot, snapshot_id)
    if snapshot is None or snapshot.project_id != project_id:
        raise AppError(404, "AGENT_CONTEXT_NOT_FOUND", "上下文快照不存在")
    return snapshot


@router.get(
    "/projects/{project_id}/agent/runs/{run_id}/context",
    response_model=ContextSnapshotList,
)
def list_run_context(
    project_id: str,
    run_id: str,
    session: Session = Depends(get_db),
) -> ContextSnapshotList:
    """列出一个 Run 产生的全部上下文快照（新的在前）。"""
    _run(session, project_id, run_id)
    project = _project(session, project_id)
    # 与对比端点共用同一个顺序：created_at 只到秒，同一秒的两次快照按 uuid
    # 排会和「先后」相反，导致列表里的 #2 其实比 #1 更早。
    rows = list(
        reversed(snapshot_diff.ordered_snapshots(session, run_id=run_id))
    )
    return ContextSnapshotList(
        items=[
            snapshot_to_read(row, stale=_snapshot_stale(session, row, project))
            for row in rows
        ]
    )


@router.get(
    "/projects/{project_id}/agent/context/{snapshot_id}",
    response_model=ContextSnapshotRead,
)
def get_context_snapshot(
    project_id: str,
    snapshot_id: str,
    session: Session = Depends(get_db),
) -> ContextSnapshotRead:
    snapshot = _snapshot(session, project_id, snapshot_id)
    project = _project(session, project_id)
    return snapshot_to_read(
        snapshot, stale=_snapshot_stale(session, snapshot, project)
    )


@router.get(
    "/projects/{project_id}/agent/runs/{run_id}/snapshots/diff",
    response_model=SnapshotDiffRead,
)
def diff_run_snapshots(
    project_id: str,
    run_id: str,
    against: str | None = None,
    session: Session = Depends(get_db),
) -> SnapshotDiffRead:
    """比较本轮相邻两次上下文快照差在哪。

    默认拿本轮最后两次；本轮只有一次时和同一项目更早的一次比（通常是
    上一轮 Run）——作者想知道的是「这次和上次到底差在哪」，不是「本轮只有
    一份所以没法比」。用 `against` 可以指定基准快照。
    """
    run = _run(session, project_id, run_id)
    base, target, scope = snapshot_diff.resolve_pair(session, run, against)
    return SnapshotDiffRead(**snapshot_diff.diff(base, target, scope=scope))


@router.post(
    "/projects/{project_id}/agent/proposals/{proposal_id}:apply",
    response_model=ProposalApplyRead,
)
def apply_proposal(
    project_id: str,
    proposal_id: str,
    payload: ProposalAction,
    session: Session = Depends(get_db),
) -> ProposalApplyRead:
    proposal = _proposal(session, project_id, proposal_id)
    if proposal.status == "applied":
        return ProposalApplyRead(
            proposal=proposal_to_read(proposal),
            node_id=proposal.target_id,
            applied=True,
        )
    if proposal.status != "proposed":
        raise AppError(409, "AGENT_PROPOSAL_NOT_APPLICABLE", "提案当前不可应用")
    try:
        raw = json.loads(proposal.payload_json)
    except ValueError as exc:
        raise AppError(422, "AGENT_PROPOSAL_INVALID", "提案载荷损坏") from exc
    content = raw.get("content") if isinstance(raw, dict) else None
    if not isinstance(content, str):
        raise AppError(422, "AGENT_PROPOSAL_INVALID", "提案缺少正文")
    try:
        if proposal.context_fingerprint:
            state, _message = _proposal_freshness(
                session, proposal, _project(session, project_id)
            )
            if state != "fresh":
                messages = {
                    "unverifiable": "提案缺少可校验的生成上下文，请重新生成",
                    "unusable": "提案生成依据已不可用，请重新生成",
                    "changed": "生成依据已经变化，提案已过期；请重新检查后再生成",
                }
                raise AppError(
                    409,
                    "AGENT_PROPOSAL_STALE",
                    messages.get(state, "提案已过期，请重新生成"),
                    False,
                )
        from app.services.agent_literal_edit import verify_literal_result
        from app.services.agent_save import content_hash
        target = session.get(Node, proposal.target_id)
        if (target is not None and target.project_id == project_id
                and content_hash(target.content) == proposal.base_content_hash):
            run = _run(session, project_id, proposal.run_id)
            verify_literal_result(run.user_goal, target.content or "", content)
        node, duplicate = apply_content_proposal(
            session,
            ProposalApplication(
                project_id=project_id,
                node_id=proposal.target_id,
                content=content,
                base_content_hash=proposal.base_content_hash,
                idempotency_key=payload.idempotency_key,
            ),
        )
        # 正文、revision、台账任务和提案状态同事务提交。
        proposal = _proposal(session, project_id, proposal_id)
        proposal.status = "applied"
        proposal.applied_at = utc_now_iso()
        # 提案已落地：`base_revision_id` 不再是"要保留的基线"，
        # 该版本可以重新参与滚动清理，否则每个被采纳的提案都会永久
        # 占住一条版本名额（上限 10 条会被慢慢吃满）。
        unpin_revision(session, reason="proposal", ref_id=proposal.id)
        session.commit()
        job = ledger_sync.find_job_by_idempotency(
            session, node.id, payload.idempotency_key
        )
        if job is not None and not duplicate:
            from app.services.content_save import ContentSaveResult, schedule_background
            schedule_background(session, ContentSaveResult(node, job, background_pending=True))
    except AppError as exc:
        session.rollback()
        if exc.code == "AGENT_PROPOSAL_STALE":
            proposal = _proposal(session, project_id, proposal_id)
            proposal.status = "stale"
            session.commit()
        elif exc.code == "IDEMPOTENCY_KEY_REUSED":
            proposal = _proposal(session, project_id, proposal_id)
            proposal.status = "stale"
            session.commit()
        raise
    return ProposalApplyRead(
        proposal=proposal_to_read(proposal),
        node_id=node.id,
        applied=True,
    )


@router.post(
    "/projects/{project_id}/agent/proposals/{proposal_id}:reject",
    response_model=ProposalRead,
)
def reject_proposal(
    project_id: str,
    proposal_id: str,
    payload: ProposalAction,
    session: Session = Depends(get_db),
) -> ProposalRead:
    proposal = _proposal(session, project_id, proposal_id)
    if proposal.status != "proposed":
        raise AppError(409, "AGENT_PROPOSAL_NOT_REJECTABLE", "提案当前不可拒绝")
    proposal.status = "rejected"
    # 拒绝后没有任何东西再引用那一版，释放钉住。
    unpin_revision(session, reason="proposal", ref_id=proposal.id)
    session.commit()
    return proposal_to_read(proposal)

