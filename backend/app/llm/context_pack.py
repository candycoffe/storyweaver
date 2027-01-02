"""ContextPack 装配（设计说明 12.4；方案 §4.3 统一上下文契约）。

优先级与压缩顺序：

- P0：意图/方向/禁令、当前节点、有效事实、关系（永不压缩）；
- P1：文风合同、未回收伏笔与转折（最后丢弃）；
- P2：按需选取前文、有效章节摘要与远章证据，旧版保留前 3 章全文；
- P3：参考资料、未命中设定卡等生成设置（可删，最后丢）。

默认约束可裁剪额度为 20000 字、真实完整输入软上限 30000 字；
作者明确要求、当前节点与必要原稿保留；有效事实与关系按任务相关性筛选，
起草可读取早期证据与节拍，润色以原文和语感为主。
每次装配输出 `context_manifest`；块结构统一由
`app.llm.context_manifest.ContextBlock` 提供（含 reason / hash / tokens），
正文生成与 Agent 草稿共用同一套序列化，不再各自维护一份清单。
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable
import hashlib
import weakref
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.llm import continuation_checks as completeness
from app.llm.continuation_identity import IdentityNames
from app.llm.context import build_content_prompt
from app.llm.context_budget import Fit, Summary, _adjacent_text, select_fit, summary_text
from app.llm.context_selection import rank_evidence
from app.llm.continuation_visibility import Visibility, protected_relation, reveal_allowed
from app.llm.context_manifest import (
    KIND_CANON,
    KIND_CHAPTER_TEXT,
    KIND_SUMMARY,
    KIND_INTENT,
    KIND_LEDGER,
    KIND_OUTLINE,
    KIND_OVERLAY,
    KIND_HANDOFF,
    KIND_SETTINGS,
    KIND_STYLE,
    KIND_TARGET,
    REASON_AUTHOR_EXCLUDE,
    REASON_BUDGET,
    REASON_TRUNCATED,
    REASON_OUT_OF_SCOPE,
    REASON_EMPTY,
    REASON_INCLUDED,
    ContextBlock,
    ContextPolicy,
    apply_policy,
    content_hash,
    estimate_tokens,
    path_id_of,
)
from app.llm.length_target import chapter_baseline, target_range
from app.llm.generation_settings import (
    MAX_REFERENCE_CHARS,
    REFERENCE_HEADER,
    render_author_constraints,
    render_generation_settings,
    resolve_generation_settings,
)
from app.llm.outline import render_outline_context
from app.llm.style_contract import render_path_facts, render_story_facts
from app.models import (
    BeatCard,
    CharacterRelation,
    NarrativeEvent,
    NarrativeFact,
    Node,
    NodeSummary,
    Project,
)
from app.schemas import GenerationSettings, load_json, load_json_value
from app.services import ledger, outline
from app.services.ledger_patch import LedgerOverlay

__all__ = [
    "ADJACENT_CHAPTERS",
    "ContentContext",
    "ContextBlock",
    "build_content_context",
    "fit_context_user",
    "render_adjacent_block",
    "render_adjacent_chapters",
    "render_event_block",
    "render_fact_block",
    "render_relation_block",
]

ADJACENT_CHAPTERS = 3


@dataclass
class ContentContext:
    """最终 prompt + 块清单 + 是否降级。"""

    system: str
    user: str
    blocks: list[ContextBlock] = field(default_factory=list)
    degraded: bool = False
    # 预算只统计可删内容；这些字段供重写轮次重新裁剪并更新 manifest。
    adjacent_chapters: list[str] = field(default_factory=list)
    settings_text: str = ""
    removable_budget: int = 20000
    fit_budget: Callable[[int, str], Fit] | None = field(default=None, repr=False)
    rebuild_user: Callable[[Fit, bool], str] | None = field(default=None, repr=False)
    # 装配时固定的路径标识与目标节点；快照据此判断"同一条分支"。
    path_id: str | None = None
    target_node_id: str | None = None
    # 本次装配实际使用的策略；None 表示走旧调用路径（无来源硬过滤）。
    policy: ContextPolicy | None = None
    # 章节状态摘要（方案 C2）：早期章节的导航文本，可被预算与策略丢弃。
    chapter_summaries_text: str = ""
    # 策略判定：块 id → 是否允许进 prompt。user 与 manifest 都以此为准，
    # 两处各写一套就会出现「清单说排除、prompt 里还有」。
    policy_allowed: dict[str, bool] = field(default_factory=dict)
    # 作者固定的块 id：预算裁剪时让路（但仍受来源硬过滤约束）。
    pinned: set[str] = field(default_factory=set)
    # 本次生成的目标字数区间（按前几章中位数算出来；没有前文时是档位默认值）。
    length_target: tuple[int, int] | None = None
    visibility: Visibility = field(default_factory=Visibility)
    total_limit: int = 30000
    strategy: str = "legacy"
    selection_diagnostics: dict[str, Any] = field(default_factory=dict)
    attempt_budgets: list[dict[str, Any]] = field(default_factory=list)
    required_originals: tuple[str, ...] = ()
    required_rendered: str = ""
    required_refs: tuple[dict,...] = ()
    source_stamp: tuple = field(default=(), repr=False)
    legacy_factory: Callable[[], ContentContext] | None = field(default=None, repr=False)
    last_delivered: dict | None = field(default=None, repr=False)
    checks_history: completeness.HistorySnapshot | None = field(default=None, repr=False)
    checks_plan: Callable | None = field(default=None, repr=False)
    checks_rewrite_evidence: tuple = field(default=(), repr=False)
    input_stamp: str | None = field(default=None, repr=False)
    validate_inputs: Callable[[], None] | None = field(default=None, repr=False)

    @property
    def total_chars(self) -> int:
        return len(self.system) + len(self.user)

    @property
    def total_estimated_tokens(self) -> int:
        # 清单块可能带重复标签；以真实 system + user 输入估算更准确。
        return estimate_tokens(self.system) + estimate_tokens(self.user)

    def manifest(self) -> list[dict[str, Any]]:
        rows = [block.as_dict() for block in self.blocks]
        if self.attempt_budgets:
            target = next((r for r in rows if r.get("id") == "current_node"), None)
            if target is not None:
                target["source_refs"] = list(target.get("source_refs", [])) + self.attempt_budgets
        return rows

    def block(self, block_id: str) -> ContextBlock | None:
        return next((item for item in self.blocks if item.id == block_id), None)


def _node_label(path: list[Node], node_id: str | None) -> str:
    if not node_id:
        return "此前"
    for index, node in enumerate(path, start=1):
        if node.id == node_id:
            return f"节点{index}"
    return "此前"


def _node_labels(path: list[Node]) -> dict[str, str]:
    """一次建好「节点 id → 节点N」映射，避免每条台账/伏笔都线性扫整条路径。"""
    return {node.id: f"节点{index}" for index, node in enumerate(path, start=1)}


def ambiguous_fact_names(facts: list[NarrativeFact]) -> set[str]:
    identities = defaultdict(set)
    for fact in facts:
        identities[fact.subject_name].add(getattr(fact, "subject_id", None))
    return {name for name, ids in identities.items() if len(ids) > 1}


def _fact_line(fact: NarrativeFact, path: list[Node], ambiguous_names: set[str],
               labels: dict[str, str] | None = None) -> str:
    starts = (
        labels.get(fact.valid_from_node, "此前")
        if labels is not None
        else _node_label(path, fact.valid_from_node)
    )
    confidence = "（推断）" if fact.confidence == "inferred" else ""
    name = fact.subject_name
    if name in ambiguous_names:
        subject_id = getattr(fact, "subject_id", None)
        identity = hashlib.sha256(str(subject_id).encode()).hexdigest()[:10] if subject_id else "身份未核"
        name += f"〔同名个体#{identity}；不可仅凭同名或代词合并〕"
    return (
        f"- {name}｜{fact.predicate}：{fact.value}"
        f"（自{starts}{confidence}）"
    )


def render_fact_block(facts: list[NarrativeFact], path: list[Node], *, include_evidence: bool = True,
                      visibility: Visibility | None = None, ambiguous_names: set[str] | None = None,
                      labels: dict[str, str] | None = None) -> str:
    if not facts:
        return ""
    lines = ["【叙事台账·事实｜当前节点有效】"]
    ambiguous_names = ambiguous_fact_names(facts) if ambiguous_names is None else ambiguous_names
    if labels is None:
        labels = _node_labels(path)
    for fact in facts:
        lines.append(_fact_line(fact, path, ambiguous_names, labels))
        # 证据原文：事实的 value 是压缩摘要，模型照抄摘要就会失真
        # （「积木被组成了帆船的样子」压成「组成巨大的帆船」，模型就会写成
        # 一艘真帆船）。附上原文让模型有据可依。
        if include_evidence and fact.evidence:
            evidence = visibility.safe(fact.evidence) if visibility is not None else fact.evidence
            lines.append(f"  原文证据：{evidence[:120]}")
    return "\n".join(lines)


def _known_line(relation: CharacterRelation) -> str:
    known = load_json(relation.known_by_json) or {}
    if not known:
        return ""
    def scope(value):
        if value is True or value in ("known", "知情", "知道"): return "知"
        if value is False or value in (None, "unknown", "不知", "不知情"): return "不知"
        return "仅部分知情，不可据此断定真相"
    parts = [f"{name}{scope(value)}" for name, value in known.items()]
    if any(str(name) in ("读者","reader") for name in known):
        parts.append("读者知情不代表角色可以据此行动")
    return "｜知情：" + "、".join(parts)


def _string_list(raw: str | None) -> list[str]:
    value = load_json_value(raw)
    if not isinstance(value, list):
        return []
    return [str(item) for item in value if str(item).strip()]


def _is_reveal_context(
    relation: CharacterRelation,
    events: list[NarrativeEvent],
    node: Node,
) -> bool:
    return reveal_allowed(relation, events, node)


def render_relation_block(
    relations: list[CharacterRelation],
    path: list[Node],
    *,
    events: list[NarrativeEvent] | None = None,
    node: Node | None = None,
    author_request: str = "",
    visibility: Visibility | None = None,
) -> str:
    """秘密必须经过同一轮揭示授权；知情状态独立于演戏标志。"""
    if not relations:
        return ""
    visibility = visibility or Visibility.for_scene(relations, events or [], node, author_request)
    lines = ["【叙事台账·关系｜当前节点有效】"]
    for relation in relations:
        parts = [f"- {relation.a_name} → {relation.b_name}"]
        if relation.surface:
            parts.append(f"表面：{relation.surface}")
        reveal = visibility.can_reveal(relation)
        protected = protected_relation(relation)
        if protected and not reveal:
            line = "｜".join(parts)
            line += _known_line(relation)
            line += ("｜演戏中：是（真实关系已隐藏；禁止提前暴露）" if relation.facade
                     else "｜真实关系已隐藏；禁止提前暴露")
            lines.append(line)
            continue
        if relation.true_relation:
            parts.append(f"真实：{relation.true_relation}")
        line = "｜".join(parts) + _known_line(relation)
        if protected and reveal:
            line += "｜本章为揭示场景：可以揭穿；写清证据与人物反应"
        lines.append(line)
    return "\n".join(lines)


def render_event_block(
    events: list[NarrativeEvent],
    path: list[Node],
    *,
    node: Node | None = None,
    visibility: Visibility | None = None,
    labels: dict[str, str] | None = None,
    indexes: dict[str, int] | None = None,
) -> str:
    """伏笔软提醒：到计划回收节点时提示「本章可考虑回收」，不硬性要求。"""
    if not events:
        return ""
    lines = ["【未回收伏笔与转折｜写前软提醒】"]
    if indexes is None:
        indexes = {item.id: index for index, item in enumerate(path)}
    if labels is None:
        labels = {node_id: f"节点{index + 1}" for node_id, index in indexes.items()}
    current_index = (
        indexes.get(node.id, len(path) - 1)
        if node is not None
        else len(path) - 1
    )
    for event in events:
        keywords = _string_list(event.keywords_json)
        keyword_text = "、".join(keywords) or "（无关键词）"
        detail = (
            f"- [{event.kind}/{event.state}] {event.description}"
            f"｜关键词：{keyword_text}"
        )
        if event.planted_node:
            detail += f"｜埋设：{labels.get(event.planted_node, '此前')}"
        if event.planned_reveal_node:
            detail += (
                f"｜计划回收：{labels.get(event.planned_reveal_node, '此前')}"
            )
            planned_index = indexes.get(event.planned_reveal_node)
            due = (
                event.planned_reveal_node == (node.id if node else None)
                or (
                    planned_index is not None
                    and planned_index <= current_index
                    and event.state != "recovered"
                )
            )
            if due:
                detail += "｜本章可考虑回收"
        if event.review_count:
            detail += f"｜已评估未回收 {event.review_count} 次"
            if event.defer_reason:
                reason = visibility.safe(event.defer_reason) if visibility is not None else event.defer_reason
                detail += f"（{reason[:60]}）"
        lines.append(detail)
    return "\n".join(lines)




def select_ledger_evidence(
    facts: list[NarrativeFact], relations: list[CharacterRelation], events: list[NarrativeEvent],
    path: list[Node], node: Node, *, hints: str, pinned: set[str] | None = None,
    budget: int = 8000,
) -> tuple[list[NarrativeFact], list[CharacterRelation], list[NarrativeEvent]]:
    """同一分支内优先选择与本章相关、当前有效、临近回收的台账条目；原库不改。"""
    pinned = pinned or set()
    ft = lambda items: render_fact_block(items, path)
    rt = lambda items: render_relation_block(items, path, events=events, node=node)
    et = lambda items: render_event_block(items, path, node=node)
    groups = [
        ("ledger_facts", facts, ft, 0.60, lambda item: int(item.subject_name in hints)),
        ("ledger_relations", relations, rt, 0.22, lambda item: int(item.a_name in hints or item.b_name in hints)),
        ("open_events", events, et, 0.18, lambda item: 2 * int(item.planned_reveal_node == node.id)
         + int(any(term in hints for term in _string_list(item.keywords_json) if len(term) >= 2))),
    ]
    # 未使用的类别额度可以让给其他类别；保留作者明确固定的块。
    used = 0
    result = []
    for name, rows, render, share, priority in groups:
        maximum = int(budget * share)
        if name in pinned:
            chosen=rows
        else:
            locked=[row for row in rows if row.id in pinned]
            optional=[row for row in rows if row.id not in pinned]
            selected=rank_evidence(optional,render,hints,max(0,maximum-len(render(locked))),priority)
            ids={row.id for row in [*locked,*selected]}
            chosen=[row for row in rows if row.id in ids]
        used += len(render(chosen))
        result.append(chosen)
    spare = max(0, budget - used)
    for i, (name, rows, render, share, priority) in enumerate(groups):
        if spare <= 0 or name in pinned or len(result[i]) == len(rows):
            continue
        old = len(render(result[i]))
        locked=[row for row in rows if row.id in pinned]
        optional=[row for row in rows if row.id not in pinned]
        selected=rank_evidence(optional,render,hints,max(0,old+spare-len(render(locked))),priority)
        ids={row.id for row in [*locked,*selected]}
        result[i]=[row for row in rows if row.id in ids]
        spare -= max(0, len(render(result[i])) - old)
    return tuple(result)


def _reference_material(base: str, nodes: list[Node], sent: list[dict]) -> tuple[str, list[dict]]:
    """只拼入尚未发送的参考区间，引用清单和文字由相同的区间生成。"""
    lines, refs = [], []
    for source in nodes:
        raw = source.content or ""
        if not raw.strip():
            lines.append(f"- {source.title}｜{(source.summary or '').strip()[:MAX_REFERENCE_CHARS] or '（无摘要）'}")
            refs.append({"type": "node", "node_id": source.id, "field": "summary"})
            continue
        start = len(raw) - len(raw.lstrip())
        end = min(len(raw.rstrip()), start + MAX_REFERENCE_CHARS)
        # 只保留未覆盖的原文，不拼接两个不连续的区间。
        ranges = [(start, end)]
        for ref in sent:
            if ref["node_id"] != source.id:
                continue
            ranges = [(a, b) for left, right in ranges
                      for a, b in ((left, min(right, ref["start"])),
                                   (max(left, ref["end"]), right)) if a < b]
        for a, b in ranges:
            if not raw[a:b].strip():
                continue
            lines.append(f"- {source.title}｜{raw[a:b]}")
            refs.append({"type": "node", "node_id": source.id, "title": source.title,
                         "source_kind": "node", "start": a, "end": b,
                         "revision": str(source.content_generation), "content_hash": content_hash(raw)})
    if not lines:
        return base, []
    text = (base or REFERENCE_HEADER) + "\n参考故事节点：\n" + "\n".join(lines)
    return text, refs


def get_related_memory(
    session: Session, project: Project, path: list[Node], node: Node, *, hints: str,
    facts: list[NarrativeFact], events: list[NarrativeEvent], policy: ContextPolicy | None,
    recent_ids: set[str] | None = None,
    visibility: Visibility | None = None,
    filtered_sources: list[dict] | None = None,
) -> tuple[str, list[dict[str, Any]]]:
    """复用正文检索，仅查前三章之外的早期正文；词项来自本章实体/伏笔。"""
    import re
    from app.services.retrieval import search_paths
    previous = [item for item in path if item.id != node.id and (item.content or "").strip()]
    older = ([item for item in previous if item.id not in recent_ids] if recent_ids is not None
             else previous[:-ADJACENT_CHAPTERS])
    if visibility is not None:
        safe_older = []
        for item in older:
            if visibility.restricted(item.title) or visibility.restricted(item.content):
                if filtered_sources is not None:
                    filtered_sources.append({"node_id":item.id,"source_kind":"node","reason":"restricted_visibility"})
                continue
            safe_older.append(item)
        older = safe_older
    if not older or not hints:
        return "", []
    from app.models import SettingItem
    from app.services.setting_derive import extract_aliases
    items = session.scalars(select(SettingItem).where(SettingItem.project_id == project.id)).all()
    aliases = {item.name: extract_aliases(item) for item in items if item.name}
    named = [row.subject_name for row in facts]
    named.extend(name for name in aliases if name in hints)
    named.extend(alias for values in aliases.values() for alias in values if alias in hints)
    named += [term for event in events for term in _string_list(event.keywords_json)]
    named += re.findall(r"[「《“]([^」》”]{2,20})[」》”]", hints)
    terms = sorted({term for term in named if 2 <= len(term) <= 24 and term in hints}, key=lambda term: (-len(term), term))[:4]
    lines = []
    refs = []
    seen = set()
    older_by_id={n.id:n for n in older}
    for term in terms:
        hits = search_paths(
            session, project_id=project.id, path_ids=[item.id for item in older],
            query=term, limit=2, policy=policy, include_revisions=False, aliases=aliases,
            context_node_id=node.id,
        )
        for hit in hits.matches:
            if hit.node_id in seen or not hit.excerpt.strip():
                continue
            seen.add(hit.node_id)
            source=older_by_id[hit.node_id]
            lines.append(f"- 「{hit.title}」{hit.excerpt}")
            refs.append({"type": "node", "node_id": hit.node_id, "title": hit.title,
                "start": hit.start, "end": hit.end, "content_hash": hit.content_hash,
                "source_kind":"node","revision":str(source.content_generation),
                "source_length":len(source.content),"partial":hit.start!=0 or hit.end!=len(source.content)})
            if len(lines) == 4:
                break
        if len(lines) == 4:
            break
    return ("【相关早期正文证据｜只承接，不复述】\n" + "\n".join(lines), refs) if lines else ("", [])


def render_adjacent_chapters(
    active_path: list[Node], node: Node
) -> tuple[list[str], str | None]:
    """P2：返回当前节点之前最近 3 章的章节文本（旧→新）与 revision。"""
    index = next(
        (i for i, item in enumerate(active_path) if item.id == node.id),
        len(active_path),
    )
    prior = [
        item
        for item in active_path[:index]
        if (item.content or "").strip()
    ][-ADJACENT_CHAPTERS:]
    if not prior:
        return [], None
    sections = [f"{item.title}\n{item.content.strip()}" for item in prior]
    return sections, prior[-1].updated_at


def render_adjacent_sources(active_path: list[Node], node: Node) -> list[Node]:
    """与 `render_adjacent_chapters` 同一取数口径，返回源节点（供 source_refs）。"""
    index = next(
        (i for i, item in enumerate(active_path) if item.id == node.id),
        len(active_path),
    )
    return [
        item for item in active_path[:index] if (item.content or "").strip()
    ][-ADJACENT_CHAPTERS:]


def render_adjacent_block(
    active_path: list[Node], node: Node
) -> tuple[str, str | None]:
    """P2：当前节点之前的最近 3 章全文。返回 (text, revision)。"""
    chapters, revision = render_adjacent_chapters(active_path, node)
    return _adjacent_text(chapters, len(chapters)), revision


# 装配里可被策略控制的部件：块 id → 具体来源类型。
# 新增块时必须同时加进这张表，否则策略对它无效（清单会被标成「已注入」，
# prompt 里却还在——正是 C1 要消灭的那类漂移）。
_POLICY_PARTS: tuple[tuple[str, str], ...] = (
    ("story_facts", "project"),
    ("path_facts", "node_path"),
    ("author_constraints", "generation_settings"),
    ("author_preferences", "generation_settings"),
    ("ledger_facts", "narrative_fact"),
    ("ledger_relations", "character_relation"),
    ("open_events", "narrative_event"),
    ("ledger_overlay", "ledger_patch"),
    ("outline", "outline_item"),
    ("beat_cards", "beat_card"),
    ("related_memory", "node_revision"),
    ("chapter_summaries", "summary"),
    ("conversation_handoff", "conversation_handoff"),
    ("character_cards", "setting_item"),
    ("style_contract", "project"),
    ("current_node", "node"),
    ("intent", "request"),
    ("adjacent_chapters", "node_revision"),
    ("required_originals", "node_revision"),
    ("generation_settings", "generation_settings"),
)


_UNFILTERABLE_PARTS: frozenset[str] = frozenset({"current_node", "intent"})


def _alias_map(session,project,excluded=(),*,identity_visibility=None):
    from app.models import SettingItem
    from app.services.setting_derive import extract_aliases
    rows=session.scalars(select(SettingItem).where(SettingItem.project_id==project.id)).all()
    if identity_visibility is not None:
        return IdentityNames((r.id,r.name,tuple(a for a in extract_aliases(r) if not identity_visibility.restricted(a)))
                             for r in rows if r.name and r.id not in excluded
                             and not identity_visibility.restricted(r.name))
    return {r.name:tuple(extract_aliases(r)) for r in rows if r.name and r.id not in excluded}


def _augment_alias_hints(session:Session,project:Project,hints:str, rows=None)->str:
    """只用于检索/排序提示，不是额外故事事实；多角色共用别名时拒绝猜测归属。"""
    rows = _alias_map(session, project) if rows is None else rows
    if isinstance(rows,IdentityNames):
        names=rows.added_labels(hints)
        return hints+" "+" ".join(sorted(names)) if names else hints
    aliases:dict[str,set[str]]={}
    for name, values in rows.items():
        for alias in values:
            if len(alias)>=2: aliases.setdefault(alias,set()).add(name)
    matched=[next(iter(names)) for alias,names in aliases.items() if len(names)==1 and alias in hints]
    return hints+" "+" ".join(sorted(set(matched))) if matched else hints


def render_character_cards(
    session: Session, project: Project, node: Node, *, hints: str | None = None, fallback: bool = True, excluded_ids=(),
    identities=None,
) -> tuple[str, list[dict[str, Any]]]:
    """P0：与本节点相关的人物设定（角色/描述/性格）。

    为什么必须有这一块：盲评里「人物很一般」的原因是**正文 prompt 里
    根本没有人物设定**——设定卡只在分镜侧用（llm/context.py 的 _setting_row）。
    人物塑造只能靠文风合同（常为空）、台账关系和一句话节点，于是评分者
    扣 R2 是必然的：模型没有依据。

    只取人物卡（场景/道具属于分镜层，进正文会变成第三份不同步的设定），
    且只取与本节点有关的：正文里出现过的人 + 目标节点的当事人。
    """
    from app.models import SettingItem

    rows = session.scalars(
        select(SettingItem).where(
            SettingItem.project_id == project.id,
            SettingItem.type == "character",
        )
    ).all()
    rows=[r for r in rows if r.id not in excluded_ids]
    if not rows:
        return "", []

    text_hints = hints if hints is not None else _augment_alias_hints(session,project," ".join(
        [node.title or "", node.summary or "", node.core or "", node.content or ""]
    ))
    if identities is not None:
        matched=identities.ids_in_text(text_hints)
        relevant=[item for item in rows if item.id in matched]
        # A shared spelling is not permission to guess either card.
        if identities.has_mentions(text_hints):fallback=False
    else:
        relevant = [item for item in rows if item.name and item.name in text_hints]
    # 目标节点没点名任何人时，给全部人物卡（通常只有一两个主角）。
    chosen = relevant or (sorted(rows,key=lambda row:(row.created_at,row.id))[:3] if fallback else [])
    if not chosen:
        return "", []

    lines = ["【人物设定】"]
    refs: list[dict[str, Any]] = []
    for item in chosen:
        detail = " ".join(
            part
            for part in (item.role or "", item.description or "")
            if str(part).strip()
        )
        if not detail:
            continue
        lines.append(f"- {item.name}：{detail}")
        refs.append({"type": "setting_item", "name": item.name, "id":item.id})
    if len(lines) == 1:
        return "", []
    return "\n".join(lines), refs


def _policy_allowed(policy: ContextPolicy | None) -> dict[str, bool]:
    """把策略翻译成「哪些部件允许进 prompt」。

    规则与 apply_policy 一致：来源硬过滤 → 作者排除（排除优先于固定）。
    pin 不在这里处理——它只能覆盖预算不足，绕不过来源过滤。
    """
    if policy is None:
        return {block_id: True for block_id, _ in _POLICY_PARTS}
    excludes = set(policy.author_excludes)
    allowed: dict[str, bool] = {}
    for block_id, source_type in _POLICY_PARTS:
        if block_id in _UNFILTERABLE_PARTS:
            # P0 任务块：目标节点与本次意图就是请求本身，排除它们等于让模型
            # 不知道自己该写什么。策略控制的是「读什么材料」，不是「写什么」。
            allowed[block_id] = True
            continue
        allowed[block_id] = (
            policy.source_allowed(source_type) and block_id not in excludes
        )
    return allowed


def _chapter_summaries(
    session: Session, active_path: list[Node], node: Node, *, recent_ids: set[str] | None = None,
) -> list[Summary]:
    """P2：更早章节（前 3 章全文之外）的状态摘要（方案 C2）。

    只取 active 且 hash 与当前正文一致的摘要：stale 摘要对应的是旧版正文，
    宁可这一章没有摘要，也不能让模型拿旧信息写新章节。

    不 import app.services.summaries：ledger_sync 已经 import 本模块，
    再反向 import 会在模块加载期成环；这里直接查表，代价只是一段 select。
    """
    index = next(
        (i for i, item in enumerate(active_path) if item.id == node.id),
        len(active_path),
    )
    prior = [
        item for item in active_path[:index] if (item.content or "").strip()
    ]
    older = ([item for item in prior if item.id not in recent_ids] if recent_ids is not None
             else prior[:-ADJACENT_CHAPTERS])
    if not older:
        return []
    rows = session.scalars(
        select(NodeSummary)
        .where(
            NodeSummary.node_id.in_([item.id for item in older]),
            NodeSummary.status == "active",
        )
        .order_by(NodeSummary.created_at.desc(), NodeSummary.id.desc())
    ).all()
    latest: dict[str, NodeSummary] = {}
    for row in rows:
        latest.setdefault(row.node_id, row)
    result: list[Summary] = []
    for item in older:
        row = latest.get(item.id)
        if row is None:
            continue
        if row.source_hash != content_hash(item.content) or row.content_generation != item.content_generation:
            # 双保险：状态是 active 但 hash 对不上（并发保存留下的窗口）。
            continue
        text = (row.summary or "").strip()
        if not text:
            continue
        result.append(Summary(
            text=f"「{item.title}」{text}",
            ref={"type": "node", "node_id": item.id, "title": item.title, "summary": True,
                 "source_kind":"summary","summary_id":row.id,"source_hash":row.source_hash,
                 "revision":str(item.content_generation), "start":0,"end":len(text)},
        ))
    return result


def _assemble_context(
    strategy: str = "legacy",
    *,
    checks_enabled: bool = False,
    session: Session,
    project: Project,
    node: Node,
    active_path: list[Node],
    mode: str,
    instruction: str | None = None,
    direction: str | None = None,
    relaxed_rule_ids: list[str] | None = None,
    settings: GenerationSettings | None = None,
    budget_chars: int | None = None,
    overlay: LedgerOverlay | None = None,
    excluded_block_ids: list[str] | None = None,
    policy: ContextPolicy | None = None,
    handoff_text: str | None = None,
    use_author_preferences: bool = False,
    reveal_author_request: str | None = None,
    ledger_inputs: Any | None = None,
) -> ContentContext:
    """装配正文生成的 P0–P3 上下文；超过预算时按优先级降级。

    `overlay` 是方向补丁的一次性台账基线；传入时事实/关系/事件按补丁版本
    注入，并额外生成 `temporary=true` 的补丁块；不传时行为与旧版一致。

    `policy` 是本次 Run 的上下文策略（方案 §4.3 / §9.2）：先按来源硬过滤，
    再应用作者 pin/exclude，pin 不能把越界来源拉回来。不传时按
    `excluded_block_ids` 构造一个只排除、不越界的默认策略，保持旧调用点
    语义不变。
    """
    budget = get_settings().context_budget_chars if budget_chars is None else max(0, budget_chars)
    from app.path_service import compute_path_to_node
    from app.errors import AppError
    active_path = compute_path_to_node(session, project, node)
    if policy is not None and (policy.project_id != project.id or (policy.target_node_id and policy.target_node_id != node.id)):
        raise AppError(422, "CONTEXT_SCOPE_MISMATCH", "本次策略和目标章节不符")
    timeline = list(active_path)
    allowed = _policy_allowed(policy)
    # 起草需要推进情节；润色的任务是修语言，不能被未来大纲/伏笔带偏。
    task_excluded = {"path_facts", "outline", "beat_cards", "related_memory", "chapter_summaries", "open_events"} if mode == "polish" else set()
    for part in task_excluded:
        allowed[part] = False
    excludes = set(policy.author_excludes if policy else excluded_block_ids or [])
    for key in excludes - _UNFILTERABLE_PARTS:
        allowed[key] = False
    if project.id in excludes:
        allowed["story_facts"] = allowed["style_contract"] = False
    if node.id in excludes:
        allowed["path_facts"] = False
    # 排除可选参考不等于撤回作者已经明确的内容边界。
    allowed_ids = {item.id for item in active_path if item.id != node.id} - excludes
    if policy is not None and policy.path_ids:
        allowed_ids.intersection_update(policy.path_ids)
    active_path = [item for item in active_path if item.id in allowed_ids or item.id == node.id]
    resolved_settings = resolve_generation_settings(project, settings)
    valid_facts, valid_relations, open_events = ledger.collect_valid(
        session, project.id, timeline, node.id, phase="before",
        inputs=ledger_inputs, scope_resolved=True,
    )
    if overlay is not None:
        valid_facts = overlay.apply_facts(valid_facts)
        valid_relations = overlay.apply_relations(valid_relations)
        open_events = overlay.apply_events(open_events)
    author_request = ("\n".join(filter(None, (direction, instruction)))
                      if reveal_author_request is None else reveal_author_request)
    all_relations = tuple(valid_relations)
    # 到期/替代按完整祖先链计算，再过滤材料；排除新版不使旧值复活。
    def authorized(row):
        origins = {getattr(row, name, None) for name in ("_resolved_scope","valid_from_node","planted_node")} - {None}
        return row.id not in excludes and origins <= (allowed_ids | {node.id})
    valid_facts = [row for row in valid_facts if authorized(row)]
    story_scoped_facts = list(valid_facts)
    valid_relations = [row for row in valid_relations if authorized(row)]
    open_events = [row for row in open_events if authorized(row)]
    # 重写时选材器也可能出错。按需重建旧版前后比较同一批已授权来源，
    # 避免跨轮改稿、授权变化或台账修改混进此次回退。
    source_stamp = (
        tuple((n.id, n.content_generation, n.updated_at) for n in timeline),
        frozenset(allowed_ids),
        tuple(tuple((r.id, getattr(r, "_resolved_seq", None)) for r in rows)
              for rows in (valid_facts, valid_relations, open_events)),
    )
    visibility = Visibility.for_scene(
        all_relations, open_events if allowed["open_events"] else [], node, author_request,
        constraints=render_author_constraints(resolved_settings), allow_reveal=mode != "polish",
        eligible_ids=(row.id for row in valid_relations) if allowed["ledger_relations"] else (),
    )
    hint_fields = tuple(filter(None, [node.title, node.summary, node.core,
                                      node.content if mode == "polish" else "", direction, instruction]))
    hints = " ".join(hint_fields)
    if checks_enabled:
        hints=visibility.safe(hints).replace("〔本章不得揭示的信息已略去〕","")
        alias_map=_alias_map(session,project,excludes,identity_visibility=visibility) if allowed["character_cards"] else IdentityNames()
    else:
        alias_map=_alias_map(session,project,excludes) if allowed["character_cards"] else {}
    hints = _augment_alias_hints(session,project,hints,alias_map)
    def named(name,text):
        return bool(name and (alias_map.match(name,text) if checks_enabled else name in text))
    pinned = set(policy.author_pins if policy else [])
    original_counts = {"ledger_facts": len(valid_facts), "ledger_relations": len(valid_relations), "open_events": len(open_events)}
    if mode == "polish":
        # 只保留原稿提及的人、物、关系；其他事实留给确定性审稿，不塞回语言润色。
        if "ledger_facts" not in pinned:
            valid_facts = [item for item in valid_facts if item.subject_name and item.subject_name in hints]
        if "ledger_relations" not in pinned:
            valid_relations = [item for item in valid_relations if item.a_name in hints or item.b_name in hints]
    ambiguous_names = ambiguous_fact_names(valid_facts)
    from app.services.consistency_audit import DEATH_PREDICATES, DEATH_WORDS

    def constraint_subject(row):
        is_limit = (row.predicate in DEATH_PREDICATES and any(term in row.value for term in DEATH_WORDS)) or any(term in row.predicate.lower() for term in
            ("limitation","constraint","injury","health","ability","限制","禁忌","健康","伤势","能力")) or any(term in row.value for term in
            ("不能","不得","禁止","骨折","受伤","失明","失去意识"))
        return row.subject_name if is_limit and row.subject_name else ""
    newest=next((n for n in reversed(timeline[:-1]) if n.content),None)
    authorized_scene=(newest.content[-1800:] if newest and newest.id in allowed_ids and allowed["adjacent_chapters"]
                      and not visibility.restricted(newest.content) else "")
    if strategy != "candidate":
        mandatory_ids={row.id for row in valid_facts if (name := constraint_subject(row)) and (name in hints or name in authorized_scene)}
        mandatory_ids.update(row.id for row in valid_relations if visibility.can_reveal(row))
        valid_facts, valid_relations, open_events = select_ledger_evidence(
            valid_facts, valid_relations, open_events, active_path, node,
            hints=hints, pinned=pinned|mandatory_ids, budget=1800 if mode == "polish" else 8000,
        )
    fact_text = render_fact_block(valid_facts, active_path, include_evidence=policy is None or policy.source_allowed("node_revision"),
                                  visibility=visibility, ambiguous_names=ambiguous_names)
    relation_text = render_relation_block(
        valid_relations,
        active_path,
        events=open_events,
        node=node, author_request=author_request, visibility=visibility,
    )
    event_text = render_event_block(open_events, active_path, node=node, visibility=visibility)
    overlay_text = overlay.prompt_text() if overlay is not None else ""
    # 12.14：本章所属大纲是方向不是锁死，放 P0（不占可删预算）；没有大纲时不注入。
    outline_text = ""
    outline_item_id: str | None = None
    outline_items = outline.list_items(session, project.id)
    if outline_items:
        current_item = outline.resolve_current_item(outline_items, active_path, node)
        if current_item is not None:
            outline_text = render_outline_context(outline_items, current_item)
            outline_item_id = current_item.id
            if outline_item_id in excludes:
                allowed["outline"] = False
    ledger_block = "\n\n".join(
        part
        for part in (fact_text, relation_text, overlay_text, outline_text)
        if part
    )
    # Classify before exclusion and visibility. A removed recent chapter must
    # not promote unrelated older material into the adjacent chapter category.
    timeline_recent = render_adjacent_sources(timeline, node)
    recent_ids = {item.id for item in timeline_recent}
    filtered_sources = []
    chapter_nodes = []
    for item in timeline_recent:
        if item.id not in allowed_ids:
            continue
        if visibility.restricted(item.title) or visibility.restricted(item.content):
            if strategy != "candidate":
                filtered_sources.append({"node_id":item.id,"source_kind":"node","reason":"restricted_visibility"})
            continue
        chapter_nodes.append(item)
    chapters = [f"{item.title}\n{item.content.strip()}" for item in chapter_nodes]
    adjacent_revision = chapter_nodes[-1].updated_at if chapter_nodes else None
    if mode == "polish":
        # 只留上一章短尾，确保开头承接；不把写完的三个章节作为润色对象。
        chapters = [chapters[-1][-240:]] if chapters else []
        chapter_nodes = chapter_nodes[-1:]
    beat_rows = list(session.scalars(select(BeatCard).where(
        BeatCard.project_id == project.id, BeatCard.node_id == node.id,
        BeatCard.status == "planned",
    ).order_by(BeatCard.order_index, BeatCard.id)).all())
    if mode == "polish":
        # 润色不额外推动情节，只有起草才推送未完成的节拍。
        beat_rows = []
    beat_rows = [row for row in beat_rows if row.id not in excludes]
    beat_text = ("【本章节拍｜作者可调整的计划，不是事实】\n" +
        "\n".join(f"- {row.title}（{row.detail}）" if row.detail else f"- {row.title}" for row in beat_rows)
        + "\n只作构思线索，不凭它改写已发生的情节。") if beat_rows else ""
    memory_text, memory_refs = get_related_memory(
        session, project, active_path, node, hints=hints,
        facts=valid_facts, events=open_events, policy=policy,
        recent_ids=recent_ids, visibility=visibility, filtered_sources=filtered_sources,
    ) if strategy != "candidate" and allowed["related_memory"] and mode != "polish" else ("", [])
    from app.services.author_preferences import for_writing
    prefs = for_writing(session, project, node, mode) if use_author_preferences and allowed.get("author_preferences", True) else []
    prefs = [item for item in prefs if item.id not in excludes]
    preference_text = ("【作者已确认的审美偏好（软参考）】\n以本次作者要求、正文事实及安全边界为优先；下列是风格参考，不是剧情事实。\n" + "\n".join("- " + item.text for item in prefs)) if prefs else ""
    constraints = render_author_constraints(resolved_settings)
    boundary_text = f"【作者指定的内容边界】\n{constraints}" if constraints else ""
    reference_nodes = []
    reference_scope = {
        key for key in allowed_ids
        if allowed["adjacent_chapters" if key in recent_ids else "related_memory"]
    }
    reference_base = render_generation_settings(
        session, project, resolved_settings, references_only=True,
        allowed_node_ids=reference_scope, deferred_nodes=reference_nodes,
        visibility=visibility,
    )
    settings_text, _ = _reference_material(reference_base, reference_nodes, [])
    # C2：更早章节的摘要（前 3 章全文之外），只取 active 且 hash 对得上的。
    summary_rows = _chapter_summaries(session, active_path, node, recent_ids=recent_ids) if strategy != "candidate" else []
    safe_summaries = []
    for row in summary_rows:
        if visibility.restricted(row.text):
            filtered_sources.append({"node_id":row.ref.get("node_id"),"source_kind":"summary","reason":"restricted_visibility"})
            continue
        safe_summaries.append(row)
    summary_rows = safe_summaries
    # P0：人物设定（正文里此前完全没有人物信息来源）。
    character_cards_text, character_cards_refs = render_character_cards(
        session, project, node, hints=hints, fallback=mode != "polish", excluded_ids=excludes,
        identities=alias_map if checks_enabled else None
    )
    path_facts_text = render_path_facts(active_path, node.id) if allowed["path_facts"] else ""
    from app.services.story_bible import scoped_story_bible
    scoped_bible = scoped_story_bible(session,project,node,phase="before",resolved_facts=story_scoped_facts) if allowed["story_facts"] else {}
    story_facts_text = render_story_facts(project, bible=scoped_bible) if allowed["story_facts"] else ""
    pinned = set(policy.author_pins) if policy is not None else set()
    # 篇幅：按前几章的中位数给目标区间（盲评里固定 1000–1800 导致注水）。
    target_index = next(
        (i for i, item in enumerate(active_path) if item.id == node.id),
        len(active_path),
    )
    baseline = chapter_baseline(
        [(item.content or "") for item in active_path[:target_index]]
    )
    length_low, length_high = target_range(
        granularity=resolved_settings.granularity,
        length_mode=resolved_settings.length_mode,
        fixed_chars=resolved_settings.target_chars,
        baseline=baseline,
    )
    path_id = path_id_of([item.id for item in timeline])

    chapter_refs = [
        {"type": "node", "node_id": item.id, "title": item.title, "revision": str(item.content_generation),
         "content_hash": content_hash(item.content), "start":len(item.content)-len(item.content.lstrip()),
         "end":len(item.content.rstrip()), "source_length": len(item.content), "source_kind": "node"}
        for item in chapter_nodes
    ]
    if mode == "polish" and chapter_refs:
        ref = chapter_refs[-1]
        ref["start"] = max(ref["start"], ref["end"] - 240)
        ref["partial"] = ref["start"] > 0 or ref["end"] < ref["source_length"]
    # hints above already honours the target and authorised aliases.

    handoff_text=visibility.safe(handoff_text or "")
    boundary_text=visibility.safe(boundary_text)
    for_text=(preference_text,fact_text,relation_text,event_text,overlay_text,outline_text,beat_text,memory_text,character_cards_text,path_facts_text,story_facts_text,settings_text)
    (preference_text,fact_text,relation_text,event_text,overlay_text,outline_text,beat_text,memory_text,character_cards_text,path_facts_text,story_facts_text,settings_text)=map(visibility.safe,for_text)
    from app.llm.continuation_fit import Part, pack
    from app.llm.continuation_selection import Passage, Fragment, SourceIntegrityError, _merge, _render
    from dataclasses import replace
    from app.llm.continuation_required import CURRENT_CHAPTER, parse_required_sources, resolve_required_sources, chapter_title_index
    passages=[]; parts=[]
    prior=[n for n in timeline[:-1] if (n.content or "").strip()]
    recent=recent_ids
    source_allowed=policy is None or policy.source_allowed("node_revision")
    # The author's actual request and authored boundaries are authoritative.
    # An Agent may additionally request a clearly identified original, which
    # still requires a real, authorized source (and must fail before a provider
    # call when missing). Its operational paraphrase cannot override the
    # author's binding for the same literal or turn a title/new replacement/
    # preserve-other-words instruction into an extra quoted original.
    if reveal_author_request is None:
        requirements=parse_required_sources("\n".join(filter(None,(instruction,direction,boundary_text))))
    else:
        authored=parse_required_sources("\n".join(filter(None,(reveal_author_request,boundary_text))))
        operations=parse_required_sources(instruction or "",operation=True)
        authored_anchors={r.anchor for r in authored if r.anchor is not None}
        requirements=tuple(dict.fromkeys((*authored,*(r for r in operations
            if r.anchor is None or r.anchor not in authored_anchors))))
    if requirements and not allowed.get("required_originals",True):
        raise AppError(422,"CONTEXT_REQUIRED_SOURCE_MISSING","作者指定的必需原文来源已被排除；本次未发送。")
    # Chapter ordinal and offsets are measured on the original full path.
    # Exclusion is always stronger than pinning or explicit source requirements.
    required_passages=[]
    if allowed.get("required_originals",True) and (requirements or pinned.intersection(allowed_ids)):
        for idx,n in enumerate(timeline[:-1]):
            if not n.content or n.id not in allowed_ids or not source_allowed:
                continue
            if not allowed["adjacent_chapters" if n.id in recent else "related_memory"]:
                continue
            if visibility.restricted(n.content) or visibility.restricted(n.title):
                continue
            required_passages.append(Passage(n.id,n.title,n.content,idx,content_hash=content_hash(n.content),
                  revision=str(n.content_generation),source_length=len(n.content)))
    chapter_index = chapter_title_index(timeline[:-1])
    # The author may explicitly require an anchor from the current target
    # for revision. Do not broaden generic "previous text" retrieval or
    # bypass any author exclusion, source scope, or visibility rule.
    if any(r.ordinal == CURRENT_CHAPTER for r in requirements):
        chapter_index[CURRENT_CHAPTER] = {node.id}
        if (node.id not in excludes and source_allowed and
                (policy is None or not policy.path_ids or node.id in policy.path_ids) and
                allowed.get("required_originals", True) and node.content and
                not visibility.restricted(node.content) and not visibility.restricted(node.title)):
            required_passages.append(Passage(node.id,node.title,node.content,len(timeline)-1,
                content_hash=content_hash(node.content),revision=str(node.content_generation),
                source_length=len(node.content)))
    required_fragments=list(resolve_required_sources(requirements,required_passages,
        chapters=chapter_index,current_id=node.id))
    for passage in required_passages:
        if passage.node_id in pinned:
            required_fragments.append(Fragment(passage,passage.start,passage.end,"pinned"))
    required_fragments=_merge(required_fragments)
    required_text,_=_render(required_fragments)
    if required_text:
        required_text=required_text.replace("【前文原文｜按时间排列；节选不代表全文】","【作者固定或指定的原文】",1)
    required_refs=[f.ref() for f in required_fragments]
    required_by_node={}
    for f in required_fragments: required_by_node.setdefault(f.passage.node_id,[]).append(f)
    def optional_spans(p):
        fixed_by = required_by_node.get(p.node_id)
        if not fixed_by:
            return [p]
        ranges=[(p.start,p.end)]
        for fixed in fixed_by:
            remainder=[]
            for a,b in ranges:
                if fixed.end<=a or fixed.start>=b:
                    remainder.append((a,b))
                    continue
                if a<fixed.start: remainder.append((a,fixed.start))
                if fixed.end<b: remainder.append((fixed.end,b))
            ranges=remainder
        return [replace(p,start=a,text=p.text[a-p.start:b-p.start],continuity=p.continuity and b==p.end) for a,b in ranges if a<b]
    if required_fragments and strategy!="candidate":
        # The legacy renderer retains its normal three-chapter semantics;
        # only mandatory-source requests create explicit non-overlapping excerpts.
        chapter_parts=[];new_refs=[]
        nodes_by_id={n.id:n for n in timeline}
        for old,ref in zip(chapters,chapter_refs):
            if ref["node_id"] not in required_by_node:
                chapter_parts.append(old);new_refs.append(ref);continue
            n=nodes_by_id[ref["node_id"]]
            passage=Passage(n.id,n.title,n.content[ref["start"]:ref["end"]],0,
                 start=ref["start"],content_hash=ref["content_hash"],revision=ref["revision"],source_length=len(n.content))
            for optional in optional_spans(passage):
                f=Fragment(optional,optional.start,optional.end,"optional_remainder")
                chapter_parts.append(f"{n.title}（节选 {f.start}:{f.end}）\n{f.text}")
                new_refs.append(f.ref())
        chapters,chapter_refs=chapter_parts,new_refs
        source_fragments=[]
        for ref in memory_refs:
            n=nodes_by_id[ref["node_id"]]
            passage=Passage(n.id,n.title,n.content[ref["start"]:ref["end"]],0,
                     start=ref["start"],content_hash=ref["content_hash"],revision=ref["revision"],source_length=len(n.content))
            for optional in optional_spans(passage):
                source_fragments.append(Fragment(optional,optional.start,optional.end,"related_match"))
        memory_text,_=_render(source_fragments)
        memory_refs=[f.ref() for f in source_fragments]

    if strategy == "candidate":
        visible=[n for n in prior if n.id in allowed_ids]
        path_order={n.id:i for i,n in enumerate(timeline)}
        source_allowed=policy is None or policy.source_allowed("node_revision")
        node_hashes={}
        for idx,n in enumerate(visible):
            if not source_allowed or (n.id in recent and not allowed["adjacent_chapters"]) or (n.id not in recent and not allowed["related_memory"]):continue
            text=n.content or ""
            if visibility.restricted(text) or visibility.restricted(n.title):
                filtered_sources.append({"node_id":n.id,"source_kind":"node","reason":"restricted_visibility"})
                continue
            text_hash=content_hash(text)
            node_hashes[n.id]=text_hash
            passage=Passage(n.id,n.title,text,path_order[n.id],content_hash=text_hash,revision=str(n.content_generation),source_length=len(text),
                continuity=bool(prior and n.id==prior[-1].id), pinned=("adjacent_chapters" in pinned and n.id in recent),
                navigation=(visibility.safe(n.summary or "") if not checks_enabled else
                            visibility.safe(n.summary or "").replace("〔本章不得揭示的信息已略去〕","")
                            if allowed["chapter_summaries"] and allowed["path_facts"] else ""))
            passages.extend(optional_spans(passage))
        if allowed["chapter_summaries"] and visible:
            summary_ids = [n.id for n in visible]
            # 未提交的摘要改动必须按 identity map 可见，此时回退 ORM 读取。
            pending_summary = any(
                isinstance(obj, NodeSummary)
                for collection in (session.dirty, session.deleted)
                for obj in collection
            )
            if pending_summary:
                # 只按不可变键过滤；status 可能已在会话内改动，必须在 Python 里判断
                # （autoflush=False 时 SQL 仍会看到旧 status）。
                summaries = session.scalars(
                    select(NodeSummary)
                    .where(NodeSummary.project_id==project.id,NodeSummary.node_id.in_(summary_ids))
                    .order_by(NodeSummary.created_at.desc(),NodeSummary.id.desc())
                ).all()
            else:
                # 只读列避免为每章摘要实例化 ORM 对象；正文哈希按章复用上一循环结果。
                summaries = session.execute(
                    select(NodeSummary.node_id,NodeSummary.id,NodeSummary.summary,NodeSummary.source_hash,NodeSummary.content_generation,NodeSummary.status)
                    .where(NodeSummary.project_id==project.id,NodeSummary.node_id.in_(summary_ids),NodeSummary.status=="active")
                    .order_by(NodeSummary.created_at.desc(),NodeSummary.id.desc())
                ).all()
            by_id={}
            for sm in summaries:
                if sm.status != "active":
                    continue
                by_id.setdefault(sm.node_id,sm)
            for idx,n in enumerate(visible):
                sm=by_id.get(n.id)
                if not sm:continue
                text_hash=node_hashes.get(n.id)
                if text_hash is None:
                    text_hash=content_hash(n.content or "")
                    node_hashes[n.id]=text_hash
                if sm.source_hash!=text_hash or sm.content_generation!=n.content_generation:
                    filtered_sources.append({"node_id":n.id,"source_kind":"summary","reason":"stale_version"})
                    continue
                if visibility.restricted(sm.summary) or visibility.restricted(n.title):
                    filtered_sources.append({"node_id":n.id,"source_kind":"summary","reason":"restricted_visibility"})
                    continue
                if any(sm.summary.strip() in f.text for f in required_by_node.get(n.id,()) if sm.summary.strip()) and "chapter_summaries" not in pinned:
                    continue
                passages.append(Passage(n.id,n.title,sm.summary,path_order[n.id],kind="summary",content_hash=sm.source_hash,revision=str(n.content_generation),
                  summary_id=sm.id,source_length=len(sm.summary),pinned="chapter_summaries" in pinned))
        wordhints=hints+" "+beat_text
        def add(key,text,refs,weight=1,forced=False,subject="",evidence_origin="",evidence_text=""):
            if text and allowed.get(key,True):
                text=visibility.safe(text);refs=visibility.refs(refs)
                if checks_enabled and key=="ledger_relations":
                    text=text.split("｜演戏中：是（真实关系已隐藏",1)[0].split("｜真实关系已隐藏",1)[0]
                parts.append(Part(key,text,refs,weight,forced or key in pinned or any(r.get("id") in pinned for r in refs),
                                  subject,evidence_origin,evidence_text))
        # The prior scene is evidence of participation, not proof that a pronoun
        # identifies a particular actor. Retain key physical constraints for
        # named participants in that scene (when ambiguous, retain multiple).
        tail_hints=prior[-1].content[-1800:] if prior and prior[-1].id in allowed_ids and allowed["adjacent_chapters"] and not visibility.restricted(prior[-1].content) else ""
        # 逐条台账行与顶层块共用同一份节点标签/序号，避免每行重扫整条时间线。
        timeline_labels=_node_labels(timeline)
        timeline_indexes={item.id:index for index,item in enumerate(timeline)}
        for row in valid_facts:
            subject = constraint_subject(row)
            fact_owner=getattr(row,"subject_id",None)
            if checks_enabled and fact_owner in alias_map.record_ids:
                active_subject=fact_owner in alias_map.ids_in_text(wordhints) or fact_owner in alias_map.ids_in_text(tail_hints)
            else:
                active_subject=named(row.subject_name,wordhints) or named(row.subject_name,tail_hints)
            # An explicit ambiguous *display name* can warrant showing multiple
            # independent, current authorised author states. Each is rendered
            # with its own stable-ID ambiguity label; none becomes an assumed
            # identity or a bridge to another person's historical promise.
            unresolved_state=bool(checks_enabled and fact_owner and row.subject_name in ambiguous_names
                and getattr(row,"source",None)=="author" and getattr(row,"confidence",None)=="fact" and getattr(row,"status",None)=="active"
                and (subject or row.predicate.lower() in {"state","status","condition","当前状态","状态","伤势","健康状况"})
                and alias_map.explicit_same_display(fact_owner,row.subject_name,wordhints))
            active_subject=active_subject or unresolved_state
            origin=getattr(row,"_resolved_scope",None) or row.valid_from_node
            # A row may be permitted even when its embedded original is not.
            # A global/unknown origin cannot authorize a verbatim excerpt.
            embedded=source_allowed and (not checks_enabled or (origin in allowed_ids and allowed["adjacent_chapters" if origin in recent else "related_memory"]))
            if unresolved_state:
                embedded=False  # keep each effective labelled author state; do not imply ambiguous prose identity
            if checks_enabled and row.evidence and any(row.evidence[:120] in f.text for f in required_by_node.get(origin,())):
                embedded=False  # the mandatory original already carries the exact evidence
            add("ledger_facts",render_fact_block([row],timeline,include_evidence=embedded,visibility=visibility,ambiguous_names=ambiguous_names,labels=timeline_labels),
                [{"type":"narrative_fact","id":row.id,"node_id":row.valid_from_node}],
                3 if active_subject or row.id in pinned else 0,forced=bool(subject and active_subject),subject=subject,
                evidence_origin=origin or "" if checks_enabled and embedded else "",
                evidence_text=visibility.safe(row.evidence or "")[:120] if checks_enabled and embedded else "")
        for row in valid_relations:
            add("ledger_relations",render_relation_block([row],timeline,events=open_events,node=node,author_request=author_request,visibility=visibility),
                [{"type":"character_relation","id":row.id,"node_id":row.valid_from_node}],3 if visibility.can_reveal(row) or named(row.a_name,wordhints) or named(row.b_name,wordhints) else 0,
                forced=visibility.can_reveal(row))
        for row in open_events:
            add("open_events",render_event_block([row],timeline,node=node,visibility=visibility,labels=timeline_labels,indexes=timeline_indexes),[{"type":"narrative_event","id":row.id,"node_id":row.planted_node}],
                3 if row.planned_reveal_node==node.id else int(any((named(w,wordhints) if checks_enabled and w in alias_map.owners else w in wordhints)
                                                             for w in _string_list(row.keywords_json) if len(w)>=2)))
        add("author_preferences",preference_text,[{"type":"author_preference","id":x.id} for x in prefs],2)
        add("character_cards",character_cards_text,character_cards_refs,1)
        add("conversation_handoff",handoff_text,[{"type":"conversation_handoff"}],2)
        add("generation_settings",settings_text,[{"type":"generation_settings"}],2)
        add("story_facts",story_facts_text,[{"type":"project","id":project.id,"field":"story_bible"}],2)
        # 已确认作者边界、目标章核心、大纲与已计划的节拍不与背景争夺可删额度。
        # 章列表的计划不被冒充已经发生的事实；导航只用于回查已确认素材。
        path_facts_text=""
    def trace_references(fit):
        """在最终取舍后剔除参考节点与已发原文的重叠，改稿重新计算。"""
        if not reference_nodes:
            return fit
        candidate = strategy == "candidate"
        if candidate and not fit.sections.get("generation_settings"):
            return fit
        far = fit.refs.get("related_memory", []) if candidate else memory_refs
        sent = [*required_refs, *fit.adjacent_refs, *far]
        text, refs = _reference_material(reference_base, reference_nodes, sent)
        text = visibility.safe(text)
        if candidate:
            key = "generation_settings"
            delta = len(text) - len(settings_text) - (0 if text else 2)
            return replace(fit, sections={**fit.sections, key: text},
                           refs={**fit.refs, key: [*fit.refs.get(key, []), *refs] if text else []},
                           used_chars=fit.used_chars + delta,
                           fixed_chars=fit.fixed_chars + (delta if key in pinned else 0))
        return replace(fit, reference_text=text, reference_refs=tuple(refs))

    history = None
    check_selection = None
    prepared_search = {} if checks_enabled else None
    diagnostics={"filtered":[r for r in filtered_sources if not checks_enabled or r.get("reason")!="restricted_visibility"]}; fit_cache={}
    context_ref=None
    if checks_enabled:
        # All inputs are from this request, after path, source, revision and
        # visibility checks. Fixed ranges stay available to independent review,
        # but never re-enter the optional writing channel a second time.
        forced_spans=[replace(f.passage,text=f.text,start=f.start,pinned=False,continuity=False) for f in required_fragments]
        versions={row.id:(str(getattr(row,"_resolved_seq","") or ""),str(getattr(row,"updated_at","") or ""))
                  for row in (*valid_facts,*valid_relations,*open_events)}
        fact_identity={row.id:{"subject_id":getattr(row,"subject_id",None),"subject_type":row.subject_type,
                       "author_confirmed":getattr(row,"source",None)=="author" and getattr(row,"confidence",None)=="fact" and getattr(row,"status",None)=="active"}
                       for row in valid_facts}
        history_parts=[]
        for part in parts:
            if part.key not in ("ledger_facts","ledger_relations","open_events"):continue
            # Expose visible state, not the fact that hidden text was removed.
            if "〔本章不得揭示的信息已略去〕" in part.text:continue
            safe_text=part.text.split("｜演戏中：是（真实关系已隐藏",1)[0].split("｜真实关系已隐藏",1)[0]
            # Internal, already-authorised row identity. The public writing
            # manifest and reviewer source citation keep their existing IDs.
            history_parts.append(replace(part,text=safe_text,refs=tuple({**r,"version":versions.get(r.get("id"),()),
                    **(fact_identity.get(r.get("id"),{}) if part.key=="ledger_facts" else {})} for r in part.refs)))
        try:
            history=completeness.prepare_history((*passages,*forced_spans),history_parts,recent,alias_map)
            # Preserve field boundaries for subject resolution. Lexical aliases
            # are search hints, never additional speakers or enacted actions.
            fields = (*hint_fields, beat_text) if allowed["beat_cards"] else hint_fields
            check_selection=history.select(visibility.safe("\n".join(filter(None, fields))))
        except AppError:raise
        except SourceIntegrityError as exc:
            raise AppError(422,"CONTEXT_SOURCE_INTEGRITY","源材料版本或原文区间冲突；本次未发送。") from exc
        except (ValueError,RuntimeError,ArithmeticError,LookupError,TypeError,AttributeError):
            diagnostics["checks_fallback"]="history_unavailable"
    def active_checks():
        current = context_ref() if context_ref else None
        additions = current.checks_rewrite_evidence if current is not None else ()
        if not additions or check_selection is None:return check_selection
        # Internal group objects made from this authorised snapshot alone;
        # never parse an author's permissions out of an instruction to rewrite.
        chunks=list(check_selection.groups)
        for group in additions:
            if group.key not in {g.key for g in chunks}:chunks.append(group)
        return replace(check_selection,groups=tuple(chunks[:6]),soft_limit_reached=len(chunks)>6 or check_selection.soft_limit_reached)
    def fit_budget(available: int, rewrite: str = "") -> Fit:
        if strategy=="candidate":
            # 上一稿可能引入新人物。仅提升经过授权和可见性过滤的既有约束，
            # 不把模型草稿当成检索原文、修改权限或揭示隐情的作者指令。
            chosen_checks=active_checks()
            cache_key = (available,rewrite,tuple(id(g) for g in chosen_checks.groups) if chosen_checks else ())
            if cache_key not in fit_cache:
                # Only the latest fit can be reused immediately. Keep the
                # search index and delivered snapshot independent of trials.
                fit_cache.clear()
                selected_parts = parts if not rewrite else [
                    replace(part, pinned=True)
                    if named(part.constraint_subject,rewrite) else part
                    for part in parts
                ]
                try:
                    base_args=dict(passages=passages,parts=selected_parts,hints=hints+" "+(beat_text if not checks_enabled or allowed["beat_cards"] else ""),aliases=alias_map,available=max(0,available),pinned=frozenset(pinned),recent_ids=recent)
                    if chosen_checks is None:
                        fit_cache[cache_key]=pack(**base_args)
                    else:
                        try:
                            fit_cache[cache_key]=pack(**base_args,checks=chosen_checks,prepared_search=prepared_search)
                        except completeness.ChecksUnavailable:
                            diagnostics["checks_fallback"]="checks_unavailable"
                            fit_cache[cache_key]=pack(**base_args)
                except SourceIntegrityError as exc:
                    raise AppError(422,"CONTEXT_SOURCE_INTEGRITY","源材料版本或原文区间冲突；本次未发送。") from exc
                except (TypeError, ValueError, RuntimeError, ArithmeticError, LookupError, AttributeError) as exc:
                    raise CandidateSelectionError(type(exc).__name__) from exc
            selected=trace_references(fit_cache[cache_key])
            diagnostics.update(optional_chars=selected.used_chars,rounds=selected.rounds,missing=selected.missing,decisions=selected.reasons)
            return selected
        return trace_references(select_fit(
            chapters=chapters, chapter_refs=chapter_refs, rows=summary_rows,
            hints=hints, settings_text=settings_text, budget=available,
            allowed=allowed, pinned=pinned,
        ))

    def build_user_for(fit: Fit, omit_source: bool = False) -> str:
        def part_for(key,default):
            if strategy=="candidate" and key in {"author_preferences","ledger_facts","ledger_relations","open_events","character_cards","conversation_handoff","generation_settings","story_facts","related_memory","path_facts"}:
                return getattr(fit,"sections",{}).get(key,"")
            return default
        ledger_effective = "\n\n".join(
            part_for(block_id,part)
            for block_id, part in (
                ("author_constraints", boundary_text),
                ("required_originals", required_text),
                ("author_preferences", preference_text),
                ("ledger_facts", fact_text),
                ("ledger_relations", relation_text),
                ("ledger_overlay", overlay_text),
                ("outline", outline_text),
                ("beat_cards", beat_text),
                ("related_memory", memory_text),
                ("conversation_handoff", handoff_text or ""),
                ("character_cards", character_cards_text),
                (
                    "chapter_summaries",
                    fit.summaries,
                ),
            )
            if part_for(block_id,part) and allowed.get(block_id, True)
        )
        events_effective = part_for("open_events",event_text) if allowed.get("open_events", True) else ""
        adjacent = fit.adjacent
        block = "\n\n".join(
            part for part in (events_effective, adjacent) if part
        )
        _, assembled = build_content_prompt(
            project=project,
            node=node,
            active_path=active_path,
            mode=mode,
            instruction=instruction,
            direction=direction,
            relaxed_rule_ids=relaxed_rule_ids,
            story_context=part_for("story_facts",story_facts_text),
            path_context=part_for("path_facts",path_facts_text),
            ledger_block=ledger_effective,
            adjacent_block=block,
            omit_source=omit_source,
            granularity=resolved_settings.granularity,
            include_style_contract=allowed.get("style_contract", True), visibility=visibility,
            length_hint=(length_low, length_high),
        )
        usable=part_for("generation_settings",settings_text if fit.reference_text is None else fit.reference_text)
        if usable and (fit.include_settings or strategy=="candidate"):
            assembled += "\n\n" + usable
        return visibility.safe(assembled)

    system = build_content_prompt(
        project=project,
        node=node,
        active_path=active_path,
        mode=mode,
        instruction=instruction,
        direction=direction,
        relaxed_rule_ids=relaxed_rule_ids,
        ledger_block=ledger_block,
        adjacent_block="",
        granularity=resolved_settings.granularity,
        include_style_contract=allowed.get("style_contract", True), visibility=visibility,
        length_hint=(length_low, length_high),
    )[0]
    system = visibility.safe(system)
    # 原 context_budget_chars 是可裁剪额度，保留其兼容含义，同时为真实输入设置统一上限。
    # 硬边界、目标与正文原稿不能静默截断；超出总预算时显式降级，其余材料让路。
    empty_fit = Fit("", [], "", [], False, bool(chapters), bool(summary_rows), False)
    mandatory_size = len(system) + len(build_user_for(empty_fit))
    total_limit = get_settings().context_total_budget_chars
    if budget_chars is not None and budget_chars > total_limit:
        total_limit = budget_chars  # 明确诊断/测试的大额度仍然有效。
    budget = min(budget, max(0, total_limit - mandatory_size - 64))
    fit = fit_budget(budget)
    user = build_user_for(fit)

    node_text = (
        f"【当前节点】{node.title}｜{node.summary}｜{node.core or '（无核心）'}"
    )
    intent_text = "\n".join(
        part
        for part in (
            direction or "",
            instruction or "",
            "、".join(relaxed_rule_ids or []),
        )
        if part
    )

    # 台账块只有 summary 级来源引用；正文证据仍由 read_source / 台账页回看。
    ledger_refs = [
        {"type": "narrative_fact", "id": item.id, "subject": item.subject_name}
        for item in valid_facts
    ] + [
        {"type": "character_relation", "id": item.id}
        for item in valid_relations
    ] + [
        {"type": "narrative_event", "id": item.id, "kind": item.kind}
        for item in open_events
    ]

    blocks = [
        ContextBlock(
            id="story_facts",
            priority=0,
            label="故事事实",
            text=story_facts_text,
            source="story_bible",
            kind=KIND_CANON,
            source_type="project",
            source_id=project.id,
            revision=project.updated_at,
            path_id=path_id,
            source_refs=[{"type": "project", "id": project.id, "field": "story_bible"}],
        ),
        ContextBlock(
            id="path_facts",
            priority=0,
            label="当前路径摘要",
            text=path_facts_text,
            source="nodes",
            kind=KIND_CANON,
            source_type="node_path",
            source_id=node.id,
            revision=node.updated_at,
            path_id=path_id,
            source_refs=[
                {"type": "node", "node_id": item.id, "title": item.title}
                for item in active_path
            ],
        ),
        ContextBlock(
            id="ledger_facts",
            priority=0,
            label="有效事实",
            text=fact_text,
            source="narrative_facts",
            kind=KIND_LEDGER,
            source_type="narrative_fact",
            source_id=None,
            path_id=path_id,
            source_refs=[
                {
                    "type": "narrative_fact",
                    "id": item.id,
                    "subject": item.subject_name,
                    "valid_from_node": item.valid_from_node,
                    "valid_to_node": item.valid_to_node,
                }
                for item in valid_facts
            ],
        ),
        ContextBlock(
            id="ledger_relations",
            priority=0,
            label="人物关系",
            text=relation_text,
            source="character_relations",
            kind=KIND_LEDGER,
            source_type="character_relation",
            path_id=path_id,
            source_refs=[
                {"type": "character_relation", "id": item.id}
                for item in valid_relations
            ],
        ),
        ContextBlock(
            id="open_events",
            priority=1,
            label="未回收伏笔与转折",
            text=event_text,
            source="narrative_events",
            kind=KIND_LEDGER,
            source_type="narrative_event",
            path_id=path_id,
            source_refs=[
                {"type": "narrative_event", "id": item.id, "kind": item.kind}
                for item in open_events
            ],
        ),
        ContextBlock(
            id="style_contract",
            priority=1,
            label="文风合同",
            text=system,
            source="writing_style",
            kind=KIND_STYLE,
            source_type="project",
            source_id=project.id,
            revision=project.updated_at,
            path_id=path_id,
            source_refs=[
                {"type": "project", "id": project.id, "field": "writing_style"}
            ],
        ),
        ContextBlock(
            id="conversation_handoff",
            priority=1,
            label="上一轮交接",
            text=handoff_text or "",
            source="conversation_handoff",
            kind=KIND_HANDOFF,
            source_type="conversation_handoff",
            path_id=path_id,
            dropped=not handoff_text,
            reason=REASON_EMPTY if not handoff_text else REASON_INCLUDED,
            source_refs=[],
        ),
        ContextBlock(
            id="character_cards",
            priority=0,
            label="人物设定",
            text=character_cards_text,
            source="setting_items",
            kind=KIND_CANON,
            source_type="setting_item",
            path_id=path_id,
            dropped=not character_cards_text,
            reason=REASON_EMPTY if not character_cards_text else REASON_INCLUDED,
            source_refs=character_cards_refs,
        ),
        ContextBlock(
            id="current_node",
            priority=0,
            label="当前节点",
            text=node_text,
            source="nodes",
            kind=KIND_TARGET,
            source_type="node",
            source_id=node.id,
            revision=node.updated_at,
            path_id=path_id,
            source_refs=[
                {"type": "node", "node_id": node.id, "title": node.title}
            ],
        ),
        ContextBlock(
            id="intent",
            priority=0,
            label="本次意图/方向/禁令",
            text=intent_text,
            source="request",
            kind=KIND_INTENT,
            source_type="request",
            path_id=path_id,
            source_refs=[],
        ),
        ContextBlock(
            id="chapter_summaries",
            priority=2,
            label="前情摘要",
            text="",
            source="chapter_summaries",
            kind=KIND_SUMMARY,
            source_type="summary",
            path_id=path_id,
        ),
        ContextBlock(
            id="adjacent_chapters",
            priority=2,
            label="近期原文与节选" if strategy=="candidate" else "前 3 章全文",
            text="",
            source="nodes",
            kind=KIND_CHAPTER_TEXT,
            source_type="node_revision",
            revision=adjacent_revision,
            path_id=path_id,
        ),
        ContextBlock(
            id="generation_settings",
            priority=3,
            label="本次可选参考",
            text=settings_text,
            source="generation_settings",
            kind=KIND_SETTINGS,
            source_type="generation_settings",
            path_id=path_id,
        ),
    ]
    if boundary_text:
        blocks.append(ContextBlock(
            id="author_constraints", label="作者指定的内容边界", text=boundary_text,
            priority=0, kind=KIND_INTENT, source="generation_settings",
            source_type="generation_settings", path_id=path_id,
        ))
    if preference_text:
        blocks.append(ContextBlock(
            id="author_preferences", label="作者已确认的审美偏好", text=preference_text,
            priority=3, kind=KIND_SETTINGS, source="generation_settings",
            source_type="generation_settings", path_id=path_id,
            source_refs=[{"type": "author_preference", "id": item.id, "scope": item.scope} for item in prefs],
        ))
    if beat_text:
        blocks.append(ContextBlock(
            id="beat_cards", priority=1, label="本章节拍计划", text=beat_text,
            source="beat_cards", kind=KIND_OUTLINE, source_type="beat_card",
            path_id=path_id, source_refs=[{"type": "beat_card", "id": row.id} for row in beat_rows],
        ))
    if memory_text or strategy=="candidate":
        blocks.append(ContextBlock(
            id="related_memory", priority=2, label="相关早期正文证据", text=memory_text,
            source="retrieval", kind=KIND_CHAPTER_TEXT, source_type="node_revision",
            path_id=path_id, source_refs=memory_refs,
        ))
    if required_text:
        blocks.append(ContextBlock(id="required_originals",priority=0,label="作者固定或指定的原文",
            text=required_text,source="nodes",kind=KIND_CHAPTER_TEXT,source_type="node_revision",
            path_id=path_id,source_refs=required_refs))
    degraded = fit.update_manifest(blocks, allowed) or len(system) + len(user) > total_limit
    if (allowed["chapter_summaries"] and not summary_rows
            and not (strategy=="candidate" and any(p.kind=="summary" for p in passages))):
        # 没有摘要就不留一个空块：空块的 reason 只能写 empty_source，
        # 那会把「还没生成」和「被预算丢掉」混成同一个样子。
        blocks = [block for block in blocks if block.id != "chapter_summaries"]
    if not character_cards_text:
        blocks = [block for block in blocks if block.id != "character_cards"]
    if not handoff_text:
        # 同理：没有交接就不注入一个空块。
        blocks = [block for block in blocks if block.id != "conversation_handoff"]
    if overlay_text:
        blocks.insert(
            next(
                index
                for index, block in enumerate(blocks)
                if block.id == "open_events"
            )
            + 1,
            ContextBlock(
                id="ledger_overlay",
                priority=0,
                label="生成期台账补丁（临时）",
                text=overlay_text,
                source="ledger_patch",
                kind=KIND_OVERLAY,
                source_type="ledger_patch",
                temporary=True,
                path_id=path_id,
                source_refs=[{"type": "ledger_patch", "temporary": True}],
            ),
        )
    if outline_text:
        blocks.insert(
            next(index for index, block in enumerate(blocks) if block.id == "open_events"),
            ContextBlock(
                id="outline",
                priority=0,
                label="本章所属大纲",
                text=outline_text,
                source="outline_items",
                kind=KIND_OUTLINE,
                source_type="outline_item",
                source_id=outline_item_id,
                path_id=path_id,
                source_refs=(
                    [{"type": "outline_item", "id": outline_item_id}]
                    if outline_item_id
                    else []
                ),
            ),
        )

    # 作者排除：把对应块标成未注入并写明原因，而不是从清单里删掉——
    # 删掉会让"我排除了什么"在审计里消失。空块同理记 empty_source。
    if policy is not None:
        apply_policy(blocks, policy)
    else:
        legacy_excluded = {item for item in (excluded_block_ids or []) if item}
        for block in blocks:
            if block.id in legacy_excluded:
                block.mark_dropped(REASON_AUTHOR_EXCLUDE)
                block.text = ""
    for block in blocks:
        if not allowed.get(block.id, True) and not block.dropped:
            block.mark_dropped(REASON_OUT_OF_SCOPE if block.id in task_excluded else REASON_AUTHOR_EXCLUDE)
            block.text = ""
    # P0 任务块不受策略控制：策略管的是「读什么材料」，不是「写什么」。
    # 放在 apply_policy 之后恢复，清单才会和实际 prompt 一致。
    for block in blocks:
        if block.id == "current_node":
            block.text = node_text
            block.dropped = False
            block.reason = REASON_INCLUDED
        elif block.id == "intent":
            block.text = intent_text
            block.dropped = False
            block.reason = REASON_INCLUDED
    for block in blocks:
        if not block.dropped and not (block.text or "").strip():
            block.reason = REASON_EMPTY

    # 来源清单只列实际保留的证据；明确标记预算下的截断而非假称全部注入。
    retained_counts = {"ledger_facts": len(valid_facts), "ledger_relations": len(valid_relations), "open_events": len(open_events)}
    for block in blocks:
        if block.id in original_counts and allowed.get(block.id, True) and not block.dropped:
            if retained_counts[block.id] < original_counts[block.id]:
                block.reason = REASON_TRUNCATED if block.text else REASON_BUDGET
                block.truncated = bool(block.text)
                block.dropped = not bool(block.text)
                degraded = True
    for block in blocks:
        block.text=visibility.safe(block.text)
        block.source_refs=visibility.refs(block.source_refs) if not block.dropped else []
    context = ContentContext(
        system=system,
        user=user,
        blocks=blocks,
        degraded=degraded,
        adjacent_chapters=chapters,
        settings_text=settings_text,
        removable_budget=budget,
        fit_budget=fit_budget,
        rebuild_user=build_user_for,
        path_id=path_id,
        target_node_id=node.id,
        policy=policy,
        chapter_summaries_text=summary_text(summary_rows),
        policy_allowed=allowed,
        pinned=pinned,
        length_target=(length_low, length_high),
        visibility=visibility, total_limit=total_limit, strategy=strategy, selection_diagnostics=diagnostics,
        source_stamp=source_stamp,
        required_originals=tuple(f.text for f in required_fragments),required_rendered=required_text,required_refs=tuple(required_refs),
        checks_history=history,checks_plan=active_checks if history is not None else None,
    )
    context_ref=weakref.ref(context)
    return context


class CandidateSelectionError(RuntimeError):
    """Pure selector errors eligible for fallback; shared validation errors are not."""

def build_content_context(**kwargs) -> ContentContext:
    """同一条写作链；影子只做装配，不产生模型调用或业务写入。"""
    from app.errors import AppError
    settings=get_settings()
    mode=settings.continuation_strategy
    # 选材由任务和配置决定，不随模型供应方改变。润色保留专用的短尾上下文。
    if mode not in {"legacy","shadow","candidate"}:
        raise AppError(422,"CONTEXT_STRATEGY_INVALID","不支持的续写策略")
    if kwargs.get("mode") != "generate":
        mode="legacy"
    stamp=kwargs.pop("snapshot_token",None)
    if mode=="legacy":
        return _assemble_context(strategy="legacy",**kwargs)
    enhanced=mode=="candidate" and getattr(settings,"continuation_checks",False)
    if enhanced:
        from app.services import continuation_flow
        session=kwargs["session"]
        project_id=kwargs["project"].id
        stamp=stamp or continuation_flow.input_snapshot(session,project_id)
    def bind(ctx):
        if enhanced:
            ctx.input_stamp=stamp
            ctx.validate_inputs=lambda:continuation_flow.verify_input_snapshot(session,project_id,stamp)
            ctx.validate_inputs()
        return ctx
    with kwargs["session"].no_autoflush:
        try:
            candidate=bind(_assemble_context(strategy="candidate",checks_enabled=enhanced,**kwargs))
        except AppError:
            raise  # 共同的硬约束错误不可回退。
        except CandidateSelectionError as exc:
            legacy=bind(_assemble_context(strategy="legacy",**kwargs))
            legacy.selection_diagnostics.update(fallback=str(exc))
            legacy.degraded=True
            return legacy
        if mode == "candidate":
            def legacy_factory():
                with kwargs["session"].no_autoflush:
                    return bind(_assemble_context(strategy="legacy", **kwargs))
            candidate.legacy_factory = legacy_factory
            return candidate
        legacy=_assemble_context(strategy="legacy",**kwargs)
        legacy.strategy="shadow"
        legacy.selection_diagnostics.update(shadow_chars=candidate.total_chars,shadow_optional=candidate.selection_diagnostics.get("optional_chars",0))
        return legacy


def _update_rewrite_instruction(context: ContentContext, instruction: str) -> None:
    rewrite = next(
        (block for block in context.blocks if block.id == "rewrite_instruction"),
        None,
    )
    if instruction:
        if rewrite is None:
            context.blocks.append(
                ContextBlock(
                    id="rewrite_instruction",
                    priority=0,
                    label="重写指令",
                    text=instruction,
                    source="request",
                    kind=KIND_INTENT,
                    source_type="request",
                    path_id=context.path_id,
                )
            )
        else:
            rewrite.text = instruction
    elif rewrite is not None:
        context.blocks.remove(rewrite)


def fit_context_user(
    context: ContentContext,
    instruction: str = "",
    *,
    omit_source: bool = False,
) -> str:
    """初稿、门禁改稿及传输截断重试均核对最终消息；不能截掉稿尾换取成功。"""
    from app.llm.continuation_limits import PreparedPrompt

    instruction = context.visibility.safe(instruction)
    original_user = context.user
    def render(available, extra):
        if context.fit_budget and context.rebuild_user:
            fit = context.fit_budget(max(0, available), instruction)
            return fit, context.visibility.safe(context.rebuild_user(fit, omit_source) + extra)
        return None, context.visibility.safe(original_user + extra)

    cached = {}
    def prepare_once(note, window, output, model):
        extra = (("\n\n" + instruction) if instruction else "") + note
        available = max(0, context.removable_budget - len(extra))
        if (extra,available) not in cached:
            cached.clear()
            cached[(extra,available)]=render(available, extra)
        fit, user=cached[(extra,available)]
        actual = len(context.system) + len(user)
        if actual > context.total_limit and available:
            available = max(0, available - (actual - context.total_limit))
            fit, user = render(available, extra)
        def size(text):
            return estimate_tokens(context.system) + estimate_tokens(text) + output
        if window is not None and size(user) > window:
            # 先找一个合法请求。只有可删材料让位；作者固定内容不会被拆掉。
            least, minimal = render(0, extra)
            if size(minimal) > window:
                from app.errors import AppError
                raise AppError(422, "CONTEXT_HARD_WINDOW",
                               f"必需材料、改稿指令和输出预留约 {size(minimal)} token，超过配置窗口 {window}；本次未发送，不覆盖原稿。")
            best, chosen = least, minimal
            low, high = 1, available-1
            for _ in range(15):
                if low > high: break
                mid = (low + high) // 2
                probe, text = render(mid, extra)
                if size(text) <= window:
                    best, chosen, low = probe, text, mid+1
                else:
                    high = mid-1
            fit, user = best, chosen
            context.degraded = True
        if fit is not None:
            context.degraded |= fit.update_manifest(context.blocks, context.policy_allowed)
        if context.required_rendered:
            block=context.block("required_originals")
            if (not context.policy_allowed.get("required_originals",True) or block is None
                or block.dropped or block.text!=context.required_rendered
                or tuple(block.source_refs)!=context.required_refs
                or context.required_rendered not in user):
                from app.errors import AppError
                raise AppError(422,"CONTEXT_REQUIRED_SOURCE_MISSING","最终消息缺少可核验的作者指定原文；本次未发送。")
        context.user = user
        context.degraded |= context.total_chars > context.total_limit
        _update_rewrite_instruction(context, (instruction + note).strip())
        for block in context.blocks:
            block.text = context.visibility.safe(block.text)
            block.source_refs = context.visibility.refs(block.source_refs) if not block.dropped else []
        if context.checks_plan is not None:
            partial=completeness.final_coverage(context.checks_plan(),context.blocks,user)
            context.selection_diagnostics["history_coverage"]=("unavailable" if context.selection_diagnostics.get("checks_fallback")
                else "partial" if partial else "no_identified_gap")
        if model is not None:
            budget_record = dict(type="input_budget", model=model, strategy=context.strategy,
                window=window, known_window=window is not None, reserved_output=output,
                input_chars=context.total_chars, estimated_input_tokens=context.total_estimated_tokens,
                retry_with_note=bool(note), soft_over=context.total_chars>context.total_limit)
            if fit is not None and context.strategy=="candidate":
                if context.checks_history is not None:
                    budget_record["history_coverage"]=context.selection_diagnostics.get("history_coverage","no_identified_gap")
                if context.selection_diagnostics.get("checks_fallback"):
                    budget_record["checks_fallback"]=context.selection_diagnostics["checks_fallback"]
                budget_record.update(material_rounds=fit.rounds,optional_chars=fit.used_chars,fixed_selected_chars=fit.fixed_chars,
                                     missing_count=len(fit.missing),missing_codes=[x for x in fit.missing if x in ("action_result","recent_continuity")],dropped_count=len(context.selection_diagnostics.get("filtered",[])))
            if context.selection_diagnostics.get("fallback"):
                budget_record["candidate_fallback"]=context.selection_diagnostics["fallback"]
            if context.selection_diagnostics.get("filtered"):
                skipped=context.selection_diagnostics["filtered"]
                budget_record["skipped_sources"]=skipped[:16]
                budget_record["skipped_list_incomplete"]=len(skipped)>16
            context.attempt_budgets.append(budget_record)
        return user

    def prepare(note="", window=None, output=0, model=None):
        try:
            return prepare_once(note, window, output, model)
        except CandidateSelectionError as exc:
            if context.legacy_factory is None:
                raise
            legacy = context.legacy_factory()
            # 此时生成服务可能已持有 system。只能在同一个授权快照上重新裁剪。
            if any(getattr(legacy, key) != getattr(context, key) for key in (
                "system", "path_id", "target_node_id", "source_stamp", "visibility",
                "policy_allowed", "pinned", "required_rendered", "required_refs",
            )):
                from app.errors import AppError
                raise AppError(409, "CONTEXT_SOURCE_CHANGED",
                               "续写材料已变化，请重新发起本次起草。") from exc
            legacy.selection_diagnostics["fallback"] = str(exc)
            legacy.degraded = True
            legacy.attempt_budgets = context.attempt_budgets
            legacy.last_delivered = context.last_delivered
            # 保持调用方持有的对象身份。丢弃当前轮全部试算，从头核对完整窗口。
            vars(context).update(vars(legacy))
            cached.clear()
            return prepare_once(note, window, output, model)

    result = PreparedPrompt(prepare(), prepare)
    def copy_blocks(blocks):
        # 块的可变字段只有标的属性与 source_refs 列表本身（元素字典只读），
        # 浅复制即可冻结上一次成功发送的清单，无需为整棵引用树 deepcopy。
        from copy import copy
        copies = []
        for block in blocks:
            clone = copy(block)
            # 引用条目是一层扁平字典（值均为不可变标量/元组），逐条复制字典即可隔离。
            clone.source_refs = [dict(ref) for ref in block.source_refs]
            copies.append(clone)
        return copies
    def keep():
        context.last_delivered = {
            **vars(context), "last_delivered": None, "blocks": copy_blocks(context.blocks),
            "attempt_budgets": list(context.attempt_budgets),
            "selection_diagnostics": dict(context.selection_diagnostics),
        }
    def restore():
        if context.last_delivered:
            saved = context.last_delivered
            vars(context).update(saved, last_delivered=saved, blocks=copy_blocks(saved["blocks"]),
                                 attempt_budgets=list(saved["attempt_budgets"]))
    def validate_for_send():
        # Window trials are pure; only an imminent provider request checks the
        # frozen inputs. Resolve dynamically because a legal fallback may
        # replace context's fields while preserving its original stamp.
        if context.validate_inputs is not None:
            context.validate_inputs()
    result.keep, result.restore = keep, restore
    result.validate_for_send = validate_for_send
    return result
