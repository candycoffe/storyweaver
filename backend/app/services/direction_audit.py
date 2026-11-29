"""方向预检：对「写作方向」文本跑 5 项确定性检查（设计说明 12.11）。

方向是作者意图，不是已写正文。为避免把「不要写老周推门」「如果老周推门」
「他说老周推门」这类句子误报成正文冲突，方向模式先跳过：

- 否定/禁止句；
- 假设/条件句；
- 转述/引用/回忆句；
- 带对白的句子。

检查逻辑复用 `consistency_audit` 的词典与 5 项规则，不另造一套。
"""

from __future__ import annotations

import re

from app.models import Node, Project
from app.path_service import compute_active_path
from app.services import ledger
from app.services.consistency_audit import (
    Conflict,
    _check_dead_characters,
    _check_events,
    _check_knowledge,
    _check_location,
    _check_setting_hard_fields,
    _has_dialogue,
    load_entities,
)
from app.services.ledger_patch import LedgerOverlay

# 方向里出现这些词时，整句视为「说明不要写/不能写」，不当作正文预演。
NEGATION_MARKERS = (
    "不要",
    "别",
    "不准",
    "不许",
    "禁止",
    "避免",
    "不得",
    "不能",
    "无需",
    "不用",
    "切勿",
    "勿",
    "不写",
    "别写",
    "不要写",
    "没有",
    "并未",
    "不",
    "没",
    "未",
)
HYPOTHETICAL_MARKERS = (
    "如果",
    "假如",
    "假设",
    "要是",
    "若是",
    "万一",
    "也许",
    "或许",
    "可能",
    "想象",
    "设想",
    "是否",
    "要不要",
    "能不能",
    "会不会",
)
REPORTED_MARKERS = (
    "他说",
    "她说",
    "听说",
    "据说",
    "提到",
    "说到",
    "提到过",
    "转述",
    "声称",
    "表示",
    "写道",
    "写到",
    "描述",
    "回忆",
    "记得",
    "梦里",
)


def _direction_segments(direction: str) -> list[tuple[int, int, str]]:
    """按句号/逗号/分号切小句：否定只跳过它所在的小句，不吞掉整句方向。"""
    items: list[tuple[int, int, str]] = []
    for match in re.finditer(r"[^。！？!?；;，,\n]+[。！？!?；;，,]?", direction):
        segment = match.group().strip()
        if segment:
            items.append((match.start(), match.end(), segment))
    return items


def _is_skipped(sentence: str) -> bool:
    if _has_dialogue(sentence):
        return True
    if any(marker in sentence for marker in NEGATION_MARKERS):
        return True
    if any(marker in sentence for marker in HYPOTHETICAL_MARKERS):
        return True
    if any(marker in sentence for marker in REPORTED_MARKERS):
        return True
    return False


def audit_direction(
    session,
    project: Project,
    node: Node,
    direction: str,
    path: list[Node] | None = None,
    *,
    overlay: LedgerOverlay | None = None,
) -> list[Conflict]:
    """方向模式：跳过否定/假设/转述句后跑 5 项检查。"""
    if not (direction or "").strip():
        return []
    path = path if path is not None else compute_active_path(session, project.id)
    valid_facts, valid_relations, _ = ledger.collect_valid(
        session, project.id, path, node.id
    )
    all_events = ledger.list_events(session, project.id, include_recovered=True)
    if overlay is not None:
        valid_facts = overlay.apply_facts(valid_facts)
        valid_relations = overlay.apply_relations(valid_relations)
        all_events = overlay.apply_events(all_events)
    entities = load_entities(session, project.id, overlay=overlay)
    sentences = [
        item for item in _direction_segments(direction) if not _is_skipped(item[2])
    ]

    conflicts: list[Conflict] = []
    conflicts.extend(_check_dead_characters(sentences, entities, valid_facts))
    conflicts.extend(_check_knowledge(sentences, entities, valid_relations))
    conflicts.extend(_check_events(sentences, all_events))
    conflicts.extend(_check_location(sentences, entities, valid_facts))
    conflicts.extend(_check_setting_hard_fields(sentences, entities))
    if overlay is not None:
        conflicts = [
            item
            for item in conflicts
            if not overlay.allows(item.rule_id, item.entity)
        ]
    # 方向是意图说明，不是正文；同一规则+同一实体只提示一次，避免逐句刷屏。
    unique: list[Conflict] = []
    seen: set[tuple[str, str]] = set()
    for item in conflicts:
        key = (item.rule_id, item.entity)
        if key in seen:
            continue
        seen.add(key)
        unique.append(item)
    unique.sort(key=lambda item: (item.start, item.rule_id))
    return unique