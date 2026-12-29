"""长章节分段润色：短章单次、长章按段落分段后合并。

分段只做确定性切分，不调用模型；每段独立润色，段间用原文前 200 字
作为「仅供衔接、不要重复」的上下文，避免把上一段重复写进下一段。
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from app.llm.style_contract import (
    StyleContract,
    render_contract,
    render_final_reminder,
)

_LINE_RE = re.compile(r"[^\n]+(?:\n+|$)")
_SENTENCE_RE = re.compile(r"[^。！？!?…]*[。！？!?…]?", re.S)

# 单段润色输出不得低于本段原文的 80%；低于则重试一次，仍低则保留原文。
MIN_OUTPUT_RATIO = 0.8


@dataclass(frozen=True)
class PolishChunk:
    """一段待润色正文；`context_prefix` 只进提示词，不参与合并。"""

    index: int
    text: str
    start: int
    end: int
    context_prefix: str


def _sentence_spans(text: str, offset: int) -> list[tuple[int, int]]:
    spans: list[tuple[int, int]] = []
    for match in _SENTENCE_RE.finditer(text):
        if match.end() > match.start():
            spans.append((offset + match.start(), offset + match.end()))
    return spans or [(offset, offset + len(text))]


def _hard_spans(start: int, length: int, limit: int) -> list[tuple[int, int]]:
    return [
        (start + index, min(start + index + limit, start + length))
        for index in range(0, length, limit)
    ]


def split_long_text(
    text: str,
    *,
    chunk_chars: int = 2500,
    overlap_chars: int = 200,
) -> list[PolishChunk]:
    """把长正文切成互不重叠的块；覆盖原文，尽量不切断句子。

    `overlap_chars` 只用于生成每块的 `context_prefix`（上一段结尾），
    不重复进入块正文，合并时无需去重。
    """
    if not text:
        return []
    if chunk_chars <= 0:
        raise ValueError("chunk_chars 必须大于 0")
    overlap_chars = max(0, min(overlap_chars, chunk_chars))

    spans: list[tuple[int, int]] = []
    cursor = 0
    for match in _LINE_RE.finditer(text):
        if match.start() > cursor:
            spans.append((cursor, match.start()))
        line_start, line_end = match.start(), match.end()
        if line_end > line_start:
            line = text[line_start:line_end]
            if len(line) <= chunk_chars:
                spans.append((line_start, line_end))
            else:
                for start, end in _sentence_spans(line, line_start):
                    if end - start <= chunk_chars:
                        spans.append((start, end))
                    else:
                        spans.extend(
                            _hard_spans(start, end - start, chunk_chars)
                        )
        cursor = match.end()
    if cursor < len(text):
        spans.append((cursor, len(text)))

    chunks: list[tuple[int, int]] = []
    current_start: int | None = None
    current_end = 0
    for start, end in spans:
        if current_start is None:
            current_start, current_end = start, end
            continue
        if end - current_start <= chunk_chars:
            current_end = end
        else:
            chunks.append((current_start, current_end))
            current_start, current_end = start, end
    if current_start is not None:
        chunks.append((current_start, current_end))

    result: list[PolishChunk] = []
    for index, (start, end) in enumerate(chunks):
        prefix_start = max(0, start - overlap_chars)
        result.append(
            PolishChunk(
                index=index,
                text=text[start:end],
                start=start,
                end=end,
                context_prefix=text[prefix_start:start],
            )
        )
    return result


def build_long_polish_prompt(
    *,
    contract: StyleContract,
    relaxed_labels: list[str],
    chunk: PolishChunk,
    total: int,
    author_requirements: str = "",
) -> tuple[str, str]:
    """单段润色提示词：合同在 system，段正文 + 上一段结尾在 user。"""
    has_contract = (
        bool(contract.rules)
        or bool(contract.sample)
        or contract.primary != "未指定"
    )
    contract_block = (
        render_contract(contract, mode="content") if has_contract else ""
    )
    contract_part = (
        "本次写作必须服从下面的【文风合同】；它高于情节惯性、旧稿和一般写作习惯。\n\n"
        + contract_block
        + "\n\n"
        if has_contract
        else ""
    )
    system = (
        "你是中文小说写作助手，负责润色长章节的一个片段。"
        + contract_part
        + "【输出】只输出润色后的本段正文，不要标题、解释、Markdown 代码块或 JSON。"
    )
    exception_block = ""
    if relaxed_labels:
        exception_block = (
            "【本次例外】用户明确放宽以下规则："
            + "、".join(relaxed_labels)
            + "；这些规则本次不作为硬约束，其他合同仍然生效。\n\n"
        )
    context_block = ""
    if chunk.context_prefix.strip():
        context_block = (
            "【上一段结尾｜仅供衔接，不要重复】\n"
            + chunk.context_prefix
            + "\n\n"
        )
    reminder = (
        f"\n\n{render_final_reminder(contract)}" if contract.rules else ""
    )
    requirements = (
        f"【本次作者润色要求】\n{author_requirements.strip()}\n仅在不改事实和原文信息的前提下执行。\n\n"
        if author_requirements.strip() else ""
    )
    user = f"""{exception_block}{requirements}【本次任务】
润色下面这段长章节正文的第 {chunk.index + 1}/{total} 段。保持情节、人物、信息、视角、结尾和段落顺序不变；只改善语言与节奏；不新增事件、人物或信息，不把概述改成场景；不要重复上一段，也不要总结全文；遵守文风合同。

【篇幅要求】不得压缩、合并或删除段落；必须保留原文的事件、对白、动作与信息量；除删冗余外不减少内容；输出长度不得低于本段原文的 80%，目标与原文相当。“不扩写”指不增加原文没有的内容，不是压缩。

{context_block}【本段正文】
{chunk.text}{reminder}"""
    return system, user