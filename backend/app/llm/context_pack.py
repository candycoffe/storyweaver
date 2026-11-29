"""ContextPack 装配（设计说明 12.4）。

优先级与压缩顺序：

- P0：意图/方向/禁令、当前节点、有效事实、关系（永不压缩）；
- P1：文风合同、未回收伏笔与转折（最后丢弃）；
- P2：当前节点 + 前 3 章全文；
- P3：参考资料、未命中设定卡等生成设置。

超限先丢 P3，再丢 P2；P0+P1 仍超 → `CONTEXT_OVERFLOW`，不静默截断。
每次装配输出 `context_manifest`（每块 chars/source/revision），可追溯。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from sqlalchemy.orm import Session

from app.config import get_settings
from app.errors import AppError
from app.llm.context import build_content_prompt
from app.llm.generation_settings import (
    apply_generation_settings,
    render_generation_settings,
)
from app.llm.style_contract import render_path_facts, render_story_facts
from app.models import CharacterRelation, NarrativeEvent, NarrativeFact, Node, Project
from app.schemas import GenerationSettings, load_json, load_json_value
from app.services import ledger
from app.services.ledger_patch import LedgerOverlay

ADJACENT_CHAPTERS = 3


@dataclass
class ContextBlock:
    """一个可追溯的上下文块。"""

    id: str
    priority: int
    label: str
    text: str
    source: str
    revision: str | None = None
    dropped: bool = False
    # 生成期台账补丁块：只对本次生效，预览与排查时与正式台账区分。
    temporary: bool = False

    def as_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "priority": self.priority,
            "label": self.label,
            "chars": len(self.text),
            "source": self.source,
            "revision": self.revision,
            "dropped": self.dropped,
            "temporary": self.temporary,
        }


@dataclass
class ContentContext:
    """最终 prompt + 块清单 + 是否降级。"""

    system: str
    user: str
    blocks: list[ContextBlock] = field(default_factory=list)
    degraded: bool = False

    @property
    def total_chars(self) -> int:
        return len(self.system) + len(self.user)

    def manifest(self) -> list[dict[str, Any]]:
        return [block.as_dict() for block in self.blocks]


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
    lines.extend(_fact_line(fact, path) for fact in facts)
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


def render_adjacent_block(
    active_path: list[Node], node: Node
) -> tuple[str, str | None]:
    """P2：当前节点之前的最近 3 章全文。返回 (text, revision)。"""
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
        return "", None
    sections = []
    for item in prior:
        sections.append(f"{item.title}\n{item.content.strip()}")
    text = f"【邻近全文｜前 {len(prior)} 章】\n" + "\n\n".join(sections)
    revision = prior[-1].updated_at
    return text, revision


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
) -> ContentContext:
    """装配正文生成的 P0–P3 上下文；超过预算时按优先级降级。

    `overlay` 是方向补丁的一次性台账基线；传入时事实/关系/事件按补丁版本
    注入，并额外生成 `temporary=true` 的补丁块；不传时行为与旧版一致。
    """
    budget = budget_chars or get_settings().context_budget_chars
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
    ledger_block = "\n\n".join(
        part
        for part in (fact_text, relation_text, overlay_text)
        if part
    )
    adjacent_text, adjacent_revision = render_adjacent_block(active_path, node)

    extra_block = "\n\n".join(
        part for part in (event_text, adjacent_text) if part
    )

    def build_user(
        *,
        include_adjacent: bool,
        include_settings: bool,
    ) -> str:
        block = "\n\n".join(
            part
            for part in (
                event_text,
                adjacent_text if include_adjacent else "",
            )
            if part
        )
        _, assembled = build_content_prompt(
            project=project,
            node=node,
            active_path=active_path,
            mode=mode,
            instruction=instruction,
            direction=direction,
            relaxed_rule_ids=relaxed_rule_ids,
            ledger_block=ledger_block,
            adjacent_block=block,
        )
        if include_settings:
            assembled = apply_generation_settings(
                assembled, session, project, settings
            )
        return assembled

    settings_text = render_generation_settings(session, project, settings)
    settings_present = bool(settings_text)
    adjacent_present = bool(adjacent_text)
    settings_dropped = False
    adjacent_dropped = False
    system = build_content_prompt(
        project=project,
        node=node,
        active_path=active_path,
        mode=mode,
        instruction=instruction,
        direction=direction,
        relaxed_rule_ids=relaxed_rule_ids,
        ledger_block=ledger_block,
        adjacent_block=extra_block,
    )[0]
    user = build_user(
        include_adjacent=adjacent_present,
        include_settings=settings_present,
    )
    degraded = False

    if len(system) + len(user) > budget and settings_present:
        degraded = True
        settings_dropped = True
        user = build_user(
            include_adjacent=adjacent_present,
            include_settings=False,
        )

    if len(system) + len(user) > budget and adjacent_present:
        degraded = True
        adjacent_dropped = True
        user = build_user(
            include_adjacent=False,
            include_settings=False,
        )

    if len(system) + len(user) > budget:
        raise AppError(
            422,
            "CONTEXT_OVERFLOW",
            (
                f"上下文 {len(system) + len(user)} 字符，超过预算 {budget}；"
                "请拆分任务或减少参考材料。"
            ),
            False,
        )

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

    blocks = [
        ContextBlock(
            id="story_facts",
            priority=0,
            label="故事事实",
            text=story_facts_text,
            source="story_bible",
            revision=project.updated_at,
        ),
        ContextBlock(
            id="path_facts",
            priority=0,
            label="当前路径摘要",
            text=path_facts_text,
            source="nodes",
            revision=node.updated_at,
        ),
        ContextBlock(
            id="ledger_facts",
            priority=0,
            label="有效事实",
            text=fact_text,
            source="narrative_facts",
        ),
        ContextBlock(
            id="ledger_relations",
            priority=0,
            label="人物关系",
            text=relation_text,
            source="character_relations",
        ),
        ContextBlock(
            id="open_events",
            priority=1,
            label="未回收伏笔与转折",
            text=event_text,
            source="narrative_events",
        ),
        ContextBlock(
            id="style_contract",
            priority=1,
            label="文风合同",
            text=system,
            source="writing_style",
            revision=project.updated_at,
        ),
        ContextBlock(
            id="current_node",
            priority=0,
            label="当前节点",
            text=node_text,
            source="nodes",
            revision=node.updated_at,
        ),
        ContextBlock(
            id="intent",
            priority=0,
            label="本次意图/方向/禁令",
            text=intent_text,
            source="request",
        ),
        ContextBlock(
            id="adjacent_chapters",
            priority=2,
            label="前 3 章全文",
            text=adjacent_text,
            source="nodes",
            revision=adjacent_revision,
            dropped=adjacent_dropped,
        ),
        ContextBlock(
            id="generation_settings",
            priority=3,
            label="本次参考与边界",
            text=settings_text,
            source="generation_settings",
            dropped=settings_dropped,
        ),
    ]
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
                temporary=True,
            ),
        )
    return ContentContext(
        system=system,
        user=user,
        blocks=blocks,
        degraded=degraded,
    )