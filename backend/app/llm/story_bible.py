"""故事事实的三套提示词（设计说明 12.13）。

- plan：无正文时重新规划，只读标题、灵感、内容边界、内容素材；
- sync：有正文时只从当前路径增补，旧值只作底稿与对比；
- audit：只审计手动改动过的字段，逐字段给正文证据与裁决建议。

这里只负责拼提示词与路径预算，不读写数据库。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from app.models import Node

STORY_BIBLE_FIELDS: tuple[str, ...] = (
    "logline",
    "characters",
    "world",
    "tone",
    "rules",
    "ending_direction",
)

STORY_BIBLE_FIELD_LABELS: dict[str, str] = {
    "logline": "一句话梗概",
    "characters": "人物与关系",
    "world": "世界 / 环境",
    "tone": "情绪基调",
    "rules": "世界规则",
    "ending_direction": "结局方向",
}

# 同步/审计读取当前路径正文的字符预算；超出后用「全部摘要 + 第一章 + 最近 3 章」。
STORY_BIBLE_TEXT_BUDGET = 8000
RECENT_FULL_CHAPTERS = 3


@dataclass
class StoryPathContext:
    """当前路径压成提示词后的文本与统计。"""

    text: str
    chapter_count: int
    content_chars: int
    full_content_chapters: int = 0
    omitted_chapters: int = 0
    body_sources: tuple[tuple[int, str], ...] = ()


def _clip(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[:limit]


def render_story_path(
    path: list[Node], budget: int = STORY_BIBLE_TEXT_BUDGET
) -> StoryPathContext:
    """把当前路径节点标题/事件/核心/正文压成可预算的文本。

    预算只计算正文；节点标题、事件、核心始终完整保留，保证「全部摘要」。
    总正文不超过预算时全部全文；超出时只放第一章 + 最近 3 章全文，
    其余章节只保留摘要。
    """
    if not path:
        return StoryPathContext(
            text="【当前路径】\n（当前路径没有节点）",
            chapter_count=0,
            content_chars=0,
        )

    contents = [(node.content or "").strip() for node in path]
    content_chars = sum(len(item) for item in contents)
    if content_chars <= budget:
        selected = set(range(len(path)))
    else:
        selected = {0}
        selected.update(range(max(0, len(path) - RECENT_FULL_CHAPTERS), len(path)))

    selected_list = sorted(selected)
    selected_chars = sum(len(contents[index]) for index in selected_list)
    share = None
    if selected_chars > budget and selected_list:
        share = max(1, budget // len(selected_list))

    lines = ["【当前路径】"]
    omitted = 0
    body_sources: list[tuple[int, str]] = []
    for index, node in enumerate(path):
        label = f"节点{index + 1}"
        lines.append(f"{label}｜id={node.id}")
        lines.append(f"标题：{node.title}")
        lines.append(f"事件：{node.summary}")
        if (node.core or "").strip():
            lines.append(f"核心：{node.core.strip()}")
        if index in selected:
            body = contents[index]
            included_body = body[:share] if share is not None else body
            if included_body:
                body_sources.append((index + 1, included_body))
            if share is not None and len(body) > share:
                body = included_body + "\n（本章正文超出同步预算，已截断）"
            lines.append(f"正文：\n{body or '（本章暂无正文）'}")
        else:
            omitted += 1
            lines.append("正文：（预算原因省略全文，只保留上方摘要）")
        lines.append("")

    return StoryPathContext(
        text="\n".join(lines).strip(),
        chapter_count=len(path),
        content_chars=content_chars,
        full_content_chapters=len(selected_list),
        omitted_chapters=omitted,
        body_sources=tuple(body_sources),
    )


def _bible_block(story_bible: dict[str, Any]) -> str:
    lines = []
    for field in STORY_BIBLE_FIELDS:
        value = str(story_bible.get(field) or "").strip()
        label = STORY_BIBLE_FIELD_LABELS[field]
        lines.append(f"{label}（{field}）：{_clip(value, 4000) if value else '（空）'}")
    return "\n".join(lines)


def build_story_bible_plan_prompt(
    *,
    title: str,
    inspiration: str | None,
    constraints: str | None,
    reference_text: str | None,
) -> tuple[str, str]:
    """无正文重新规划：只读标题、灵感、内容边界与内容素材。"""
    system = (
        "你是中文故事策划助手。根据项目标题、灵感和本次内容素材，"
        "重新规划一份可编辑的故事事实。故事事实只写故事里存在的世界、人物与"
        "剧情方向，不写文笔、视角、句法或描写方式。"
        "不要引用任何未在输入中出现的内容。只输出合法 JSON 对象，"
        "不要 Markdown 代码块或解释。"
    )
    user = f"""项目标题：{title}
灵感：{inspiration or '（未填写）'}
内容边界：{constraints or '（未填写）'}
内容素材：{reference_text or '（未填写）'}

请输出完整 JSON 对象，六个字段都必须有非空内容；即使输入较少，也要基于标题/灵感给出最小可行内容，不得留空：
- logline：一句话故事梗概
- characters：主要人物及关系
- world：世界 / 环境设定（只写环境、社会背景、时代氛围，不写世界内规则）
- tone：不超过 30 字的情绪基调，只写氛围
- rules：故事世界内的规则或限制（如设定、能力、禁忌；不写写作规则）
- ending_direction：结局方向（不要写死具体结局）

要求：中文；只依据上方输入重新规划；六个字段都必须非空；不要写“白描 / 中长句 / 镜头 / 构图”等写法说明。"""
    return system, user


def build_story_bible_sync_prompt(
    path: list[Node],
    current_bible: dict[str, Any],
    *,
    budget: int = STORY_BIBLE_TEXT_BUDGET,
) -> tuple[str, str, StoryPathContext]:
    """有正文时只从当前路径增补；旧值只作底稿。"""
    context = render_story_path(path, budget)
    system = (
        "你是中文故事事实同步助手。只从作者已确认的当前路径章节中，"
        "找出「故事事实」里还没有、但正文有明确证据的新内容，并追加到对应字段。"
        "你不改写、不删除旧内容，不裁决正文与旧设定的冲突，也不写文笔或写作指令。"
        "只输出合法 JSON 对象，不要 Markdown 代码块或解释。"
    )
    user = f"""{context.text}

【已有故事事实｜仅作底稿与对比，不是本次事实来源】
{_bible_block(current_bible)}

【同步规则】
- characters / world / rules：只追加正文有证据、旧值没有的内容；旧内容原样保留，不重写、不删除。
- logline / tone：旧值非空就保留；只有旧值为空时才用正文补。
- ending_direction：保留；正文没写到结局就不补，additions 里不要出现这个字段。
- 正文与旧值不一致时不要修改旧值，也不要在 additions 里裁决；留给作者手动处理。
- additions 只放「新增部分」的原文，不要重复旧值；没有新内容就返回空对象。
- 每个有增补的字段都必须在 evidence 里逐字引用实际给出的正文原句；标题、事件、核心、摘要、旧故事事实或单独节点编号都不是正文证据。

请输出 JSON：
{{"additions": {{"characters": "只写新增内容", "world": "只写新增内容", "rules": "只写新增内容"}},
  "evidence": {{"characters": "正文逐字原句", "world": "…", "rules": "…"}},
  "no_changes": false}}
允许 additions 为空对象 {{}}；没有可补充的新事实时 no_changes 为 true。"""
    return system, user, context


def build_story_bible_audit_prompt(
    path: list[Node],
    old_bible: dict[str, Any],
    changed_fields: dict[str, str],
    *,
    budget: int = STORY_BIBLE_TEXT_BUDGET,
) -> tuple[str, str, StoryPathContext]:
    """有正文、手动改故事事实：只审计改动字段。"""
    context = render_story_path(path, budget)
    system = (
        "你是中文故事事实冲突审计助手。读者已手动修改故事事实，"
        "你要逐字段判断新值是否与当前路径正文冲突，并给出正文证据。"
        "你不修改数据库，也不重写正文。只输出合法 JSON 对象，"
        "不要 Markdown 代码块或解释。"
    )
    changed_lines = []
    for field in STORY_BIBLE_FIELDS:
        if field not in changed_fields:
            continue
        old_value = str(old_bible.get(field) or "").strip()
        new_value = str(changed_fields.get(field) or "").strip()
        changed_lines.append(
            f"- 字段：{field}（{STORY_BIBLE_FIELD_LABELS[field]}）\n"
            f"  旧值：{old_value or '（空）'}\n"
            f"  新值：{new_value}"
        )
    user = f"""{context.text}

【待审计字段｜只审计这些，其他字段不要判断】
{chr(10).join(changed_lines) if changed_lines else '（无）'}

【裁决类型】
- no_conflict：正文没有直接矛盾，或正文没写到这个字段。
- text_wins：正文明确写了不同的事实，新值应按正文修正；suggested_value 给出修正后的字段全文。
- retcon：新值是有意重设，只从当前节点起生效；旧章节保留旧设定。
- plan：新值是计划、伏笔或尚未发生的事，不应当作既成事实。
- uncertain：证据不足，需要作者决定。

请输出 JSON：
{{"fields": [
  {{"field": "characters", "verdict": "no_conflict", "reason": "…",
    "evidence": "正文原句", "evidence_node_id": "节点id", "suggested_value": null}}
]}}
要求：
- 每个待审计字段都必须有且只有一条结果；
- verdict 只能是上述五种；
- text_wins 必须给 suggested_value；
- 除 no_conflict 外，必须给 evidence 与 evidence_node_id（从上方路径的 id 复制）。"""
    return system, user, context