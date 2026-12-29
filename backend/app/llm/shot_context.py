"""视觉生成共用的原文节选。只处理调用方已确定范围的材料。"""

from __future__ import annotations

import re
from typing import Any

from app.models import Node, SettingItem
from app.services.setting_derive import extract_aliases


def visual_names(item: SettingItem) -> tuple[str, ...]:
    return tuple(dict.fromkeys(
        name.strip() for name in (item.name, *extract_aliases(item)) if name and name.strip()
    ))


def setting_evidence(item: SettingItem, nodes: list[Node]) -> str:
    """按名和别名取最近三章的原句，避免整本正文或无关分支进入设定卡。"""
    names = visual_names(item)
    snippets: dict[str, str] = {}
    for node in reversed(nodes):
        text = (node.content or "").strip()
        pos = max((text.rfind(name) for name in names), default=-1)
        if pos < 0:
            continue
        sample = text[max(0, pos - 80):pos + 180].strip()
        snippets.setdefault(sample, f"「{node.title}」{sample}")
        if len(snippets) == 3:
            break
    if not snippets:
        return ""
    return "【本路径原文节选，提取可见细节】\n" + "\n".join(reversed(snippets.values()))


def _pairs(text: str) -> set[str]:
    return {
        word[i:i + 2]
        for word in re.findall(r"\w+", text.casefold())
        for i in range(len(word) - 1)
    }


def excerpt(text: str, hints: str, limit: int) -> str:
    """长章优先保留与镜头最相关的一段。没有命中时，保留开头和结尾。"""
    text = text.strip()
    if len(text) <= limit:
        return text
    terms = _pairs(hints)
    # 滑窗重叠以覆盖跨句动作，按不同词命中数计，避免重复人名挤掉物件。
    best_score = 0
    center = 0
    width = min(240, limit // 2)
    if terms and width >= 2:
        for i in range(0, len(text), width // 2):
            chunk = text[i:i + width]
            score = len(terms & _pairs(chunk))
            if score > best_score:
                center, best_score = i + len(chunk) // 2, score
    if best_score:
        start = max(0, min(len(text) - limit + 2, center - limit // 2))
        end = start + limit - 2
        return ("…" if start else "") + text[start:end] + ("…" if end < len(text) else "")
    marker = "…（中略）…"
    take = (limit - len(marker)) // 2
    return text[:take] + marker + text[-take:]


def narration_source(node: Any, shot: Any) -> str:
    """没有正文时才退到摘要。不要拿未来结局指导单镜旁白。"""
    text = str(getattr(node, "content", None) or "").strip()
    if not text:
        return str(getattr(node, "summary", None) or "").strip()[:1200] or "（以本镜画面为准）"
    hints = " ".join(
        str(getattr(shot, key, None) or "")[:300]
        for key in ("visual_description", "start_state", "end_state", "narration")
    )
    return excerpt(text, hints, 1200)
