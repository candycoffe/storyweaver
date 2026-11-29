"""正文输出净化：围栏、标题、自检旁白被剥掉，正常文本保持不变。"""

from __future__ import annotations

from app.llm.sanitize import sanitize_generated_content


def test_strips_wrapping_code_fence() -> None:
    text = "```markdown\n林默推开门，雨声灌进来。\n```"
    assert sanitize_generated_content(text) == "林默推开门，雨声灌进来。"


def test_strips_heading_lines_and_leading_prefix() -> None:
    text = "# 第一章\n以下是正文：\n他站在门口，没有说话。"
    assert sanitize_generated_content(text) == "他站在门口，没有说话。"


def test_strips_trailing_self_check_note() -> None:
    text = "他关掉灯。\n（自检：已遵守第三人称，未出现禁用词。）"
    assert sanitize_generated_content(text) == "他关掉灯。"


def test_keeps_normal_prose_intact() -> None:
    text = "「你回来了？」她说。\n老周推门进来，肩上全是雨。"
    assert sanitize_generated_content(text) == text