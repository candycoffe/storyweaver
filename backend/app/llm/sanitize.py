"""正文输出净化：剥掉模型偶发的 Markdown 围栏、标题行与自检旁白。

只在正文生成链路使用；方向建议/JSON 任务不经过这里。
"""

from __future__ import annotations

import re

_FENCE_RE = re.compile(r"^```[A-Za-z0-9_-]*\s*$")
_HEADING_RE = re.compile(r"^#{1,6}\s+")
_PREFIX_RE = re.compile(
    r"^(以下是正文|正文如下|以下是修改后的正文|以下是润色后的正文)\s*[:：]?\s*$"
)
_SELF_CHECK_RE = re.compile(
    r"^\s*[（(]\s*(自检|说明|备注|检查)\s*[:：].*[）)]\s*$"
)
_TRAILING_NOTE_RE = re.compile(r"^\s*[（(]\s*以上.*[）)]\s*$")


def sanitize_generated_content(text: str | None) -> str:
    """确定性清理模型输出；正常中文正文、对白与省略号保持不变。"""
    raw = (text or "").strip()
    if not raw:
        return ""

    lines = raw.splitlines()
    # 整段被 ``` / ```markdown 包裹时，先去掉首尾围栏行。
    while lines and _FENCE_RE.match(lines[0].strip()):
        lines.pop(0)
    while lines and _FENCE_RE.match(lines[-1].strip()):
        lines.pop()

    cleaned: list[str] = []
    for line in lines:
        stripped = line.strip()
        if _FENCE_RE.match(stripped):
            continue
        if _HEADING_RE.match(line):
            continue
        cleaned.append(line)

    # 开头的“以下是正文：”等引导行。
    while cleaned and _PREFIX_RE.match(cleaned[0].strip()):
        cleaned.pop(0)

    # 结尾最多剥 3 行自检/总结旁白，避免误删正常结尾。
    for _ in range(3):
        if not cleaned:
            break
        last = cleaned[-1].strip()
        if _SELF_CHECK_RE.match(last) or _TRAILING_NOTE_RE.match(last):
            cleaned.pop()
        else:
            break

    return "\n".join(cleaned).strip()