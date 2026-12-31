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

# Bounded chunks of lowercase words glued into otherwise Chinese sentences.
# A continuous foreign sentence is one run, not several independent signals.
_LATIN_WORD = r"[a-zA-ZÀ-ÖØ-öø-ÿĀ-ɏḀ-ỿ]+"
_LATIN_RUN = re.compile(_LATIN_WORD + r"(?:[ \t]+" + _LATIN_WORD + r")*")
_HAN = re.compile(r"[\u3400-\u9fff]")
_QUOTED = re.compile(r'```[\s\S]*?(?:```|$)|`[^`\n]*(?:`|$)|“[^“”\n]*(?:”|$)|「[^「」\n]*(?:」|$)|『[^『』\n]*(?:』|$)|"[^"\n]*(?:"|$)')
_INTENT = re.compile(r"(?:纯|(?:只用|使用|请用|用|以|采用)(?:自然的?|流畅的?|标准的?)?(?:简体|繁体)?)(?:简体|繁体)?中文|(?:简体|繁体)中文(?:写|创作|叙事|讲述)")
_MULTI = re.compile(r"双语|多语|(?:保留|允许|穿插|夹入|夹杂)[^，。；\n]{0,15}(?:外语|外文|英语|英文|原文|外文名)|不要(?:用|使用)(?:简体|繁体)?中文")

def author_requests_chinese(direction: str | None) -> bool:
    """Only explicit author language choices, never prompt/context defaults."""
    if not direction or not _INTENT.search(direction):
        return False
    return not _MULTI.search(re.sub(r"(?:不要|禁止|不得)(?:夹入|夹杂|穿插)[^，。；\n]*", "", direction))

def _fragmented_latin(text: str, expect_chinese: bool) -> bool:
    for paragraph in text.splitlines():
        if not re.search(r"[a-z]", paragraph) or not _HAN.search(paragraph):
            continue
        protected = _QUOTED.sub(" ", paragraph)
        # Keep neighboring words together. Titlecase, acronyms and identifiers
        # are not evidence of damage. Classroom vocabulary/technical prose
        # alone does not meet the combined adjacency + multiple phrase test.
        groups = []
        for m in _LATIN_RUN.finditer(protected):
            words = m[0].split()
            if not all(w.islower() and len(w) >= 2 for w in words):
                continue
            glued = bool(_HAN.fullmatch(protected[m.start()-1:m.start()]) or
                         _HAN.fullmatch(protected[m.end():m.end()+1]))
            # Commands often appear unquoted after an explicit operation verb.
            if re.search(r"(?:运行|执行|输入命令|命令行|终端键入)\s*$", protected[max(0,m.start()-10):m.start()]):
                continue
            groups.append((m.start(), m.end(), len(words), glued))
        for i, group in enumerate(groups):
            # Two multi-word islands and a third distinct intrusion, inside a
            # short Han passage, one physically stuck to a Han character.
            near = [g for g in groups[i:i+8] if g[1]-group[0] <= (150 if expect_chinese else 100)]
            if (len(near) >= 3 and sum(g[2] >= 2 for g in near) >= 2
                    and sum(g[2] for g in near) >= 6 and any(g[3] for g in near)
                    and len(_HAN.findall(protected[group[0]:near[-1][1]])) >= 5):
                return True
    return False

def corruption_reason(text: str, *, expect_chinese: bool = False, final: bool = True) -> str | None:
    if "\ufffd" in text or any(unicodedata.category(c) in ("Cc", "Cs") and c not in "\t\n\r" for c in text):
        return "正文含无效字符或解码替换符"
    if _SENTINEL.search(text):
        return "正文含未解析的模型占位标记"
    if final and _fragmented_latin(text, expect_chinese):
        return "正文出现多处碎片化外文与中文异常粘连，疑似生成异常"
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

def require_intact(text: str, *, expect_chinese: bool = False, final: bool = True) -> None:
    reason = corruption_reason(text, expect_chinese=expect_chinese, final=final)
    if reason:
        raise AppError(502, "LLM_CORRUPTED_OUTPUT", reason + "；本次结果不可采用，请重新生成或复制后人工修订。", True)
