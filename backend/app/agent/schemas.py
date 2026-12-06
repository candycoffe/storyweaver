"""Agent HTTP 请求/响应模型。"""

from __future__ import annotations

import json
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

from app.models import (
    AgentContextSnapshot,
    AgentConversation,
    AgentMessage,
    AgentProposal,
    AgentRun,
    AgentRunStep,
    utc_now_iso,
)
from app.schemas import GenerationMeta


class ConversationCreate(BaseModel):
    title: str | None = Field(default=None, max_length=200)


class ConversationRead(BaseModel):
    id: str
    project_id: str
    title: str
    created_at: str
    updated_at: str


class ConversationListRead(BaseModel):
    items: list[ConversationRead]


class TurnCreate(BaseModel):
    goal: str = Field(min_length=1, max_length=4000)
    node_id: str | None = None
    idempotency_key: str | None = Field(default=None, max_length=128)
    # 作者在本次 Run 前固定/排除的来源（方案 §4.3 / C1「用户可在 Run 前
    # 固定或排除来源」）。只对本次 Run 生效，不隐式跨 Run 延续。
    author_pins: list[str] = Field(default_factory=list, max_length=64)
    author_excludes: list[str] = Field(default_factory=list, max_length=64)
    # 跨分支检索必须显式开启并记录授权；默认只在目标路径内。
    scope: str = Field(default="target_path", max_length=32)
    # 来源白/黑名单（方案 §4.3 ContextPolicy）。空表示不限制；
    # 两者都传时「排除」优先，与 apply_policy 的口径一致。
    included_sources: list[str] = Field(default_factory=list, max_length=64)
    excluded_sources: list[str] = Field(default_factory=list, max_length=64)
    # 引用哪一轮的交接单（方案 C3）。只接受本项目、已保存过的交接。
    handoff_run_id: str | None = Field(default=None, max_length=64)


class HandoffSummaryRead(BaseModel):
    """可被新 Run 引用的交接单（只给列表用）。"""

    run_id: str
    goal: str
    saved_at: str | None = None
    # True=来源已变，False=仍有效，None=无法判定。
    stale: bool | None = None


class HandoffListRead(BaseModel):
    items: list[HandoffSummaryRead] = Field(default_factory=list)


class ContinueRun(BaseModel):
    message: str = Field(min_length=1, max_length=4000)


class TurnRead(BaseModel):
    run_id: str
    status: str


class StepRead(BaseModel):
    id: str
    sequence: int
    kind: str
    tool_name: str | None
    status: str
    summary: str | None = None
    source_refs: list[dict[str, Any]] = Field(default_factory=list)
    error_code: str | None = None
    model: str | None = None
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    latency_ms: int | None = None
    started_at: str | None = None
    finished_at: str | None = None


class MessageRead(BaseModel):
    role: str
    run_id: str | None
    created_at: str
    payload: dict[str, Any]


class ProposalRead(BaseModel):
    id: str
    run_id: str
    target_type: str
    target_id: str
    action: str
    summary: str
    status: str
    source_refs: list[dict[str, Any]] = Field(default_factory=list)
    base_content_hash: str
    payload: dict[str, Any] = Field(default_factory=dict)
    created_at: str
    applied_at: str | None = None
    # 生成依据是否已变化：True=过期，False=仍有效，None=无法判定。
    # 只有列表接口会算它（应用接口自己会拒），免得每处都算一遍。
    stale: bool | None = None


class ProposalListRead(BaseModel):
    items: list[ProposalRead] = Field(default_factory=list)


class RunRead(BaseModel):
    id: str
    conversation_id: str
    project_id: str
    user_goal: str
    target_node_id: str | None
    status: str
    current_step: int
    cancel_requested: bool
    waiting_reason: str | None
    # `final` 结束时的答复正文；与 waiting_reason 互斥，见 AgentRun 的注释。
    final_answer: str | None = None
    error_code: str | None
    error_message: str | None
    plan: list[str] = Field(default_factory=list)
    steps: list[StepRead] = Field(default_factory=list)
    proposals: list[ProposalRead] = Field(default_factory=list)
    tool_calls: int = 0
    agent_decisions: int = 0
    provider_calls: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    max_tool_calls: int = 16
    max_agent_decisions: int = 14
    max_provider_calls: int = 20
    max_tokens: int = 120000
    cost_estimate: None = None
    started_at: str | None = None
    finished_at: str | None = None
    created_at: str


class ConversationDetailRead(BaseModel):
    conversation: ConversationRead
    messages: list[MessageRead] = Field(default_factory=list)
    runs: list[RunRead] = Field(default_factory=list)


class ProposalAction(BaseModel):
    idempotency_key: str = Field(min_length=1, max_length=128)
    rejection_reason: str | None = Field(default=None, max_length=1000)


class ProposalApplyRead(BaseModel):
    proposal: ProposalRead
    node_id: str
    applied: bool


class ContextSnapshotRead(BaseModel):
    """一次上下文快照；`blocks` 与正文预览里的清单同结构。"""

    id: str
    run_id: str
    project_id: str
    node_id: str | None
    context_fingerprint: str
    version: str | None = None
    estimator: str | None = None
    policy: dict[str, Any] | None = None
    totals: dict[str, Any] = Field(default_factory=dict)
    blocks: list[dict[str, Any]] = Field(default_factory=list)
    trigger: str
    created_at: str
    # 快照是否仍与当前作品状态一致；None 表示无法判定（目标节点已删）。
    stale: bool | None = None
    # 来源摘录的保留状态：full / incomplete / purged。
    # purged 表示已过 90 天保留窗口，只剩 manifest 里的 hash 引用。
    excerpt_state: str = "full"
    excerpt_purged_at: str | None = None
    excerpt_bytes: int = 0


class ContextSnapshotList(BaseModel):
    items: list[ContextSnapshotRead] = Field(default_factory=list)


def conversation_to_read(value: AgentConversation) -> ConversationRead:
    return ConversationRead(
        id=value.id,
        project_id=value.project_id,
        title=value.title,
        created_at=value.created_at,
        updated_at=value.updated_at,
    )


def proposal_to_read(
    value: AgentProposal, *, stale: bool | None = None
) -> ProposalRead:
    try:
        payload = json.loads(value.payload_json)
    except ValueError:
        payload = {}
    try:
        refs = json.loads(value.source_refs_json or "[]")
    except ValueError:
        refs = []
    return ProposalRead(
        id=value.id,
        run_id=value.run_id,
        target_type=value.target_type,
        target_id=value.target_id,
        action=value.action,
        summary=value.summary,
        status=value.status,
        source_refs=refs if isinstance(refs, list) else [],
        base_content_hash=value.base_content_hash,
        payload=payload if isinstance(payload, dict) else {},
        created_at=value.created_at,
        applied_at=value.applied_at,
        stale=stale,
    )


def _merge_excerpts(
    blocks: list[dict[str, Any]], excerpt_json: str | None
) -> list[dict[str, Any]]:
    """把独立存储的来源摘录合并回块。

    摘录单独存一列（便于按保留期清除），但读取时仍按块返回，前端不必
    关心存储细节。已过保留窗口的块不带 `excerpt` 字段——让"原文没了"
    表现为字段缺失，而不是一个看起来正常的空字符串。
    """
    try:
        excerpts = json.loads(excerpt_json or "{}")
    except ValueError:
        excerpts = {}
    if not isinstance(excerpts, dict) or not excerpts:
        return blocks
    merged: list[dict[str, Any]] = []
    for block in blocks:
        excerpt = excerpts.get(str(block.get("id")))
        if isinstance(excerpt, str) and excerpt:
            merged.append({**block, "excerpt": excerpt})
        else:
            merged.append(block)
    return merged


def snapshot_to_read(
    value: AgentContextSnapshot,
    *,
    stale: bool | None = None,
) -> ContextSnapshotRead:
    """把快照行还原成可读结构；清单损坏时返回空块而不是抛错。"""
    try:
        manifest = json.loads(value.manifest_json or "{}")
    except ValueError:
        manifest = {}
    if not isinstance(manifest, dict):
        manifest = {}
    blocks = manifest.get("blocks")
    totals = manifest.get("totals")
    policy = manifest.get("policy")
    raw_blocks = (
        [item for item in blocks if isinstance(item, dict)]
        if isinstance(blocks, list)
        else []
    )
    merged_blocks = _merge_excerpts(raw_blocks, value.excerpt_json)
    excerpt_bytes = sum(
        len(str(item.get("excerpt") or "").encode("utf-8"))
        for item in merged_blocks
    )
    return ContextSnapshotRead(
        id=value.id,
        run_id=value.run_id,
        project_id=value.project_id,
        node_id=value.node_id,
        context_fingerprint=value.context_fingerprint,
        version=manifest.get("version"),
        estimator=manifest.get("estimator"),
        policy=policy if isinstance(policy, dict) else None,
        totals=totals if isinstance(totals, dict) else {},
        blocks=merged_blocks,
        trigger=value.trigger,
        created_at=value.created_at,
        stale=stale,
        excerpt_state=value.excerpt_state or "full",
        excerpt_purged_at=value.excerpt_purged_at,
        excerpt_bytes=excerpt_bytes,
    )


def run_to_read(
    run: AgentRun,
    steps: list[AgentRunStep],
    proposals: list[AgentProposal],
) -> RunRead:
    try:
        plan = json.loads(run.plan_json or "[]")
    except ValueError:
        plan = []
    return RunRead(
        id=run.id,
        conversation_id=run.conversation_id,
        project_id=run.project_id,
        user_goal=run.user_goal,
        target_node_id=run.target_node_id,
        status=run.status,
        current_step=run.current_step,
        cancel_requested=bool(run.cancel_requested),
        waiting_reason=run.waiting_reason,
        final_answer=run.final_answer,
        error_code=run.error_code,
        error_message=run.error_message,
        plan=[str(item) for item in plan] if isinstance(plan, list) else [],
        steps=[
            StepRead(
                id=step.id,
                sequence=step.sequence,
                kind=step.kind,
                tool_name=step.tool_name,
                status=step.status,
                summary=step.result_summary,
                source_refs=json.loads(step.source_refs_json or "[]")
                if step.source_refs_json
                else [],
                error_code=step.error_code,
                model=step.model,
                prompt_tokens=step.prompt_tokens,
                completion_tokens=step.completion_tokens,
                latency_ms=step.latency_ms,
                started_at=step.started_at,
                finished_at=step.finished_at,
            )
            for step in steps
        ],
        proposals=[proposal_to_read(item) for item in proposals],
        tool_calls=run.tool_calls,
        agent_decisions=run.agent_decisions,
        provider_calls=run.provider_calls,
        prompt_tokens=run.prompt_tokens,
        completion_tokens=run.completion_tokens,
        max_tool_calls=run.max_tool_calls,
        max_agent_decisions=run.max_agent_decisions,
        max_provider_calls=run.max_provider_calls,
        max_tokens=run.max_tokens,
        started_at=run.started_at,
        finished_at=run.finished_at,
        created_at=run.created_at,
    )


# --- C3：跨 Run 交接摘要（方案 §4.4 第 10 步） -----------------------------


class HandoffSourceRead(BaseModel):
    """一条来源：当时读的是哪个章节的哪一版。

    status 只在读取已保存的交接时才有值：current / changed / deleted / unknown。
    unknown 是「记录里没有 hash，无从比对」，不能当成有效。
    """

    node_id: str | None = None
    node_title: str | None = None
    revision_id: str | None = None
    content_hash: str | None = None
    status: str | None = None


class AgentHandoffRead(BaseModel):
    version: str = "handoff-v1"
    run_id: str | None = None
    goal: str
    confirmed: list[str] = Field(default_factory=list)
    open: list[str] = Field(default_factory=list)
    rejected: list[str] = Field(default_factory=list)
    next_steps: list[str] = Field(default_factory=list)
    # model / deterministic：内容是谁写的。deterministic 时 fallback_reason 说明原因。
    generator: str = "deterministic"
    fallback_reason: str | None = None
    notes: list[str] = Field(default_factory=list)
    sources: list[HandoffSourceRead] = Field(default_factory=list)
    # saved=false 表示这是刚生成、还没保存的草稿（预览阶段）。
    saved: bool = False
    created_at: str | None = None
    saved_at: str | None = None
    # True 表示来源正文已变；None 表示无法判定（没有来源或无从比对）。
    stale: bool | None = None
    # 供「复制」按钮直接使用；排版只在服务端定义一份。
    markdown: str | None = None
    meta: GenerationMeta | None = None


class AgentHandoffGenerate(BaseModel):
    # 默认调模型：方案 §4.4 为交接预留了 1 次调用与 2000 tokens。
    # 关掉是作者主动选择（省钱/不想联网），响应里会写明。
    use_model: bool = True


class AgentHandoffSave(BaseModel):
    """作者改完的版本；来源与 hash 由服务端重算，作者不能手改。"""

    goal: str = Field(min_length=1, max_length=500)
    confirmed: list[str] = Field(default_factory=list, max_length=32)
    open: list[str] = Field(default_factory=list, max_length=32)
    rejected: list[str] = Field(default_factory=list, max_length=32)
    next_steps: list[str] = Field(default_factory=list, max_length=32)
    notes: list[str] = Field(default_factory=list, max_length=32)
    generator: str = Field(default="model", max_length=32)
    fallback_reason: str | None = Field(default=None, max_length=64)
    created_at: str | None = Field(default=None, max_length=64)


# --- C3：上下文快照对比（方案 §4.7） ---------------------------------------


class SnapshotBlockDiffRead(BaseModel):
    id: str
    label: str
    source_type: str | None = None
    kind: str | None = None
    priority: int | None = None
    status: str
    # content / reason / dropped / chars：变化发生在哪一层。
    changed_fields: list[str] = Field(default_factory=list)
    # 缺 content_hash 时只能按字数与注入状态判断，不能声称原文相同。
    hash_available: bool = True
    base: dict[str, Any] | None = None
    target: dict[str, Any] | None = None


class SnapshotRefRead(BaseModel):
    id: str
    run_id: str
    node_id: str | None = None
    created_at: str
    context_fingerprint: str
    trigger: str | None = None


class SnapshotDiffRead(BaseModel):
    run_id: str
    # same_run / cross_run / explicit：这次到底拿哪两份在比。
    scope: str
    base: SnapshotRefRead
    target: SnapshotRefRead
    fingerprint_changed: bool = False
    legacy: bool = False
    totals: dict[str, int] = Field(default_factory=dict)
    blocks: list[SnapshotBlockDiffRead] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)

