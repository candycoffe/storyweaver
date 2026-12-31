"""正文 Agent 首版工具目录与领域调用。"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.errors import AppError
from app.agent.context import (
    context_fingerprint,
    decode_manifest,
    encode_manifest,
    fingerprint_from_manifest,
)
from app.llm.context_manifest import (
    EXCERPT_LIMIT_BYTES,
    SOURCE_NODE_CONTENT,
    ContextBlock,
    ContextPolicy,
    build_excerpts,
)
from app.llm.context_pack import (
    build_content_context,
    fit_context_user,
    render_event_block,
    render_fact_block,
    render_relation_block,
)
from app.models import (
    AgentContextSnapshot,
    AgentDraft,
    AgentProposal,
    AgentRun,
    Node,
    NodeRevision,
    OutlineItem,
    Project,
    SettingItem,
)
from app.path_service import compute_path_to_node
from app.revisions import pin_revision
from app.services import content_generation, content_review, ledger, continuation_flow
from app.services.ledger_sync import content_hash
from app.services.retrieval import search_paths
from app.agent.registry import ToolRegistry, ToolSpec


@dataclass
class ToolContext:
    session: Session
    project: Project
    run: AgentRun
    path: list[Node]
    current_step_id: str | None = None

    @property
    def target(self) -> Node | None:
        node_id = self.run.target_node_id
        if node_id:
            node = self.session.get(Node, node_id)
            if node is None or node.project_id != self.project.id:
                raise AppError(404, "NODE_NOT_FOUND", "目标节点不存在")
            return node
        if self.project.active_node_id:
            node = self.session.get(Node, self.project.active_node_id)
            if node is not None and node.project_id == self.project.id:
                return node
        return self.path[-1] if self.path else None

    @property
    def draft(self) -> AgentDraft | None:
        return self.session.scalars(
            select(AgentDraft)
            .where(AgentDraft.run_id == self.run.id)
            # Existing rows use seconds, new drafts preserve sub-second order.
            # Remove trailing Z so a same-second fractional stamp sorts after
            # an old stamp, rather than before it ('.' sorts before 'Z').
            .order_by(func.rtrim(AgentDraft.created_at, "Z").desc(),
                      AgentDraft.revision.desc(), AgentDraft.id.desc())
            .limit(1)
        ).first()


class EmptyArgs(BaseModel):
    pass


class SnapshotArgs(BaseModel):
    node_id: str | None = None


class SearchArgs(BaseModel):
    query: str = Field(min_length=1, max_length=200)
    limit: int = Field(default=5, ge=1, le=10)
    node_id: str | None = None


class ReadArgs(BaseModel):
    node_id: str
    start: int = Field(default=0, ge=0)
    limit: int = Field(default=2400, ge=1, le=8000)


class StateArgs(BaseModel):
    node_id: str | None = None


class SettingArgs(BaseModel):
    query: str | None = Field(default=None, max_length=100)
    item_type: str | None = None
    limit: int = Field(default=10, ge=1, le=30)


class GenerateArgs(BaseModel):
    node_id: str | None = None
    instruction: str = Field(default="", max_length=500)


class CheckArgs(BaseModel):
    draft_id: str | None = None


class ReviewArgs(BaseModel):
    draft_id: str | None = None


class ReviseArgs(BaseModel):
    draft_id: str | None = None
    instruction: str = Field(min_length=1, max_length=1000)


class ProposalArgs(BaseModel):
    draft_id: str | None = None
    summary: str = Field(default="正文续写提案", max_length=500)


def _resolve_draft(context: ToolContext, draft_id: str | None = None) -> AgentDraft:
    draft = context.draft
    if draft is None or (draft_id and draft.id != draft_id):
        raise AppError(422, "AGENT_DRAFT_NOT_FOUND", "当前运行没有可用的草稿")
    return draft


def _begin_provider_call(context: ToolContext) -> None:
    if context.run.provider_calls >= context.run.max_provider_calls:
        raise AppError(
            409,
            "AGENT_PROVIDER_BUDGET",
            "Provider 请求预算已耗尽",
            False,
        )
    # 失败请求同样消耗一次实际调用预算，避免通过失败重试绕过硬上限。
    context.run.provider_calls += 1


def _ref_node(node: Node, *, label: str | None = None) -> dict[str, Any]:
    return {
        "type": "node",
        "node_id": node.id,
        "title": label or node.title,
        "revision": content_hash(node.content),
    }


def _context_node(context: ToolContext, node_id: str | None) -> Node:
    if node_id:
        node = context.session.get(Node, node_id)
        if node is None or node.project_id != context.project.id:
            raise AppError(404, "NODE_NOT_FOUND", "节点不属于当前项目")
        return node
    target = context.target
    if target is None:
        raise AppError(422, "AGENT_TARGET_REQUIRED", "请先指定目标章节")
    return target


def _context_path(context: ToolContext, node: Node) -> list[Node]:
    return compute_path_to_node(context.session, context.project, node)


def run_policy(context: ToolContext, node: Node | None = None) -> ContextPolicy:
    """取出本次 Run 固定的策略。

    Run 启动时把策略写进 `write_scope_json.context_policy`；这里只读不写。
    找不到（旧 Run）时按 target_path 构造等价默认值，保证恢复旧 Run 仍能
    工作，但不会因此放宽范围。
    """
    scope: dict[str, Any] = {}
    try:
        loaded = json.loads(context.run.write_scope_json or "{}")
        if isinstance(loaded, dict):
            scope = loaded
    except ValueError:
        scope = {}
    stored = ContextPolicy.from_dict(scope.get("context_policy"))
    if stored is not None:
        return stored
    path = context.path
    target = node or context.target
    return ContextPolicy(
        project_id=context.project.id,
        target_node_id=target.id if target is not None else None,
        path_ids=[item.id for item in path],
    )


def writing_visibility(context: ToolContext, scope_node: Node | None = None):
    """The trusted goal and target, not generated tool arguments, grant access."""
    from app.llm.continuation_visibility import Visibility
    from app.llm.generation_settings import render_author_constraints, resolve_generation_settings
    target = context.target
    node = scope_node or target
    policy = run_policy(context, target)
    excluded = set(policy.author_excludes)
    if target is not None and node is not None and node.id != target.id:
        if node.id in {item.id for item in _context_path(context,target)}:
            # An ancestor can be read with the current writing target's
            # permission, rather than its historical disclosure decision.
            return writing_visibility(context)
    _, relations, events = ledger.collect_valid(
        context.session, context.project.id, _context_path(context,node) if node is not None else [],
        node.id if node is not None else None, phase="before"
    )

    def keep(row):
        return not ({row.id, getattr(row,"_resolved_scope",None),
                     getattr(row,"valid_from_node",None),getattr(row,"planted_node",None)} & excluded)

    eligible = [r.id for r in relations if keep(r)] if (
        "ledger_relations" not in excluded and policy.source_allowed("character_relation")
    ) else []
    allowed_events = [r for r in events if keep(r)] if (
        "open_events" not in excluded and policy.source_allowed("narrative_event")
    ) else []
    visibility = Visibility.for_scene(
        relations, allowed_events, node, context.run.user_goal or "",
        constraints=render_author_constraints(resolve_generation_settings(context.project)),
        allow_reveal=target is not None and node is not None and target.id == node.id, eligible_ids=eligible,
    )
    if target is not None and node.id != target.id:
        # A tool may explicitly inspect another branch for review, but that
        # branch must not authorize a secret for this writing run.
        target_visibility = writing_visibility(context)
        forbidden = tuple(sorted(set(visibility.forbidden) | set(target_visibility.forbidden),
                                 key=lambda term: (-len(term),term)))
        return Visibility(forbidden)
    return visibility


def _safe_agent_result(context: ToolContext, result, scope_node=None, *, visibility=None):
    return (visibility if visibility is not None else writing_visibility(context, scope_node)).safe_value(result)


def _record_context_snapshot(
    context: ToolContext,
    node: Node,
    fingerprint: str,
    manifest_json: str,
    *,
    trigger: str = "generate_content_draft",
    blocks: list[ContextBlock] | None = None,
) -> AgentContextSnapshot:
    """落一条上下文快照；只追加，绝不改写既有快照。

    快照与草稿共用同一份 `manifest_json`，因此两者的 `content_hash` 与
    `reason` 可以直接对齐，不存在"草稿说删了、快照说没删"的漂移。

    来源摘录单独存 `excerpt_json`（方案 §4.6 / §9.2，每快照累计 ≤64 KiB）：
    manifest 是装配依据，摘录是当时的原文副本，两者保留期不同，所以不能
    压在同一个字段里。
    """
    manifest = decode_manifest(manifest_json) or {}
    excerpts = (
        build_excerpts(blocks) if blocks else {"items": {}, "incomplete": False,
                                               "truncated_blocks": 0, "bytes": 0,
                                               "limit": EXCERPT_LIMIT_BYTES}
    )
    snapshot = AgentContextSnapshot(
        run_id=context.run.id,
        project_id=context.project.id,
        node_id=node.id,
        context_fingerprint=fingerprint,
        manifest_json=manifest_json,
        policy_json=json.dumps(
            {
                "trigger": trigger,
                "version": manifest.get("version"),
                "estimator": manifest.get("estimator"),
                "policy": manifest.get("policy"),
                "totals": manifest.get("totals"),
                # 摘录是否完整也要留痕：超过 64 KiB 被截断时，回看者必须
                # 知道"这份副本不是全文"，而不是以为来源本来就写到那里。
                "excerpt_bytes": excerpts["bytes"],
                "excerpt_limit": excerpts["limit"],
                "excerpt_incomplete": excerpts["incomplete"],
                "excerpt_truncated_blocks": excerpts["truncated_blocks"],
            },
            ensure_ascii=False,
        ),
        excerpt_json=json.dumps(excerpts["items"], ensure_ascii=False),
        excerpt_state="incomplete" if excerpts["incomplete"] else "full",
        trigger=trigger,
    )
    context.session.add(snapshot)
    return snapshot


def get_project_snapshot(args: SnapshotArgs, context: ToolContext) -> dict[str, Any]:
    node = _context_node(context, args.node_id)
    policy = run_policy(context, node)
    cross_scope = _outside_policy_path(node, policy)
    path = _context_path(context, node)
    facts, relations, events = ledger.collect_valid(
        context.session, context.project.id, path, node.id, phase="before"
    )
    outline_item = (
        context.session.get(OutlineItem, node.outline_item_id)
        if node.outline_item_id
        else None
    )
    return _safe_agent_result(context, {
        "status": "success",
        "summary": f"{context.project.title} · 当前目标「{node.title}」",
        "data": {
            "project": {
                "id": context.project.id,
                "title": context.project.title,
                "theme": context.project.theme,
            },
            "target": {
                "id": node.id,
                "title": node.title,
                "summary": node.summary,
                "content_hash": content_hash(node.content),
                "content_chars": len(node.content or ""),
                "outline_item": outline_item.text if outline_item else None,
            },
            "path": [item.title for item in path],
            "counts": {
                "facts": len(facts),
                "relations": len(relations),
                "open_events": len(events),
            },
        },
        "source_refs": [_ref_node(node)],
        "warnings": [_out_of_scope_warning(node)] if cross_scope else [],
        "error": None,
    }, node)


def _outside_policy_path(node: Node, policy: ContextPolicy) -> bool:
    """节点是否在本次策略允许的路径之外。

    与 `search_story` 的判定同源（`policy.all_path_ids()` 交集）：越界读是
    模型主动行为，允许但必须让作者在 warnings 里看得见，否则审计里查不出
    「这次读越了界」。
    """
    allowed = set(policy.all_path_ids())
    if not allowed:
        # 策略没有路径信息时无法判断越界，按不越界处理（旧 Run 兼容）。
        return False
    return node.id not in allowed


def _out_of_scope_warning(node: Node) -> str:
    return (
        f"读取了目标路径之外的章节「{node.title}」（node_id={node.id}）；"
        "内容仅作参考，引用前需确认所属分支"
    )


def search_story(args: SearchArgs, context: ToolContext) -> dict[str, Any]:
    """在目标分支内检索正文；检索逻辑全在 `services.retrieval.search_paths`。"""
    policy = run_policy(context)
    path = context.path
    scope_node = context.target
    cross_scope = False
    if args.node_id:
        scope_node = _context_node(context, args.node_id)
        path = _context_path(context, scope_node)
        # 模型显式指定了另一个节点作检索范围：这是一次单次、可见的越界，
        # 不是悄悄扩大范围。策略只约束默认范围，这里把它记进 warnings 并
        # 保留在结果里，作者能从来源看到读了哪条分支。
        target_path = set(policy.all_path_ids())
        cross_scope = bool(target_path) and not {
            item.id for item in path
        }.issubset(target_path)
    if not path:
        return {
            "status": "success",
            "summary": "目标分支为空，没有可检索正文",
            "data": {"query": args.query, "matches": []},
            "source_refs": [],
            "warnings": [],
            "error": None,
        }
    if not policy.source_allowed(SOURCE_NODE_CONTENT):
        return {
            "status": "success",
            "summary": "本次范围不允许检索正文",
            "data": {"query": args.query, "matches": []},
            "source_refs": [],
            "warnings": ["检索来源已被本次上下文策略排除"],
            "error": None,
        }
    # 显式越界时不做 path 交集过滤，否则 node_id 会静默失效；其余情况一律
    # 按策略收窄。
    result = search_paths(
        context.session,
        project_id=context.project.id,
        path_ids=[item.id for item in path],
        query=args.query,
        limit=min(args.limit, policy.top_k),
        policy=None if cross_scope else policy,
        context_node_id=args.node_id or (context.target.id if context.target else None),
    )
    visibility = writing_visibility(context, scope_node)
    safe_matches = []
    for match in result.matches:
        source = (context.session.get(NodeRevision, match.revision_id) if match.historical and match.revision_id
                  else context.session.get(Node, match.node_id))
        if source is None or visibility.restricted(source.content or "") or visibility.restricted(match.excerpt):
            continue
        safe_matches.append(match)
    warnings = list(result.warnings)
    if len(safe_matches) != len(result.matches):
        warnings.append("部分来源含本章不可揭示信息，已略去原文")
    if cross_scope:
        warnings.append(
            "本次检索指定了目标路径之外的章节；结果仅作参考，引用前需确认分支"
        )
    return _safe_agent_result(context, {
        "status": "success",
        "summary": f"在目标分支找到 {len(safe_matches)} 条匹配",
        "data": {
            "query": args.query,
            "matches": [item.as_dict() for item in safe_matches],
        },
        "source_refs": [ref for ref in result.source_refs if ref.get("node_id") in {item.node_id for item in safe_matches}],
        "warnings": warnings,
        "error": None,
    }, scope_node, visibility=visibility)


def read_source(args: ReadArgs, context: ToolContext) -> dict[str, Any]:
    node = _context_node(context, args.node_id)
    policy = run_policy(context, node)
    cross_scope = _outside_policy_path(node, policy)
    text = node.content or ""
    visibility = writing_visibility(context, node)
    if visibility.restricted(text):
        return _safe_agent_result(context, {
            "status": "success", "summary": "本章不可揭示此来源的内容",
            "data": {"node_id": node.id, "content": "", "restricted": True,
                     "start": args.start, "end": args.start, "total_chars": len(text),
                     "cross_scope": cross_scope},
            "source_refs": [], "warnings": ["原文因可见性边界已略去"], "error": None,
        }, node, visibility=visibility)
    chunk = text[args.start : args.start + args.limit]
    return _safe_agent_result(context, {
        "status": "success",
        "summary": (
            f"读取路径外「{node.title}」第 {args.start}-{args.start + len(chunk)} 字"
            if cross_scope
            else f"读取「{node.title}」第 {args.start}-{args.start + len(chunk)} 字"
        ),
        "data": {
            "node_id": node.id,
            "title": node.title,
            "content": chunk,
            "start": args.start,
            "end": args.start + len(chunk),
            "total_chars": len(text),
            "content_hash": content_hash(text),
            "cross_scope": cross_scope,
        },
        "source_refs": [_ref_node(node)],
        "warnings": [_out_of_scope_warning(node)] if cross_scope else [],
        "error": None,
    }, node, visibility=visibility)


def get_story_state(args: StateArgs, context: ToolContext) -> dict[str, Any]:
    node = _context_node(context, args.node_id)
    policy = run_policy(context, node)
    cross_scope = _outside_policy_path(node, policy)
    path = _context_path(context, node)
    facts, relations, events = ledger.collect_valid(
        context.session, context.project.id, path, node.id, phase="before"
    )
    visibility = writing_visibility(context, node)
    excluded=set(policy.author_excludes)
    def keep(row):
        return not ({row.id,getattr(row,"_resolved_scope",None),getattr(row,"valid_from_node",None),getattr(row,"planted_node",None)} & excluded)
    facts=[r for r in facts if keep(r)] if "ledger_facts" not in excluded and policy.source_allowed("narrative_fact") else []
    relations=[r for r in relations if keep(r)] if "ledger_relations" not in excluded and policy.source_allowed("character_relation") else []
    events=[r for r in events if keep(r)] if "open_events" not in excluded and policy.source_allowed("narrative_event") else []
    return _safe_agent_result(context, {
        "status": "success",
        "summary": f"目标节点有效事实 {len(facts)}、关系 {len(relations)}、未回收伏笔 {len(events)}",
        "data": {
            "node_id": node.id,
            "facts": visibility.safe(render_fact_block(facts, path,include_evidence=policy.source_allowed("node_revision"),visibility=visibility)),
            "relations": visibility.safe(render_relation_block(relations,path,events=events,node=node,visibility=visibility)),
            "events": visibility.safe(render_event_block(events,path,node=node,visibility=visibility)),
            "cross_scope": cross_scope,
        },
        "source_refs": [_ref_node(node)],
        "warnings": [_out_of_scope_warning(node)] if cross_scope else [],
        "error": None,
    }, node, visibility=visibility)


def list_setting_items(args: SettingArgs, context: ToolContext) -> dict[str, Any]:
    statement = select(SettingItem).where(
        SettingItem.project_id == context.project.id
    )
    if args.query:
        statement = statement.where(SettingItem.name.like(f"%{args.query}%"))
    if args.item_type:
        statement = statement.where(SettingItem.type == args.item_type)
    rows = context.session.scalars(statement.limit(args.limit)).all()
    return _safe_agent_result(context, {
        "status": "success",
        "summary": f"读取到 {len(rows)} 张设定卡",
        "data": {
            "items": [
                {
                    "id": row.id,
                    "type": row.type,
                    "name": row.name,
                    "role": row.role,
                    "description": row.description,
                }
                for row in rows
            ]
        },
        "source_refs": [
            {"type": "setting_item", "id": row.id, "name": row.name}
            for row in rows
        ],
        "warnings": [],
        "error": None,
    })


def run_handoff_text(context: ToolContext) -> str | None:
    """本 Run 引用的交接单正文（方案 C3）。

    交接在创建 Run 时固定进 write_scope_json：它属于「本轮开始时的已知信息」，
    之后不会因为别人改了交接单而变化，重放 transcript 也不会漂。
    """
    try:
        loaded = json.loads(context.run.write_scope_json or "{}")
    except ValueError:
        return None
    if not isinstance(loaded, dict):
        return None
    handoff = loaded.get("handoff")
    if not isinstance(handoff, dict):
        return None
    text = handoff.get("text")
    return text if isinstance(text, str) and text.strip() else None


def _normal_ref_set(refs):
    if not isinstance(refs,list) or any(not isinstance(ref,dict) for ref in refs):
        raise AppError(422,"AGENT_CONTEXT_SCOPE_INVALID","草稿来源清单无效，请重新生成。")
    return {json.dumps(r,ensure_ascii=False,sort_keys=True,separators=(",",":"))
            for r in refs if r.get("type")!="input_budget"}


def _ref_digest(refs):
    return hashlib.sha256("\n".join(sorted(_normal_ref_set(refs))).encode()).hexdigest()


def _delivered_draft_refs(draft,manifest,marker):
    try:
        refs=json.loads(draft.source_refs_json or "[]")
        manifest_refs=[r for b in manifest.get("blocks",[]) if b.get("included",not b.get("dropped"))
                       for r in b.get("source_refs",[])]
        if _normal_ref_set(refs)!=_normal_ref_set(manifest_refs):
            raise AppError(409,"AGENT_CONTEXT_STALE","草稿的来源清单已失去一致性，请重新生成。")
        if marker.get("delivered_refs_hash")!=_ref_digest(refs):
            raise AppError(409,"AGENT_CONTEXT_STALE","草稿已用来源的完整性校验失败，请重新生成。")
    except (TypeError,ValueError,AttributeError) as exc:
        raise AppError(422,"AGENT_CONTEXT_SCOPE_INVALID","草稿来源清单无效，请重新生成。") from exc
    return refs


def _verify_authorized_refs(scoped,refs):
    """Server-reconstructed authorised snapshot must support each delivered source."""
    existing=[r for b in scoped.blocks if b.included for r in b.source_refs]
    history=scoped.checks_history
    if history is None:return False
    existing.extend(r for part in history.parts for r in part.refs)
    existing.extend(scoped.required_refs)
    signatures=_normal_ref_set(existing)
    excludes=set(scoped.policy.author_excludes)
    for ref in refs:
        if ref.get("type")=="input_budget":continue
        if excludes.intersection((ref.get("id"),ref.get("node_id"))):return False
        canonical=json.dumps(ref,ensure_ascii=False,sort_keys=True,separators=(",",":"))
        if canonical in signatures:continue
        if all(k in ref for k in ("node_id","start","end","content_hash","revision","source_kind")):
            if not isinstance(ref["start"],int) or not isinstance(ref["end"],int):return False
            supported=any(p.node_id==ref["node_id"] and p.kind==ref["source_kind"]
                and p.revision==ref["revision"] and p.content_hash==ref["content_hash"]
                and p.summary_id==ref.get("summary_id")
                and p.start<=ref["start"]<ref["end"]<=p.end
                for p in history.passages)
            if supported:continue
        return False
    return True


def _checked_draft_scope(context: ToolContext,draft: AgentDraft,node: Node,path: list[Node]):
    manifest=decode_manifest(draft.manifest_json) or {}
    envelope=manifest.get("policy")
    raw=envelope.get("context_policy") if isinstance(envelope,dict) else None
    fields={"project_id","target_node_id","path_ids","scope","included_sources",
            "excluded_sources","author_pins","author_excludes"}
    if not isinstance(raw,dict) or not fields.issubset(raw):
        return None
    stored=ContextPolicy.from_dict(raw)
    live=run_policy(context,node)
    try:
        if stored is None:return None
        stored.validate()
        live.validate()
    except (ValueError,TypeError) as exc:
        raise AppError(422,"AGENT_CONTEXT_SCOPE_INVALID","草稿的来源范围无效，请重新生成。") from exc
    if stored.as_dict()!=live.as_dict():
        raise AppError(409,"AGENT_CONTEXT_STALE","草稿授权范围已变化，请重新生成。")
    previous=fingerprint_from_manifest(draft.manifest_json)
    if not previous:
        return None
    current=context_fingerprint(context.session,context.project,node,path)
    if previous!=current or content_hash(node.content)!=draft.base_content_hash:
        raise AppError(409,"AGENT_CONTEXT_STALE","生成依据已经变化，请基于最新作品状态重新生成草稿。")
    marker=envelope.get("continuation_checks")
    if isinstance(marker,dict):
        if marker.get("draft_hash")!=content_hash(draft.content):
            raise AppError(409,"AGENT_DRAFT_STALE","草稿已经变化，请重新生成并检查。")
        _delivered_draft_refs(draft,manifest,marker)
    return stored,previous,marker


def _validate_run_scope(context):
    # The project fence does not include operational Agent rows. Compare the
    # actual frozen authority of this Run, not its budget/status counters.
    fields=("project_id","target_node_id","user_goal","write_scope_json","authorized_tools_json")
    expected=tuple(getattr(context.run,key) for key in fields)
    current=context.session.execute(select(*(getattr(AgentRun,key) for key in fields))
                                    .where(AgentRun.id==context.run.id)).one_or_none()
    if current is None or tuple(current)!=expected:
        raise AppError(409,"AGENT_CONTEXT_SCOPE_INVALID","本次运行的授权范围已变化，请重新发起。")


def _enhanced_draft_context(context,draft,node,path,*,snapshot_token=None):
    _validate_run_scope(context)
    checked=_checked_draft_scope(context,draft,node,path)
    if checked is None:return None
    policy,_,marker=checked
    # Old/truncated snapshots stay readable; no full external audit fallback.
    if not isinstance(marker,dict) or not marker.get("source_fingerprint"):
        return None
    scoped=build_content_context(session=context.session,project=context.project,node=node,
        active_path=path,mode="generate",instruction=context.run.user_goal,
        reveal_author_request=context.run.user_goal or "",policy=policy,
        handoff_text=run_handoff_text(context),snapshot_token=snapshot_token)
    _validate_run_scope(context)
    current=continuation_flow.source_fingerprint(scoped)
    if current is None:
        return None
    if current!=marker["source_fingerprint"]:
        raise AppError(409,"AGENT_CONTEXT_STALE","历史材料版本已变化，请重新生成并检查。")
    manifest=decode_manifest(draft.manifest_json) or {}
    if not _verify_authorized_refs(scoped,_delivered_draft_refs(draft,manifest,marker)):
        raise AppError(409,"AGENT_CONTEXT_SCOPE_INVALID","草稿含有无法按当前权限核验的来源，请重新生成。")
    return scoped


def generate_content_draft(args: GenerateArgs, context: ToolContext, *, snapshot_token=None) -> dict[str, Any]:
    node = _context_node(context, args.node_id)
    path = _context_path(context, node)
    # 方案 C1/C4：装配前先取本次 Run 固定的策略；pin/exclude 在硬过滤之后
    # 才生效，跨分支范围未授权时不会因子句而放宽。
    policy = run_policy(context, node)
    from app.services.agent_literal_edit import parse_literal_edit
    literal = parse_literal_edit(context.run.user_goal)
    checks_enabled=continuation_flow.enabled()
    if checks_enabled:_validate_run_scope(context)
    elif literal is None:
        _begin_provider_call(context)
    content_context = build_content_context(
        session=context.session,
        project=context.project,
        node=node,
        active_path=path,
        mode="generate",
        instruction=args.instruction or context.run.user_goal,
        direction=context.run.user_goal if args.instruction else None,
        reveal_author_request=context.run.user_goal or "",
        policy=policy,
        handoff_text=run_handoff_text(context),
        **({"snapshot_token":snapshot_token} if checks_enabled else {}),
    )
    fingerprint = context_fingerprint(
        context.session,
        context.project,
        node,
        path,
    )
    def begin_scoped_call():
        _validate_run_scope(context)
        continuation_flow.validate_timeline(context.session,content_context)
        _begin_provider_call(context)
    prompt=fit_context_user(content_context)
    if literal is not None:
        # Author goal alone authorizes the mapping. The assembled scoped
        # context still validates independently required (including model-
        # restated) sources before this branch. Never expose excluded text.
        visibility = writing_visibility(context, node)
        if (node.id != context.run.target_node_id or node.id in policy.author_excludes
                or "required_originals" in policy.author_excludes or not policy.source_allowed("node_revision")
                or policy.path_ids and node.id not in policy.path_ids
                or visibility.restricted(node.content or "") or visibility.restricted(node.title)):
            raise AppError(422, "CONTEXT_REQUIRED_SOURCE_MISSING", "指定原句不在当前可用来源范围内。")
        _validate_run_scope(context)
        validate = getattr(prompt, "validate_for_send", None)
        if validate:
            validate()
        text = literal.apply(node.content or "")
        from app.llm.content_integrity import require_intact
        require_intact(text)
        used_prompt = used_completion = 0
    else:
        generated = content_generation.generate_once(
            project=context.project,
            session=context.session,
            endpoint="agent:generate:content",
            system=content_context.system,
            # 作者指令已由 build_content_context 写入，首稿不再当成重写指令重复追加。
            user=prompt,
            mode="generate",
            author_direction=context.run.user_goal,
            retry_truncated=False,
            run_id=context.run.id,
            step_id=context.current_step_id,
            **({"safe_error_detail":True,"before_provider_call":begin_scoped_call}
               if checks_enabled else {}),
        )
        text = generated.text
        used_prompt = generated.meta.prompt_tokens or 0
        used_completion = generated.meta.completion_tokens or 0
    if checks_enabled:
        _validate_run_scope(context)
        continuation_flow.validate_timeline(context.session,content_context)
    actual_refs = {}
    for block in content_context.blocks:
        if not block.included:
            continue
        for ref in block.source_refs:
            actual_refs[json.dumps(ref,ensure_ascii=False,sort_keys=True)] = ref
    check_marker=None
    if checks_enabled:
        from app.services.continuation_review import inspect_draft
        inspected=inspect_draft(content_context,text)
        diagnostic=(content_context.attempt_budgets[-1] if content_context.attempt_budgets
                    else content_context.selection_diagnostics)
        check_marker=dict(version="continuation-checks:1",draft_hash=content_hash(text),
            source_fingerprint=continuation_flow.source_fingerprint(content_context),
            delivered_refs_hash=_ref_digest(list(actual_refs.values())),
            notes=list(inspected.notes),
            history_partial=bool(inspected.history_partial or diagnostic.get("history_coverage")=="partial"))
    context.run.prompt_tokens += used_prompt
    context.run.completion_tokens += used_completion
    manifest_json = encode_manifest(
        content_context.manifest(),
        fingerprint,
        # 预算、模式与策略一起写进清单，快照回看时才知道「当时按什么规则
        # 裁剪、谁被固定或排除」。
        policy={
            "mode": "generate",
            "removable_budget": content_context.removable_budget,
            "degraded": content_context.degraded,
            "context_policy": policy.as_dict(),
            "author_pins": list(policy.author_pins),
            "author_excludes": list(policy.author_excludes),
            **({"continuation_checks":check_marker} if checks_enabled else {}),
        },
    )
    # A provider can complete several explicit draft tools in one second.
    # Give each new draft a monotonic timestamp even when the wall clock
    # resolution or clock adjustment would otherwise leave an ambiguous tie.
    created_at = datetime.now(timezone.utc)
    prior = context.draft
    if prior is not None:
        previous_time = datetime.fromisoformat(prior.created_at.replace("Z", "+00:00"))
        created_at = max(created_at, previous_time + timedelta(microseconds=1))
    draft = AgentDraft(
        created_at=created_at.isoformat(timespec="microseconds").replace("+00:00", "Z"),
        run_id=context.run.id,
        node_id=node.id,
        content=text,
        base_content_hash=content_hash(node.content),
        manifest_json=manifest_json,
        source_refs_json=json.dumps(list(actual_refs.values()), ensure_ascii=False),
    )
    context.session.add(draft)
    # 快照与草稿同事务落库：草稿一旦存在，就必须有可回看的上下文依据。
    _record_context_snapshot(
        context,
        node,
        fingerprint,
        manifest_json,
        blocks=content_context.blocks,
    )
    context.session.commit()
    return {
        "status": "success",
        "summary": f"已生成草稿 {len(text)} 字；尚未写入正式正文",
        "data": {
            "draft_id": draft.id,
            "node_id": node.id,
            "chars": len(text),
            "content_hash": content_hash(text),
            "manifest": content_context.manifest(),
            **({"continuation_checks":{k:v for k,v in check_marker.items() if k not in {"source_fingerprint","delivered_refs_hash"}}}
               if checks_enabled and check_marker is not None else {}),
        },
        "source_refs": [_ref_node(node)],
        "warnings": [],
        "error": None,
    }


def check_content_draft(args: CheckArgs, context: ToolContext) -> dict[str, Any]:
    draft = _resolve_draft(context, args.draft_id)
    node = context.session.get(Node, draft.node_id)
    if node is None:
        raise AppError(404, "NODE_NOT_FOUND", "草稿目标节点不存在")
    path = _context_path(context, node)
    checks_enabled=continuation_flow.enabled()
    stamp=continuation_flow.input_snapshot(context.session,context.project.id) if checks_enabled else None
    checked = content_review.check_once(
        session=context.session,
        project=context.project,
        node=node,
        active_path=path,
        text=draft.content,
    )
    audit = checked.audit
    extras={}
    conflicts=checked.conflicts
    if checks_enabled:
        from app.services.continuation_review import inspect_draft
        scoped=_enhanced_draft_context(context,draft,node,path,snapshot_token=stamp)
        inspected=inspect_draft(scoped,draft.content)
        visibility=scoped.visibility if scoped is not None else writing_visibility(context,node)
        conflicts=continuation_flow.visible_conflicts(conflicts,visibility,scoped)
        extras=dict(draft_hash=content_hash(draft.content),
            context_fingerprint=context_fingerprint(context.session,context.project,node,path),
            continuation_notes=list(inspected.notes),history_partial=inspected.history_partial)
    errors = [
        {
            "rule_id": item.rule_id,
            "severity": item.severity,
            "excerpt": item.excerpt,
            "detail": item.ledger_entry,
            "suggestion": item.suggestion,
        }
        for item in conflicts
    ]
    if checks_enabled:
        _validate_run_scope(context)
        continuation_flow.verify_input_snapshot(context.session,context.project.id,stamp)
    draft.checks_json = json.dumps(
        {"audit": audit, "conflicts": errors, **extras}, ensure_ascii=False
    )
    context.session.commit()
    return _safe_agent_result(context, {
        "status": "success" if not errors else "needs_input",
        "summary": f"检查发现 {len(errors)} 个阻断冲突、{len(audit.get('issues', []))} 个语言问题",
        "data": {"draft_id": draft.id, "conflicts": errors, "audit": audit, **extras},
        "source_refs": [_ref_node(node)],
        "warnings": [],
        "error": None,
    }, node)


def review_content_draft(args: ReviewArgs, context: ToolContext) -> dict[str, Any]:
    draft = _resolve_draft(context, args.draft_id)
    node = context.session.get(Node, draft.node_id)
    if node is None:
        raise AppError(404, "NODE_NOT_FOUND", "草稿目标节点不存在")
    path = _context_path(context, node)
    checks_enabled=continuation_flow.enabled()
    review_options={}
    if checks_enabled:
        from app.services.continuation_review import inspect_draft
        scoped=_enhanced_draft_context(context,draft,node,path)
        def begin_review():
            _validate_run_scope(context)
            continuation_flow.validate_timeline(context.session,scoped)
            _begin_provider_call(context)
        review_options=dict(checks_enabled=True,checks_context=scoped,
            draft_check=inspect_draft(scoped,draft.content),before_provider_call=begin_review)
    else:
        _begin_provider_call(context)
    reviewed = content_review.review_once(
        session=context.session,
        project=context.project,
        node=node,
        active_path=path,
        text=draft.content,
        mode="generate",
        run_id=context.run.id,
        step_id=context.current_step_id,
        **review_options,
    )
    review = reviewed.review
    if checks_enabled and scoped is not None:
        _validate_run_scope(context)
        continuation_flow.validate_timeline(context.session,scoped)
    draft.review_json = json.dumps(review, ensure_ascii=False)
    context.run.prompt_tokens += reviewed.prompt_tokens or 0
    context.run.completion_tokens += reviewed.completion_tokens or 0
    context.session.commit()
    return _safe_agent_result(context, {
        "status": "success",
        "summary": f"语义评审完成：{review.get('status', 'unknown')}",
        "data": {"draft_id": draft.id, "review": review},
        "source_refs": [_ref_node(node)],
        "warnings": [],
        "error": None,
    }, node)


def revise_content_draft(args: ReviseArgs, context: ToolContext) -> dict[str, Any]:
    current = _resolve_draft(context, args.draft_id)
    # 限制单 Run 自主修订次数；检查与修订分开计入工具次数。
    if current.revision >= 2:
        raise AppError(409, "AGENT_REVISION_LIMIT", "草稿已达到修订次数上限", False)
    stamp=None
    if continuation_flow.enabled():
        node=context.session.get(Node,current.node_id)
        if node is None:raise AppError(404,"NODE_NOT_FOUND","草稿目标节点不存在")
        if _checked_draft_scope(context,current,node,_context_path(context,node)) is None:
            raise AppError(409,"AGENT_CONTEXT_STALE","旧草稿的范围凭证不足，请重新起草。")
        scoped=_enhanced_draft_context(context,current,node,_context_path(context,node))
        if scoped is None:
            raise AppError(409,"AGENT_CONTEXT_STALE","草稿来源无法完整核验，请重新起草。")
        stamp=scoped.input_stamp
    generated = generate_content_draft(
        GenerateArgs(node_id=current.node_id, instruction=args.instruction),
        context,
        **({"snapshot_token":stamp} if stamp is not None else {}),
    )
    old = context.session.get(AgentDraft, generated["data"]["draft_id"])
    if old is not None:
        old.revision = current.revision + 1
        # Generation already persisted this revision's own actual source
        # manifest and matching immutable snapshot. Never replace with prior.
        context.session.commit()
    return {
        **generated,
        "summary": "已按检查结果修订草稿；尚未写入正式正文",
        "data": {**generated["data"], "revision": old.revision if old else 1},
    }


def create_content_proposal(args: ProposalArgs, context: ToolContext) -> dict[str, Any]:
    draft = _resolve_draft(context, args.draft_id)
    if not draft.checks_json:
        raise AppError(
            409,
            "AGENT_CHECK_REQUIRED",
            "建立提案前必须先运行确定性检查",
            False,
        )
    try:
        checks = json.loads(draft.checks_json)
    except ValueError as exc:
        raise AppError(
            422,
            "AGENT_CHECK_INVALID",
            "草稿检查结果损坏，请重新检查",
            False,
        ) from exc
    if not isinstance(checks, dict):
        raise AppError(
            422,
            "AGENT_CHECK_INVALID",
            "草稿检查结果格式不正确，请重新检查",
            False,
        )
    if checks.get("conflicts"):
        raise AppError(
            409,
            "AGENT_PROPOSAL_BLOCKED",
            "确定性冲突尚未清零，不能建立提案",
            False,
        )
    node = context.session.get(Node, draft.node_id)
    if node is None:
        raise AppError(404, "NODE_NOT_FOUND", "草稿目标节点不存在")
    if content_hash(node.content) != draft.base_content_hash:
        raise AppError(409, "AGENT_PROPOSAL_STALE", "正文已变化，草稿已过期", False)
    from app.services.agent_literal_edit import verify_literal_result
    verify_literal_result(context.run.user_goal, node.content or "", draft.content)
    scoped=None
    if continuation_flow.enabled():
        path=_context_path(context,node)
        checked_scope=_checked_draft_scope(context,draft,node,path)
        if (checked_scope is None or checks.get("draft_hash")!=content_hash(draft.content)
                or checks.get("context_fingerprint")!=checked_scope[1]):
            raise AppError(409,"AGENT_CHECK_REQUIRED","当前草稿或来源已变，请重新检查。")
        scoped=_enhanced_draft_context(context,draft,node,path)
        if scoped is None:
            raise AppError(409,"AGENT_CONTEXT_STALE","草稿来源范围无法完整核验，请重新起草并检查。")
    stored_fingerprint = fingerprint_from_manifest(draft.manifest_json)
    if stored_fingerprint:
        path = _context_path(context, node)
        current_fingerprint = context_fingerprint(
            context.session,
            context.project,
            node,
            path,
        )
        if current_fingerprint != stored_fingerprint:
            raise AppError(
                409,
                "AGENT_CONTEXT_STALE",
                "生成依据已经变化，请基于最新作品状态重新生成草稿",
                False,
            )
    if scoped is not None:
        _validate_run_scope(context)
        continuation_flow.validate_timeline(context.session,scoped)
    existing = context.session.scalar(
        select(AgentProposal).where(
            AgentProposal.run_id == context.run.id,
            AgentProposal.status == "proposed",
        )
    )
    if existing is not None:
        return {
            "status": "success",
            "summary": "本运行已有待确认提案",
            "data": {"proposal_id": existing.id, "target_node_id": node.id},
            "source_refs": json.loads(existing.source_refs_json or "[]"),
            "warnings": [],
            "error": None,
        }
    # `base_revision_id` 此前声明了却从未赋值，导致「提案 diff 用哪一版做
    # 基线」只能靠 `base_content_hash` 反查——而 hash 相同的版本可能有多条
    # （作者改回原文再改走），反查到的未必是 Agent 当时看过的那一版。
    #
    # 取当前最新的一条版本，并在 `revision_pins` 登记：`MAX_REVISIONS=10`
    # 的滚动清理会跳过有引用的行，否则几天后这条基线被删，提案 diff 就
    # 没了可比对象（评审 B1 的另一半）。
    base_revision = context.session.scalars(
        select(NodeRevision)
        .where(NodeRevision.node_id == node.id)
        .order_by(NodeRevision.seq.desc(), NodeRevision.created_at.desc())
        .limit(1)
    ).first()
    proposal = AgentProposal(
        run_id=context.run.id,
        project_id=context.project.id,
        target_type="node_content",
        target_id=node.id,
        action="replace_content",
        base_revision_id=base_revision.id if base_revision is not None else None,
        base_content_hash=draft.base_content_hash,
        context_fingerprint=stored_fingerprint
        or hashlib.sha256(
            (draft.manifest_json or "").encode("utf-8")
        ).hexdigest(),
        payload_json=json.dumps(
            {"content": draft.content, "draft_id": draft.id}, ensure_ascii=False
        ),
        summary=args.summary,
        source_refs_json=draft.source_refs_json,
        status="proposed",
        idempotency_key=f"{context.run.id}:{draft.id}",
    )
    context.session.add(proposal)
    context.session.flush()
    if base_revision is not None:
        pin_revision(
            context.session,
            revision_id=base_revision.id,
            node_id=node.id,
            reason="proposal",
            ref_id=proposal.id,
        )
    context.session.commit()
    return {
        "status": "success",
        "summary": "提案已建立，等待作者确认；正式正文尚未改变",
        "data": {"proposal_id": proposal.id, "target_node_id": node.id},
        "source_refs": json.loads(draft.source_refs_json or "[]"),
        "warnings": [],
        "error": None,
    }


def build_registry() -> ToolRegistry:
    return ToolRegistry(
        [
            ToolSpec("get_project_snapshot", "读取目标章节、路径和项目摘要", SnapshotArgs, get_project_snapshot),
            ToolSpec("search_story", "在目标分支按关键词检索正文", SearchArgs, search_story),
            ToolSpec("read_source", "读取目标项目正文片段", ReadArgs, read_source),
            ToolSpec("get_story_state", "读取目标祖先链上的有效事实、关系与未回收伏笔", StateArgs, get_story_state),
            ToolSpec("list_setting_items", "读取当前项目设定卡", SettingArgs, list_setting_items),
            ToolSpec(
                "generate_content_draft",
                "生成一次正文草稿，不写入正式正文",
                GenerateArgs,
                generate_content_draft,
                "draft",
            ),
            ToolSpec("check_content_draft", "运行确定性冲突与语言检查，不重写", CheckArgs, check_content_draft),
            ToolSpec("review_content_draft", "执行一次语义评审，不重写", ReviewArgs, review_content_draft),
            ToolSpec(
                "revise_content_draft",
                "针对当前草稿执行一次修订，不自动复检",
                ReviseArgs,
                revise_content_draft,
                "draft",
            ),
            ToolSpec(
                "create_content_proposal",
                "把草稿和依据建立为待确认提案",
                ProposalArgs,
                create_content_proposal,
                "content_proposal",
            ),
        ]
    )

