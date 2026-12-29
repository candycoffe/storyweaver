"""面向生成任务的确定性相关性筛选；不调用模型，不修改作者数据。"""
from __future__ import annotations
import re
from collections.abc import Callable, Sequence
from typing import TypeVar

T = TypeVar("T")

def _bigrams(text: str) -> set[str]:
    return {word[i:i + 2] for word in re.findall(r"\w+", text.lower()) for i in range(len(word) - 1)}

def rank_evidence(rows: Sequence[T], render: Callable[[list[T]], str], hints: str,
                  budget: int, priority: Callable[[T], int]) -> list[T]:
    """整条取舍，优先明确相关及关键词、再按近因；不截断事实的半句话。"""
    original = list(rows)
    if len(render(original)) <= budget:
        return original
    hints_terms = _bigrams(hints)
    rendered = [render([row]) for row in original]
    order = sorted(range(len(original)), key=lambda i: (
        priority(original[i]), len(_bigrams(rendered[i]) & hints_terms), i
    ), reverse=True)
    chosen: list[int] = []
    seen: set[str] = set()
    for i in order:
        if not rendered[i] or rendered[i] in seen:
            continue
        trial = sorted([*chosen, i])
        if len(render([original[j] for j in trial])) <= budget:
            seen.add(rendered[i])
            chosen = trial
    return [original[i] for i in chosen]
