"""ContextPack 装配（设计说明 12.4；方案 §4.3 统一上下文契约）。

优先级与压缩顺序：

- P0：意图/方向/禁令、当前节点、有效事实、关系（永不压缩）；
- P1：文风合同、未回收伏笔与转折（最后丢弃）；
- P2：当前节点 + 前 3 章全文（可删，最旧章先删）；
- P3：参考资料、未命中设定卡等生成设置（可删，最后丢）。

预算只统计可删内容（P2 + P3，默认 20000 字），P0/P1 不计入；
超限先按「最旧章 → 较新章」删前 3 章，全部删完再丢 P3。
每次装配输出 `context_manifest`；块结构统一由
`app.llm.context_manifest.ContextBlock` 提供（含 reason / hash / tokens），
正文生成与 Agent 草稿共用同一套序列化，不再各自维护一份清单。
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.llm.context import build_content_prompt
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
    apply_generation_settings,
    render_generation_settings,
    resolve_generation_settings,
)
from app.llm.outline import render_outline_context
from app.llm.style_contract import render_path_facts, render_story_facts
from app.models import (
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
    # (keep_chapters, include_settings, omit_source, summaries_on)
    rebuild_user: Callable[..., str] | None = field(default=None, repr=False)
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

    @property
    def total_chars(self) -> int:
        return len(self.system) + len(self.user)

    @property
    def total_estimated_tokens(self) -> int:
        return sum(estimate_tokens(block.text) for block in self.blocks)

    def manifest(self) -> list[dict[str, Any]]:
        return [block.as_dict() for block in self.blocks]

    def block(self, block_id: str) -> ContextBlock | None:
        return next((item for item in self.blocks if item.id == block_id), None)


def _node_label(path: list[Node], node_id: str | None) -> str:
    if not node_id:
        return "此前"
    for index, node in enumerate(path, start=1):
        if node.id == node_id:
            return f"节点{index}"
    return "此前"


def _fact_line(fact: NarrativeFact, path: list[Node]) -> str:
    starts = _node_label(path, fact.valid_from_node)
    evidence = f"；证据：{fact.evidence[:60]}" if fact.evidence else ""
    confidence = "（推断）" if fact.confidence == "inferred" else ""
    return (
        f"- {fact.subject_name}｜{fact.predicate}：{fact.value}"
        f"（自{starts}{confidence}{evidence}）"
    )


def render_fact_block(facts: list[NarrativeFact], path: list[Node]) -> str:
    if not facts:
        return ""
    lines = ["【叙事台账·事实｜当前节点有效】"]
    for fact in facts:
        lines.append(_fact_line(fact, path))
        # 证据原文：事实的 value 是压缩摘要，模型照抄摘要就会失真
        # （「积木被组成了帆船的样子」压成「组成巨大的帆船」，模型就会写成
        # 一艘真帆船）。附上原文让模型有据可依。
        if fact.evidence:
            lines.append(f"  原文证据：{fact.evidence[:120]}")
    return "\n".join(lines)


def _known_line(relation: CharacterRelation) -> str:
    known = load_json(relation.known_by_json) or {}
    if not known:
        return ""
    parts = [
        f"{name}{'知' if bool(value) else '不知'}"
        for name, value in known.items()
    ]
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
    """当前节点是否是这段关系的揭示场景。

    判定只用确定性信号：揭示/回收/转折事件、计划节点、关键词出现在当前节点。
    """
    names = {relation.a_name, relation.b_name}
    node_text = f"{node.title}\n{node.summary}\n{node.content or ''}"
    for event in events:
        if event.kind not in {"reveal", "payoff", "twist"}:
            continue
        keywords = _string_list(event.keywords_json)
        related = set(_string_list(event.related_json))
        matched = bool(related & names) or any(
            keyword and keyword in node_text for keyword in keywords
        )
        if not matched:
            continue
        if event.planned_reveal_node == node.id:
            return True
        if any(keyword in node.summary for keyword in keywords):
            return True
        if not keywords and related & names and event.planted_node == node.id:
            return True
    return False


def render_relation_block(
    relations: list[CharacterRelation],
    path: list[Node],
    *,
    events: list[NarrativeEvent] | None = None,
    node: Node | None = None,
) -> str:
    """演戏关系默认只注入表面关系；只有揭示场景才注入真实关系。"""
    if not relations:
        return ""
    lines = ["【叙事台账·关系｜当前节点有效】"]
    for relation in relations:
        parts = [f"- {relation.a_name} → {relation.b_name}"]
        if relation.surface:
            parts.append(f"表面：{relation.surface}")
        reveal = bool(node) and _is_reveal_context(
            relation, events or [], node
        )
        if relation.facade and not reveal:
            line = "｜".join(parts)
            line += _known_line(relation)
            line += "｜演戏中：是（真实关系已隐藏；禁止提前暴露）"
            lines.append(line)
            continue
        if relation.true_relation:
            parts.append(f"真实：{relation.true_relation}")
        line = "｜".join(parts) + _known_line(relation)
        if relation.facade and reveal:
            line += "｜本章为揭示场景：可以揭穿；写清证据与人物反应"
        lines.append(line)
    return "\n".join(lines)


def render_event_block(
    events: list[NarrativeEvent],
    path: list[Node],
    *,
    node: Node | None = None,
) -> str:
    """伏笔软提醒：到计划回收节点时提示「本章可考虑回收」，不硬性要求。"""
    if not events:
        return ""
    lines = ["【未回收伏笔与转折｜写前软提醒】"]
    indexes = {item.id: index for index, item in enumerate(path)}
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
            detail += f"｜埋设：{_node_label(path, event.planted_node)}"
        if event.planned_reveal_node:
            detail += (
                f"｜计划回收：{_node_label(path, event.planned_reveal_node)}"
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
                detail += f"（{event.defer_reason[:60]}）"
        lines.append(detail)
    return "\n".join(lines)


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


def _adjacent_text(chapters: list[str], keep: int) -> str:
    """保留最新 keep 章；keep=0 表示整块不注入。"""
    if keep <= 0 or not chapters:
        return ""
    chosen = chapters[-keep:]
    return f"【邻近全文｜前 {len(chosen)} 章】\n" + "\n\n".join(chosen)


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
    ("ledger_facts", "narrative_fact"),
    ("ledger_relations", "character_relation"),
    ("open_events", "narrative_event"),
    ("ledger_overlay", "ledger_patch"),
    ("outline", "outline_item"),
    ("chapter_summaries", "summary"),
    ("conversation_handoff", "conversation_handoff"),
    ("character_cards", "setting_item"),
    ("style_contract", "project"),
    ("current_node", "node"),
    ("intent", "request"),
    ("adjacent_chapters", "node_revision"),
    ("generation_settings", "generation_settings"),
)


_UNFILTERABLE_PARTS: frozenset[str] = frozenset({"current_node", "intent"})


def render_character_cards(
    session: Session, project: Project, node: Node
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
    if not rows:
        return "", []

    names = [item.name for item in rows]
    text_hints = " ".join(
        [node.title or "", node.summary or "", node.core or "", node.content or ""]
    )
    relevant = [
        item
        for item in rows
        if item.name and item.name in text_hints
    ]
    # 目标节点没点名任何人时，给全部人物卡（通常只有一两个主角）。
    chosen = relevant or rows[:3]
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
        refs.append({"type": "setting_item", "name": item.name})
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


def render_chapter_summaries(
    session: Session, active_path: list[Node], node: Node
) -> tuple[str, list[dict[str, Any]]]:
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
    older = prior[:-ADJACENT_CHAPTERS] if len(prior) > ADJACENT_CHAPTERS else []
    if not older:
        return "", []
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
    lines: list[str] = ["【前情摘要｜早期章节】"]
    refs: list[dict[str, Any]] = []
    for item in older:
        row = latest.get(item.id)
        if row is None:
            continue
        if row.source_hash != content_hash(item.content):
            # 双保险：状态是 active 但 hash 对不上（并发保存留下的窗口）。
            continue
        text = (row.summary or "").strip()
        if not text:
            continue
        lines.append(f"「{item.title}」{text}")
        refs.append(
            {
                "type": "node",
                "node_id": item.id,
                "title": item.title,
                "summary": True,
            }
        )
    if len(lines) == 1:
        return "", []
    return "\n".join(lines), refs


def _select_fit(
    *,
    chapters: list[str],
    settings_text: str,
    summaries_text: str,
    budget: int,
    allowed: dict[str, bool],
    pinned: set[str],
    extra_chars: int = 0,
) -> tuple[int, bool, bool, bool]:
    """按优先级决定「保留几章全文 / 带不带设置 / 带不带摘要」。

    丢弃顺序：最旧的全文 → 全部全文 → P3 设置 → 章节摘要。摘要排最后是因为
    它一章只有一两百字，却承载着早期章节的状态；先丢它等于把长篇的历史
    又一次清空。pin 的块在最后被拉回来，并如实标成「超预算」。

    返回 (keep, include_settings, summaries_on, over_budget)。
    """
    allow_adjacent = allowed.get("adjacent_chapters", True)
    allow_settings = allowed.get("generation_settings", True)
    allow_summaries = allowed.get("chapter_summaries", True)

    def chars(keep: int, include_settings: bool, summaries_on: bool) -> int:
        total = extra_chars
        if allow_adjacent:
            total += len(_adjacent_text(chapters, keep))
        if include_settings and allow_settings:
            total += len(settings_text)
        if summaries_on and allow_summaries:
            total += len(summaries_text)
        return total

    last = len(chapters) if allow_adjacent else 0
    choice: tuple[int, bool, bool] | None = None
    for keep in range(last, -1, -1):
        if chars(keep, True, True) <= budget:
            choice = (keep, True, True)
            break
    if choice is None:
        if chars(0, False, True) <= budget:
            choice = (0, False, True)
        else:
            choice = (0, False, False)
    keep_final, settings_final, summaries_final = choice
    # pin：作者明确要的块，预算让路；是否超预算如实回报。
    if allow_adjacent and "adjacent_chapters" in pinned:
        keep_final = len(chapters)
    if allow_settings and "generation_settings" in pinned:
        settings_final = True
    if allow_summaries and "chapter_summaries" in pinned:
        summaries_final = True
    over = chars(keep_final, settings_final, summaries_final) > budget
    return keep_final, settings_final, summaries_final, over


def build_content_context(
    *,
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
) -> ContentContext:
    """装配正文生成的 P0–P3 上下文；超过预算时按优先级降级。

    `overlay` 是方向补丁的一次性台账基线；传入时事实/关系/事件按补丁版本
    注入，并额外生成 `temporary=true` 的补丁块；不传时行为与旧版一致。

    `policy` 是本次 Run 的上下文策略（方案 §4.3 / §9.2）：先按来源硬过滤，
    再应用作者 pin/exclude，pin 不能把越界来源拉回来。不传时按
    `excluded_block_ids` 构造一个只排除、不越界的默认策略，保持旧调用点
    语义不变。
    """
    budget = budget_chars or get_settings().context_budget_chars
    resolved_settings = resolve_generation_settings(project, settings)
    valid_facts, valid_relations, open_events = ledger.collect_valid(
        session, project.id, active_path, node.id
    )
    if overlay is not None:
        valid_facts = overlay.apply_facts(valid_facts)
        valid_relations = overlay.apply_relations(valid_relations)
        open_events = overlay.apply_events(open_events)
    fact_text = render_fact_block(valid_facts, active_path)
    relation_text = render_relation_block(
        valid_relations,
        active_path,
        events=open_events,
        node=node,
    )
    event_text = render_event_block(open_events, active_path, node=node)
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
    ledger_block = "\n\n".join(
        part
        for part in (fact_text, relation_text, overlay_text, outline_text)
        if part
    )
    chapters, adjacent_revision = render_adjacent_chapters(active_path, node)
    chapter_nodes = render_adjacent_sources(active_path, node)
    settings_text = render_generation_settings(session, project, settings)
    # C2：更早章节的摘要（前 3 章全文之外），只取 active 且 hash 对得上的。
    summaries_text, summary_refs = render_chapter_summaries(
        session, active_path, node
    )
    # P0：人物设定（正文里此前完全没有人物信息来源）。
    character_cards_text, character_cards_refs = render_character_cards(
        session, project, node
    )
    # C1：策略判定先算好，user 与 manifest 都以此为准；pin 只覆盖预算。
    allowed = _policy_allowed(policy)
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
    path_id = path_id_of([item.id for item in active_path])

    def build_user_for(
        keep: int,
        include_settings: bool,
        omit_source: bool = False,
        summaries_on: bool = True,
    ) -> str:
        """按“保留最新 keep 章 + 是否带 P3 + 是否带摘要”重建 user prompt。

        策略判定在这里生效：被排除的部件一律不拼进来。user 与 blocks 必须
        同源，否则清单上写「已排除」、prompt 里却还在——那正是 C1 要消灭的
        那类漂移。
        """
        if not allowed.get("adjacent_chapters", True):
            keep = 0
        if not allowed.get("generation_settings", True):
            include_settings = False
        ledger_effective = "\n\n".join(
            part
            for block_id, part in (
                ("ledger_facts", fact_text),
                ("ledger_relations", relation_text),
                ("ledger_overlay", overlay_text),
                ("outline", outline_text),
                ("conversation_handoff", handoff_text or ""),
                ("character_cards", character_cards_text),
                (
                    "chapter_summaries",
                    summaries_text if summaries_on else "",
                ),
            )
            if part and allowed.get(block_id, True)
        )
        events_effective = event_text if allowed.get("open_events", True) else ""
        adjacent = _adjacent_text(chapters, keep)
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
            ledger_block=ledger_effective,
            adjacent_block=block,
            omit_source=omit_source,
            granularity=resolved_settings.granularity,
            include_style_contract=allowed.get("style_contract", True),
            length_hint=(length_low, length_high),
        )
        if include_settings:
            assembled = apply_generation_settings(
                assembled, session, project, settings
            )
        return assembled

    # 可删内容的取舍：最旧全文 → 全部全文 → P3 设置 → 章节摘要（最后丢）。
    selected_keep, include_settings, summaries_on, over_budget = _select_fit(
        chapters=chapters,
        settings_text=settings_text,
        summaries_text=summaries_text,
        budget=budget,
        allowed=allowed,
        pinned=pinned,
    )
    user = build_user_for(selected_keep, include_settings, False, summaries_on)
    adjacent_text = (
        _adjacent_text(chapters, selected_keep)
        if allowed.get("adjacent_chapters", True)
        else ""
    )
    allow_settings = allowed.get("generation_settings", True)
    allow_summaries = allowed.get("chapter_summaries", True)
    settings_dropped = allow_settings and bool(settings_text) and not include_settings
    adjacent_dropped = allowed.get("adjacent_chapters", True) and (
        selected_keep < len(chapters)
    )
    summaries_dropped = allow_summaries and bool(summaries_text) and not summaries_on
    degraded = (
        adjacent_dropped
        or settings_dropped
        or summaries_dropped
        or over_budget
    )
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
        include_style_contract=allowed.get("style_contract", True),
        length_hint=(length_low, length_high),
    )[0]

    path_facts_text = render_path_facts(active_path, node.id)
    story_facts_text = render_story_facts(project)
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

    def adjacency_refs(keep: int) -> list[dict[str, Any]]:
        chosen = chapter_nodes[-keep:] if keep > 0 else []
        return [
            {
                "type": "node",
                "node_id": item.id,
                "title": item.title,
                "revision": item.updated_at,
            }
            for item in chosen
        ]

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
            text=summaries_text,
            source="chapter_summaries",
            kind=KIND_SUMMARY,
            source_type="summary",
            path_id=path_id,
            dropped=summaries_dropped,
            reason=REASON_BUDGET if summaries_dropped else REASON_INCLUDED,
            source_refs=summary_refs,
        ),
        ContextBlock(
            id="adjacent_chapters",
            priority=2,
            label="前 3 章全文",
            text=adjacent_text,
            source="nodes",
            kind=KIND_CHAPTER_TEXT,
            source_type="node_revision",
            revision=adjacent_revision,
            dropped=adjacent_dropped,
            reason=REASON_BUDGET if adjacent_dropped else REASON_INCLUDED,
            truncated=adjacent_dropped,
            path_id=path_id,
            source_refs=adjacency_refs(selected_keep),
        ),
        ContextBlock(
            id="generation_settings",
            priority=3,
            label="本次参考与边界",
            text=settings_text,
            source="generation_settings",
            kind=KIND_SETTINGS,
            source_type="generation_settings",
            path_id=path_id,
            dropped=settings_dropped,
            reason=(
                REASON_BUDGET
                if settings_dropped
                else REASON_EMPTY
                if not settings_text
                else REASON_INCLUDED
            ),
            source_refs=[],
        ),
    ]
    if not summaries_text:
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

    return ContentContext(
        system=system,
        user=user,
        blocks=blocks,
        degraded=degraded,
        adjacent_chapters=chapters,
        settings_text=settings_text,
        removable_budget=budget,
        rebuild_user=build_user_for,
        path_id=path_id,
        target_node_id=node.id,
        policy=policy,
        chapter_summaries_text=summaries_text,
        policy_allowed=allowed,
        pinned=pinned,
        length_target=(length_low, length_high),
    )


def _apply_context_fit(
    context: ContentContext,
    keep: int,
    include_settings: bool,
    instruction: str,
    *,
    summaries_on: bool = True,
    allowed: dict[str, bool] | None = None,
) -> None:
    """把一次预算裁剪的结果写回 user 与 manifest。

    被策略排除的块一律不动：它的 reason 是 excluded_by_author /
    out_of_policy_scope，不能被「预算」改写成 dropped_by_budget，否则清单
    就成了「谁最后写的谁说了算」。
    """
    flags = allowed if allowed is not None else (context.policy_allowed or {})
    allow_adjacent = flags.get("adjacent_chapters", True)
    allow_settings = flags.get("generation_settings", True)
    allow_summaries = flags.get("chapter_summaries", True)
    adjacent = (
        _adjacent_text(context.adjacent_chapters, keep) if allow_adjacent else ""
    )
    settings_dropped = bool(context.settings_text) and not include_settings
    for block in context.blocks:
        if block.id == "adjacent_chapters":
            if not allow_adjacent:
                continue
            block.text = adjacent
            block.dropped = keep < len(context.adjacent_chapters)
        elif block.id == "generation_settings":
            if not allow_settings:
                continue
            block.dropped = settings_dropped
        elif block.id == "chapter_summaries":
            if not allow_summaries:
                continue
            block.dropped = not summaries_on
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
    if (
        keep < len(context.adjacent_chapters)
        or settings_dropped
        or not summaries_on
    ):
        for block in context.blocks:
            if block.id == "adjacent_chapters" and block.dropped and allow_adjacent:
                block.reason = REASON_BUDGET
            elif block.id == "generation_settings" and block.dropped and allow_settings:
                block.reason = REASON_BUDGET
            elif block.id == "chapter_summaries" and block.dropped and allow_summaries:
                block.reason = REASON_BUDGET
    context.degraded = (
        context.degraded
        or (allow_adjacent and keep < len(context.adjacent_chapters))
        or settings_dropped
        or not summaries_on
    )


def fit_context_user(
    context: ContentContext,
    instruction: str = "",
    *,
    omit_source: bool = False,
) -> str:
    """按同一预算重新裁剪并返回实际发送的 user；重写轮次必须调用。

    预算只统计可删内容（前 3 章 + P3 + 重写指令）；P0/P1 不计入。
    `omit_source=True` 时润色 prompt 不再重复注入正文（重写指令已含上一稿）。
    """
    extra = f"\n\n{instruction}" if instruction else ""
    sent_instruction = instruction
    if len(extra) > context.removable_budget:
        extra = (
            extra[: context.removable_budget]
            + "\n（重写指令超出预算，已截断）"
        )
        sent_instruction = extra.lstrip("\n")
        context.degraded = True
    allowed = context.policy_allowed or _policy_allowed(context.policy)
    keep, include_settings, summaries_on, over_budget = _select_fit(
        chapters=context.adjacent_chapters,
        settings_text=context.settings_text,
        summaries_text=context.chapter_summaries_text,
        budget=context.removable_budget,
        allowed=allowed,
        pinned=context.pinned,
        extra_chars=len(extra),
    )
    if context.rebuild_user is not None:
        base = context.rebuild_user(
            keep, include_settings, omit_source, summaries_on
        )
    else:
        base = context.user
    context.user = base + extra
    _apply_context_fit(
        context,
        keep,
        include_settings,
        sent_instruction,
        summaries_on=summaries_on,
        allowed=allowed,
    )
    context.degraded = (
        context.degraded
        or over_budget
        or (allowed.get("adjacent_chapters", True) and keep < len(context.adjacent_chapters))
        or (bool(context.settings_text) and not include_settings)
    )
    return context.user