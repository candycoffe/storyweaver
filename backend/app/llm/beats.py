"""节拍卡的生成提示词（方案 §3.3）。

只规划、不驱动生成：这里产出的文字是「这一章要发生什么」的清单，
不进正文 prompt，也不参与冲突检测或质量门禁——它是作者自己的草稿纸。
"""

from __future__ import annotations

from app.llm.style_contract import render_story_facts
from app.models import Node, Project
from app.schemas import BEAT_ITEMS_MAX_COUNT, BEAT_KINDS

# 一次生成的节拍条数：一章 3–6 条足够，再密就变成写作提纲了。
BEATS_TARGET_COUNT = 4
BEATS_MIN_COUNT = 2
# 节拍输出很短，单独设上限，避免默认输出预算被误用。
BEATS_MAX_OUTPUT_TOKENS = 2000

def build_beats_prompt(
    *,
    project: Project,
    node: Node,
    active_path: list[Node],
    instruction: str | None = None,
    existing: list[str] | None = None,
) -> tuple[str, str]:
    """返回 (system, user)：针对当前节点，给出这一章的节拍清单。"""
    system = (
        "你是中文故事的节拍策划助手。节拍是作者自己用的规划清单："
        "写这一章要发生什么，不是正文，也不是文笔要求。"
        "只输出合法 JSON 对象，不要 Markdown 代码块或解释。"
    )
    inspiration = (project.inspiration or "").strip() or "（未填写）"
    theme = (project.theme or "").strip() or "（未填写）"
    previous = [item.title for item in active_path[:-1][-2:]]
    lines = [
        render_story_facts(project),
        "",
        "【项目设定】",
        f"标题：{project.title}",
        f"灵感/一句话故事：{inspiration}",
        f"主题：{theme}",
        "",
        "【本章】",
        f"标题：{node.title}",
        f"一句话事件：{node.summary}",
        f"核心：{node.core or '（未填写）'}",
    ]
    content = (node.content or "").strip()
    if content:
        lines.append(f"已有正文（前 300 字）：{content[:300]}")
    if previous:
        lines.append(f"前几章：{'、'.join(previous)}")
    if existing:
        lines.append(f"本章已有的节拍卡（不要重复）：{'；'.join(existing)}")
    lines += [
        "",
        f"节拍条数：{BEATS_TARGET_COUNT}（2–6 条为宜，上限 {BEAT_ITEMS_MAX_COUNT}）",
        f"附加指令：{instruction or '（无）'}",
        "",
        '请输出 JSON：{"items": [{"kind": "scene", "title": "一句话", "detail": "可选补充"}]}',
        "",
        "要求：",
        "- kind 只能取 scene（场景）/ beat（节拍）/ info（信息）/ turn（转折）/ conflict（冲突）/ hook（钩子）；",
        "- title 是这一拍要发生什么，20 字以内；detail 最多 30 字，可留空；",
        "- 按这一章的推进顺序排列，从开场到收束；",
        "- 不写正文句子、不写文笔要求、不写主题总结；",
        "- 不要和本章已有的节拍卡重复；",
    ]
    return system, "\n".join(lines)
