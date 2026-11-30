"""大纲的提示词与渲染（设计说明 12.14）。

- 生成：读故事事实、标题/灵感与当前路径，列出整部故事的大纲（每条一句话）；
- 候选/开篇生成用的大纲块：全部条目 + 当前条 + 下一条；
- 正文生成用的「本章所属大纲」：当前条 + 下一条。

大纲是计划不是锁死：这里渲染的所有文字都只说明「朝哪走」，不进入冲突检测，
也不参与文风合同。这里只负责拼提示词，不读写数据库。
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from app.llm.style_contract import render_story_facts
from app.llm.story_bible import render_story_path
from app.models import Node, OutlineItem, Project
from app.schemas import OUTLINE_ITEM_MAX_CHARS

# 一次生成的目标条数：一条大纲由多个节点完成，10–20 条足够覆盖整部故事。
OUTLINE_TARGET_COUNT = 14
OUTLINE_MIN_COUNT = 3
OUTLINE_MAX_COUNT = 40
# 大纲输出很短；单独设上限，避免默认 8000 的输出预算被误用。
OUTLINE_MAX_OUTPUT_TOKENS = 4000

# 当前条已写了这么多节点时，提示模型优先进入下一条，避免故事一直卡在同一条大纲上。
OUTLINE_STALL_NODE_COUNT = 3

# 候选对大纲归属的报数。
OUTLINE_STEP_STAY = "stay"
OUTLINE_STEP_ADVANCE = "advance"

OUTLINE_BLOCK_HEADER = "【大纲｜整部故事的走向，每条一句话】"


def render_outline_block(
    items: list[OutlineItem],
    node_counts: Mapping[str, int],
    current_item: OutlineItem | None,
) -> str:
    """候选/开篇生成用的大纲块；没有大纲或没有当前条时返回空串。

    「已写 N 个节点」让模型知道走到哪了；「当前条」是下一步要围绕的内容，
    「下一条」只作预告，提醒模型不要提前把它写掉。
    当前条已展开较多节点时追加防卡住提示（真实模型冒烟时观察到候选倾向于一直 stay）。
    """
    if not items or current_item is None:
        return ""
    lines = [OUTLINE_BLOCK_HEADER]
    position = 0
    for index, item in enumerate(items):
        count = int(node_counts.get(item.id, 0))
        suffix = f"（已写 {count} 个节点）" if count else ""
        marker = ""
        if item.id == current_item.id:
            position = index
            marker = "  ← 当前条"
        lines.append(f"{index + 1}. {item.text}{suffix}{marker}")
    lines.append(f"【当前条要做到】{current_item.text}")
    if position + 1 < len(items):
        lines.append(f"【下一条】{items[position + 1].text}")
    else:
        lines.append("【下一条】没有；当前条已是最后一条，故事该在这里收束。")
    current_count = int(node_counts.get(current_item.id, 0))
    if current_count >= OUTLINE_STALL_NODE_COUNT and position + 1 < len(items):
        lines.append(
            f"【提示】当前条已经写了 {current_count} 个节点；"
            "除非它还有关键内容没写完，本章应进入下一条（advance）。"
        )
    return "\n".join(lines)


def render_outline_context(
    items: list[OutlineItem], current_item: OutlineItem
) -> str:
    """正文生成用的「本章所属大纲」；只给方向，不给写法。"""
    label = "当前条"
    following: OutlineItem | None = None
    for index, item in enumerate(items):
        if item.id == current_item.id:
            label = f"第 {index + 1} 条"
            following = items[index + 1] if index + 1 < len(items) else None
            break
    lines = [
        "【本章所属大纲｜计划，不是锁死】",
        f"{label}：{current_item.text}",
        f"下一条：{following.text}" if following is not None else "下一条：没有；本章之后故事该收束。",
        "本章推进这一条的内容；不必在本章写完它，也不要提前写下一条。",
    ]
    return "\n".join(lines)


def build_outline_prompt(
    *,
    project: Project,
    path: list[Node],
    instruction: str | None = None,
) -> tuple[str, str]:
    """返回 (system, user)：基于故事事实与当前路径，列出整部故事的大纲。"""
    system = (
        "你是中文故事的大纲策划助手。基于故事事实与已写内容，给出整部故事的大纲："
        "每条一句话，按从开头到结尾的顺序排列。只输出合法 JSON 对象，"
        "不要 Markdown 代码块或解释。"
    )
    inspiration = (project.inspiration or "").strip() or "（未填写）"
    theme = (project.theme or "").strip() or "（未填写）"
    path_context = render_story_path(path)
    user = f"""{render_story_facts(project)}

【项目设定】
标题：{project.title}
灵感/一句话故事：{inspiration}
主题：{theme}

{path_context.text}

大纲条数：{OUTLINE_TARGET_COUNT}（10–20 条为宜；故事很短可以少于 10 条）
附加指令：{instruction or '（无）'}

请输出 JSON：
{{"items": [{{"text": "一句话：发生什么", "node_orders": [1, 2]}}]}}

要求：
- 每条一句话（20–60 字），写清「发生什么」，从故事开头排到结尾；
- 已写内容对应的条目，要概括上方已写章节的实际内容；从第一个还没写到的位置往后才是新编的；
- 朝故事事实里的结局方向走；伏笔要埋在前、收在后；不要每一步都同一种升级；
- 不写情感、主题句和文笔要求，不展开细节；
- node_orders：当前路径上属于这一条的节点序号（从 1 起，对应上方「节点N」）；
  这一条还没有对应节点时为空数组；每个节点最多出现在一条里；不要给还没写到的条目硬塞节点；
- 一个已写章节如果同时覆盖了两条的内容，只把它归到它主要推进的那一条，另一条不要再写这个节点。"""
    return system, user


def render_repair_instruction(count: int) -> str:
    """条目不足时追加的补全要求；只补全一次。"""
    return (
        f"\n\n【补全要求】上次只返回 {count} 条有效大纲；"
        f"请重新输出 {OUTLINE_TARGET_COUNT} 条左右（至少 {OUTLINE_MIN_COUNT} 条）、"
        "从开头到结尾的完整大纲，每条一句话。"
    )


def clean_outline_text(raw: Any) -> str:
    """单条大纲：去首尾空白；超过上限时截断（调用方负责计入 warnings）。"""
    text = str(raw or "").strip()
    if len(text) > OUTLINE_ITEM_MAX_CHARS:
        text = text[:OUTLINE_ITEM_MAX_CHARS]
    return text


def normalize_step(raw: Any) -> str | None:
    """候选报数 → `stay` / `advance`；无法识别返回 None（调用方按 stay 并提示）。"""
    value = str(raw or "").strip().lower()
    if value == OUTLINE_STEP_ADVANCE:
        return OUTLINE_STEP_ADVANCE
    if value in ("", OUTLINE_STEP_STAY):
        return OUTLINE_STEP_STAY
    return None
