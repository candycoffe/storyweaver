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

from sqlalchemy.orm import Session

from app.config import get_settings
from app.llm.context import build_content_prompt
from app.llm.context_manifest import (
    KIND_CANON,
    KIND_CHAPTER_TEXT,
    KIND_INTENT,
    KIND_LEDGER,
    KIND_OUTLINE,
    KIND_OVERLAY,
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
    estimate_tokens,
    path_id_of,
)
from app.llm.generation_settings import (
    apply_generation_settings,
    render_generation_settings,
    resolve_generation_settings,
)
from app.llm.outline import render_outline_context
from app.llm.style_contract import render_path_facts, render_story_facts
from app.models import CharacterRelation, NarrativeEvent, NarrativeFact, Node, Project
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
    rebuild_user: Callable[[int, bool, bool], str] | None = field(
        default=None, repr=False
    )
    # 装配时固定的路径标识与目标节点；快照据此判断"同一条分支"。
    path_id: str | None = None
    target_node_id: str | None = None
    # 本次装配实际使用的策略；None 表示走旧调用路径（无来源硬过滤）。
    policy: ContextPolicy | None = None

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
    path_id = path_id_of([item.id for item in active_path])

    def build_user_for(
        keep: int, include_settings: bool, omit_source: bool = False
    ) -> str:
        """按“保留最新 keep 章 + 是否带 P3”重建 user prompt。"""
        adjacent = _adjacent_text(chapters, keep)
        block = "\n\n".join(
            part for part in (event_text, adjacent) if part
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
            omit_source=omit_source,
            granularity=resolved_settings.granularity,
        )
        if include_settings:
            assembled = apply_generation_settings(
                assembled, session, project, settings
            )
        return assembled

    def removable_chars(keep: int, include_settings: bool) -> int:
        """预算只统计可删内容：前 3 章 + P3 设置。"""
        return len(_adjacent_text(chapters, keep)) + (
            len(settings_text) if include_settings else 0
        )

    # 先删最旧章（keep 从大到小），全部删完再丢 P3；P0/P1 不计入预算。
    selected_keep = 0
    include_settings = False
    for keep in range(len(chapters), -1, -1):
        if removable_chars(keep, True) <= budget:
            selected_keep, include_settings = keep, True
            break
    user = build_user_for(selected_keep, include_settings)
    adjacent_text = _adjacent_text(chapters, selected_keep)
    settings_dropped = bool(settings_text) and not include_settings
    adjacent_dropped = selected_keep < len(chapters)
    degraded = adjacent_dropped or settings_dropped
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
    )


def _apply_context_fit(
    context: ContentContext,
    keep: int,
    include_settings: bool,
    instruction: str,
) -> None:
    """把一次预算裁剪的结果写回 user 与 manifest。"""
    adjacent = _adjacent_text(context.adjacent_chapters, keep)
    settings_dropped = bool(context.settings_text) and not include_settings
    for block in context.blocks:
        if block.id == "adjacent_chapters":
            block.text = adjacent
            block.dropped = keep < len(context.adjacent_chapters)
        elif block.id == "generation_settings":
            block.dropped = settings_dropped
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
    if keep < len(context.adjacent_chapters) or settings_dropped:
        for block in context.blocks:
            if block.id == "adjacent_chapters" and block.dropped:
                block.reason = REASON_BUDGET
            elif block.id == "generation_settings" and block.dropped:
                block.reason = REASON_BUDGET
    context.degraded = (
        context.degraded
        or keep < len(context.adjacent_chapters)
        or settings_dropped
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
    keep = 0
    include_settings = False
    for candidate in range(len(context.adjacent_chapters), -1, -1):
        removable = len(_adjacent_text(context.adjacent_chapters, candidate))
        removable += len(context.settings_text)
        if removable + len(extra) <= context.removable_budget:
            keep, include_settings = candidate, True
            break
    if not include_settings:
        # 所有章节都删完仍不够时，才丢 P3。
        if len(context.settings_text) + len(extra) <= context.removable_budget:
            keep, include_settings = 0, True
        else:
            keep, include_settings = 0, False
    if context.rebuild_user is not None:
        base = context.rebuild_user(keep, include_settings, omit_source)
    else:
        base = context.user
    context.user = base + extra
    _apply_context_fit(context, keep, include_settings, sent_instruction)
    return context.user