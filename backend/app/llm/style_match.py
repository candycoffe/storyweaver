"""AI 文风匹配：读参考片段，给 7 个板块推荐 + 禁止项新增 + 500 字样例。

这一层只做两件事：
1. 把选项字典、当前选择和参考片段拼成提示词；
2. 校验模型返回：板块是否齐全、推荐是否在候选内、组合是否冲突、样例是否逐字来自片段。
"""

from __future__ import annotations

from typing import Any

from app.llm.style_options import (
    BOARDS,
    CONFLICT_PAIRS,
    PROHIBITIONS,
    conflict_messages,
    option_for,
)
from app.models import Project
from app.schemas import StyleProfileMatchRequest

MAX_MATCH_SAMPLE = 500
MAX_MATCH_REFERENCE = 3000


def _board_catalog() -> str:
    lines: list[str] = []
    for board in BOARDS:
        lines.append(f"{board.label}（board_id={board.id}，{board.kind}）")
        for option in board.options:
            lines.append(f"- {option.label}｜{option.prompt}")
        lines.append("")
    return "\n".join(lines).strip()


def _prohibition_catalog() -> str:
    return "\n".join(f"- {item.label}｜{item.prompt}" for item in PROHIBITIONS)


def _conflict_catalog() -> str:
    return "\n".join(
        f"- {left} 与 {right} 不可同时选择：{reason}"
        for left, right, reason in CONFLICT_PAIRS
    )


def _current_profile(payload: StyleProfileMatchRequest) -> str:
    lines: list[str] = []
    for board in BOARDS:
        label = payload.profile.get(board.id, "")
        lines.append(f"- {board.label}：{label or '（未选）'}")
    lines.append(
        "- 禁止项：" + ("、".join(payload.prohibitions) if payload.prohibitions else "（无）")
    )
    return "\n".join(lines)


def build_style_match_prompt(
    project: Project,
    payload: StyleProfileMatchRequest,
    *,
    extra_instruction: str | None = None,
) -> tuple[str, str]:
    system = (
        "你是中文小说文风策划助手。你只提炼文风，不写剧情、不评论故事。"
        "只输出合法 JSON 对象，不要 Markdown 代码块或解释。"
    )
    reference = payload.reference.strip()[:MAX_MATCH_REFERENCE]
    user = f"""项目标题：{project.title}
灵感/一句话故事：{project.inspiration or '（未填写）'}
主题：{project.theme or '（未填写）'}

当前选择：
{_current_profile(payload)}

参考片段（唯一的文风依据，≤3000 字）：
{reference}

【7 个板块与候选选项】
{_board_catalog()}

【禁止项候选】
{_prohibition_catalog()}

【硬冲突｜不能同时选择】
{_conflict_catalog()}

输出 JSON：
{{"boards":[{{"board_id":"genre_tone","recommended":"悬疑","reason":"一句话理由","custom_nomination":null}}],"prohibitions_add":["万能过渡词"],"sample":"从参考片段逐字截取的≤500字原文"}}

要求：
- 必须覆盖上面 7 个 board_id，每个板块给出 1 个推荐。
- recommended 只能从该板块的候选标签里选；如果都不合适，recommended 设为 null，并在 custom_nomination 提名 1 个自定义标签。
- 类型/基调可以参考标题/灵感；其余板块只从参考片段提炼文风，不要把人名、剧情或世界设定写进理由。
- 不要选择【硬冲突】里的组合；如果片段导致冲突，优先保留视角/段落，改软倾向。
- prohibitions_add 只新增、不删除当前禁止项；最多 5 条，标签必须在候选内或确实是新的自定义禁令。
- sample 必须是参考片段中的连续原文，逐字复制，≤500 字；不要改写、不要总结。
- reason 不超过 40 字。
- 只输出 JSON，不要解释。"""
    if extra_instruction:
        user += f"\n\n【自检未通过，请修正后重试】\n{extra_instruction}"
    return system, user


def _extract_sample(reference: str, candidate: Any) -> str | None:
    """优先用模型给的逐字片段；不是原文则回退到片段开头。"""
    text = reference.strip()
    if not text:
        return None
    raw = candidate.strip() if isinstance(candidate, str) else ""
    if raw and raw in text:
        sample = raw[:MAX_MATCH_SAMPLE].strip()
        return sample or None
    chunk = text[:MAX_MATCH_SAMPLE]
    if len(text) > MAX_MATCH_SAMPLE:
        cut = max(
            chunk.rfind("。"),
            chunk.rfind("！"),
            chunk.rfind("？"),
            chunk.rfind("\n"),
        )
        if cut >= 200:
            chunk = chunk[: cut + 1]
    return chunk.strip() or None


def validate_style_match(
    data: dict[str, Any],
    payload: StyleProfileMatchRequest,
) -> dict[str, Any]:
    """校验并归一化模型返回；conflicts 非空时由路由决定重试。"""
    raw_boards = data.get("boards")
    entries: dict[str, dict[str, Any]] = {}
    if isinstance(raw_boards, list):
        for entry in raw_boards:
            if isinstance(entry, dict) and isinstance(entry.get("board_id"), str):
                entries[entry["board_id"]] = entry

    result_boards: list[dict[str, Any]] = []
    proposed_profile: dict[str, str] = {}
    missing: list[str] = []
    for board in BOARDS:
        entry = entries.get(board.id, {})
        current = payload.profile.get(board.id) or None
        recommended_raw = entry.get("recommended")
        recommended: str | None = None
        custom: str | None = None
        if isinstance(recommended_raw, str) and recommended_raw.strip():
            label = recommended_raw.strip()
            if option_for(board.id, label) is not None:
                recommended = label
            else:
                custom = label
        custom_raw = entry.get("custom_nomination")
        if isinstance(custom_raw, str) and custom_raw.strip():
            custom = custom_raw.strip()
        if recommended is None and custom is None:
            missing.append(board.label)
        reason_raw = entry.get("reason")
        reason = (
            reason_raw.strip()[:80]
            if isinstance(reason_raw, str) and reason_raw.strip()
            else None
        )
        result_boards.append(
            {
                "board_id": board.id,
                "board_label": board.label,
                "kind": board.kind,
                "current": current,
                "recommended": recommended,
                "reason": reason,
                "custom_nomination": custom,
            }
        )
        if recommended is not None:
            proposed_profile[board.id] = recommended
        elif current is not None:
            proposed_profile[board.id] = current

    conflicts: list[str] = []
    if missing:
        conflicts.append("AI 未给出这些板块的推荐：" + "、".join(missing))
    conflicts.extend(conflict_messages(proposed_profile))

    raw_add = data.get("prohibitions_add")
    existing = set(payload.prohibitions)
    prohibitions_add: list[str] = []
    if isinstance(raw_add, list):
        for item in raw_add:
            if not isinstance(item, str):
                continue
            label = item.strip()
            if label and label not in existing and label not in prohibitions_add:
                prohibitions_add.append(label)
            if len(prohibitions_add) >= 5:
                break

    return {
        "boards": result_boards,
        "prohibitions_add": prohibitions_add,
        "sample": _extract_sample(payload.reference, data.get("sample")),
        "conflicts": conflicts,
    }