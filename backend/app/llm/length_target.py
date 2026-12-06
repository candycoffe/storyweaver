"""篇幅目标：按前几章的体量自适应（盲评暴露的问题）。

为什么不是固定字数：盲评里三份稿被要求写 1000–1800 字，而作者前 3 章是
430/752/647 字——模型服从命令只能注水，评分者判「啰嗦、无进展」是正确
判断。所以目标从「绝对配额」改成「前文体量 × 倍率」，并把「写满事件链
就收」写进提示词。

三条规则：
1. 基准是最近 5 章字数的**中位数**（不是平均：一个长章不该把后面全拉长）；
2. 粒度控制**相对倍率**（概述 0.5–0.7 / 场景 0.8–1.2 / 混合 0.7–1.0）；
3. 没有前文（第一章）时回退到原档位默认值，行为不变。
"""

from __future__ import annotations

import statistics

# 粒度的相对倍率。原文的绝对字数（400–700 等）降级为「没有前文时的默认值」。
GRANULARITY_RATIO: dict[str, tuple[float, float]] = {
    "summary": (0.5, 0.7),
    "scene": (0.8, 1.2),
    "mixed": (0.7, 1.0),
}

DEFAULT_RANGES: dict[str, tuple[int, int]] = {
    "summary": (400, 700),
    "scene": (1000, 1800),
    "mixed": (800, 1400),
}

# 基准取最近几章；太远的章节体量参考价值低。
SAMPLE_CHAPTERS = 5
# 再短就不是一章，是过场。
MIN_CHARS = 250
# 上限：不允许自适应把目标放大到前文的 2 倍以上。
MAX_RATIO = 2.0


def chapter_baseline(texts: list[str]) -> int | None:
    """最近几章正文字数的中位数；没有正文返回 None。"""
    lengths = [len((text or "").strip()) for text in texts if (text or "").strip()]
    if not lengths:
        return None
    sample = lengths[-SAMPLE_CHAPTERS:]
    return int(round(statistics.median(sample)))


def target_range(
    *,
    granularity: str,
    length_mode: str = "auto",
    fixed_chars: int | None = None,
    baseline: int | None = None,
) -> tuple[int, int]:
    """本次生成的目标字数区间。"""
    if length_mode == "fixed" and fixed_chars:
        center = max(MIN_CHARS, int(fixed_chars))
        return int(round(center * 0.9)), int(round(center * 1.1))
    ratio = GRANULARITY_RATIO.get(granularity, GRANULARITY_RATIO["scene"])
    if not baseline:
        return DEFAULT_RANGES.get(granularity, DEFAULT_RANGES["scene"])
    low = max(MIN_CHARS, int(round(baseline * ratio[0])))
    high = int(round(baseline * ratio[1]))
    high = max(high, low + 80)
    # 即便倍率表被改坏，也不允许超过前文的 2 倍。
    high = min(high, max(low + 80, int(round(baseline * MAX_RATIO))))
    return low, high


def describe(low: int, high: int) -> str:
    return f"{low}–{high} 字"
