"""正文生成和重写共用的可裁剪预算。每份摘要连同来源一起取舍。"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from app.llm.context_manifest import (
    ContextBlock, REASON_BUDGET, REASON_EMPTY, REASON_INCLUDED, REASON_TRUNCATED,
)

SUMMARY_HEADER = "【前情摘要｜早期章节】"


def _adjacent_text(chapters: list[str], keep: int) -> str:
    """保留最新 keep 章；keep=0 表示整块不注入。"""
    if keep <= 0 or not chapters:
        return ""
    chosen = chapters[-keep:]
    return f"【邻近全文｜前 {len(chosen)} 章】\n" + "\n\n".join(chosen)


@dataclass(frozen=True)
class Summary:
    text: str
    ref: dict[str, Any]


def summary_text(rows: list[Summary]) -> str:
    if not rows:
        return ""
    return "\n".join([SUMMARY_HEADER, *(row.text for row in rows)])


def _terms(text: str) -> set[str]:
    # 相邻双字覆盖人名、地点和物件，避免把单个高频字当成关联。
    return {
        word[i:i + 2]
        for word in re.findall(r"\w+", text.lower())
        for i in range(len(word) - 1)
    }


def _pick_summaries(rows: list[Summary], available: int, hints: str) -> list[Summary]:
    remaining = available - len(SUMMARY_HEADER)
    if remaining <= 0:
        return []
    if sum(len(row.text) + 1 for row in rows) <= remaining:
        return rows
    terms = _terms(hints)
    # 优先保留最近的几章，再按与本章目标的重合度选择，最后恢复原时间顺序。
    def priority(i: int) -> tuple[bool, int, int]:
        return i >= len(rows) - 3, len(_terms(rows[i].text) & terms), i

    chosen = []
    for i in sorted(range(len(rows)), key=priority, reverse=True):
        cost = len(rows[i].text) + 1
        if cost <= remaining:
            chosen.append(i)
            remaining -= cost
    return [rows[i] for i in sorted(chosen)]


@dataclass(frozen=True)
class Fit:
    adjacent: str
    adjacent_refs: list[dict[str, Any]]
    summaries: str
    summary_refs: list[dict[str, Any]]
    include_settings: bool
    partial_chapters: bool
    partial_summaries: bool
    over_budget: bool
    reference_text: str | None = field(default=None, kw_only=True)
    reference_refs: tuple = field(default=(), kw_only=True)

    def update_manifest(self, blocks: list[ContextBlock], allowed: dict[str, bool]) -> bool:
        degraded = self.over_budget
        for block in blocks:
            if not allowed.get(block.id, True):
                continue
            if block.id == "adjacent_chapters":
                block.text, block.source_refs = self.adjacent, self.adjacent_refs
                partial = self.partial_chapters
            elif block.id == "chapter_summaries":
                block.text, block.source_refs = self.summaries, self.summary_refs
                partial = self.partial_summaries
            elif block.id == "generation_settings":
                if self.reference_text is not None:
                    block.text = self.reference_text
                    block.source_refs = list(self.reference_refs) if self.include_settings else []
                partial = bool(block.text) and not self.include_settings
            else:
                continue
            block.dropped = partial and (not block.text or block.id == "generation_settings")
            block.truncated = partial and not block.dropped
            if block.dropped:
                block.reason = REASON_BUDGET
            elif block.truncated:
                block.reason = REASON_TRUNCATED
            else:
                block.reason = REASON_INCLUDED if block.text else REASON_EMPTY
            degraded |= partial
        return degraded


def select_fit(
    *,
    chapters: list[str],
    chapter_refs: list[dict[str, Any]],
    rows: list[Summary],
    hints: str,
    settings_text: str,
    budget: int,
    allowed: dict[str, bool],
    pinned: set[str],
) -> Fit:
    """先扣固定项，优先承接上一章，再安排参考资料、邻近章节和相关摘要。"""
    if not allowed.get("adjacent_chapters", True):
        chapters = []
    if not allowed.get("chapter_summaries", True):
        rows = []
    settings_allowed = allowed.get("generation_settings", True)
    include_settings = settings_allowed and "generation_settings" in pinned
    remaining = budget - (len(settings_text) if include_settings else 0)
    summaries_fixed = "chapter_summaries" in pinned
    if summaries_fixed:
        remaining -= len(summary_text(rows))
    fixed = "adjacent_chapters" in pinned
    def render_adjacent(keep):
        rendered=_adjacent_text(chapters,keep)
        if keep and any(r.get("partial") for r in chapter_refs[-keep:]):
            rendered=rendered.replace(rendered.split("\n",1)[0],"【邻近原文｜节选】",1)
        return rendered
    keep = len(chapters) if fixed else min(1, len(chapters))
    adjacent = render_adjacent(keep)
    if not fixed and len(adjacent) > remaining:
        # 不足一章时取结尾，明确标记截断，不把残段当完整章节。
        prefix = "【上一章结尾｜节选】\n"
        if remaining >= len(prefix) + 128:
            adjacent = prefix + chapters[-1][-(remaining - len(prefix)):]
        else:
            adjacent, keep = "", 0
    remaining -= len(adjacent)
    if settings_allowed and not include_settings and len(settings_text) <= remaining:
        include_settings = True
        remaining -= len(settings_text)
    if not fixed and keep:
        # 摘要很多时留出一小部分空间，避免整卷历史被邻近大章挤掉。
        reserve = 0 if summaries_fixed else min(len(summary_text(rows)), remaining // 4)
        for count in range(len(chapters), keep, -1):
            candidate = render_adjacent(count)
            cost = len(candidate) - len(adjacent)
            if cost <= remaining - reserve:
                adjacent, keep = candidate, count
                remaining -= cost
                break
    chosen = rows if summaries_fixed else _pick_summaries(rows, remaining, hints)
    actual_refs = [dict(ref) for ref in chapter_refs[-keep:]] if keep else []
    if len(actual_refs)==1 and adjacent.startswith("【上一章结尾｜节选】") and "end" in actual_refs[0]:
        tail=adjacent.split("\n",1)[-1]
        ref=actual_refs[0]
        ref["start"]=max(ref.get("start",0),ref["end"]-len(tail))
        ref["partial"]=True
    return Fit(
        adjacent=adjacent,
        adjacent_refs=actual_refs,
        summaries=summary_text(chosen),
        summary_refs=[row.ref for row in chosen],
        include_settings=include_settings,
        partial_chapters=keep < len(chapters) or adjacent != render_adjacent(keep) or any(r.get("partial") for r in actual_refs),
        partial_summaries=len(chosen) < len(rows),
        over_budget=remaining < 0,
    )
