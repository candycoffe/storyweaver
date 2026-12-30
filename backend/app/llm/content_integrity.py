"""Detect demonstrably invalid or severely fragmented generated prose.

Script selection by itself is never an error: foreign-language dialogue, names,
quoted code, and CJK/Kana/Hangul are legitimate. The mixed-script condition is
a conservative signal for interleaved fragments *within* words involving at
least two unrelated scripts, not a language whitelist.
"""
from __future__ import annotations
import re
import unicodedata

from app.errors import AppError

_SENTINEL = re.compile(r"<[|｜](?:\s|▁)*(?:place[\s_▁]*holder|im_(?:start|end)|endoftext|pad|eot_id)(?:[^<>]{0,80})[|｜]>", re.I)

def _script(c: str) -> str:
    name = unicodedata.name(c, "")
    for prefix, value in (("CJK", "east"), ("HIRAGANA", "east"), ("KATAKANA", "east"), ("HANGUL", "east"),
                          ("LATIN", "latin"), ("CYRILLIC", "cyrillic"), ("ARABIC", "arabic"),
                          ("HEBREW", "hebrew"), ("THAI", "thai"), ("GREEK", "greek"),
                          ("DEVANAGARI", "devanagari"), ("BENGALI", "bengali"), ("TAMIL", "tamil")):
        if name.startswith(prefix):
            return value
    return ""

def corruption_reason(text: str) -> str | None:
    if "\ufffd" in text or any(unicodedata.category(c) in ("Cc", "Cs") and c not in "\t\n\r" for c in text):
        return "正文含无效字符或解码替换符"
    if _SENTINEL.search(text):
        return "正文含未解析的模型占位标记"
    # Ordinary multilingual passages and quoted translations are not rejected.
    # Look for rapid script flips inside orthographic words, rather than the
    # mere presence or proportion of non-Chinese characters. Test overlapping
    # bounded windows so a corrupt middle passage cannot hide in a long chapter.
    for start in range(0, len(text), 384):
        chunk = text[start:start+768]
        rare: set[str] = set()
        mixed = 0
        for word in re.findall(r"[^\W\d_]+", chunk, flags=re.UNICODE):
            scripts = {_script(char) for char in word} - {""}
            unusual = scripts - {"east", "latin"}
            rare.update(unusual)
            # East Asian words may naturally abut Latin acronyms, and Latin
            # names may contain Greek/Cyrillic lookalikes; demand a pattern.
            if unusual and len(scripts) >= 2:
                mixed += 1
        if mixed >= 3 and len(rare) >= 2:
            return "正文含大量无关文字体系交错的碎片，疑似生成异常"
    return None

def require_intact(text: str) -> None:
    reason = corruption_reason(text)
    if reason:
        raise AppError(502, "LLM_CORRUPTED_OUTPUT", reason + "；本次结果不可采用，请重新生成或复制后人工修订。", True)
