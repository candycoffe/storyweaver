"""A narrow, author-specified literal edit; no free-form model output is trusted."""
from __future__ import annotations

from dataclasses import dataclass
import re

from app.errors import AppError
from app.services.local_edit import splice_suggestion

_QUOTE = re.compile(r'“[^“”]*”|「[^「」]*」|『[^『』]*』|‘[^‘’]*’|"[^"]*"')
_VERB = re.compile(r"(?:替换[成为]|(?:修)?改(?:为|成)|换(?:成|为))")
# Detect a commitment to leave surrounding text untouched independently of
# whether the user supplied a literal new sentence. A stylistic request with
# such a constraint is never permission for a chapter-wide generative rewrite.
_REST = r"(?:其余|其它|其他|剩余|其餘|其馀|选区外|未选中(?:的)?文字|别处|别的(?:部分|文字)|其他地方)"
_UNCHANGED = r"(?:[不别莫]动|不变|保留|保持|不改|原样|(?:别|不要|不得|不可|不能|勿|不许|禁止)[^。！？；，,\n]{0,14}(?:动|改|增删|调整|删|加|碰))"
_KEEP = re.compile(_REST + r"[^。！？；\n]{0,70}" + _UNCHANGED
                   + r"|(?:保留|保持|别动|不得改动|不要改动|不要修改)[^。！？；，,\n]{0,8}" + _REST
                   + r"|(?:只|仅)(?:能|要|需)?(?:替换|改动|修改|改写|改)(?:唯一|第|首|这|该|本|一|原|“|「)")
_EDIT_INTENT = re.compile(r"替换|改(?:得|成|为|动|写|一处|首句)|修改|润色|改一下|重写|改下|改一改|优化")
_FIRST = re.compile(r"(?:本章|开头|唯一|替换|修改)(?:的)?(?:首句|第一句)|(?:首句|第一句)[：:“「]|本章开头的?(?:原句|句子)")
_CONNECT = re.compile(r"[\s，,。；;：:]*(?:(?:并且|并|然后|请|仅|只|再|把|将|把该|将该|该|这|此|上述|前述|原文|原句|句子|句|文字|逐字|准确地|替换目标)[\s，,。；;：:]*)*")
_NEG = re.compile(r"(?:不要|不应|不得|不必|无需|禁止|不需要|不能)(?:把|将|再|逐字|直接)?$")

@dataclass(frozen=True)
class LiteralEdit:
    old: str
    new: str
    first: bool

    def apply(self, original: str) -> str:
        at = original.find(self.old)
        if at == -1:
            raise AppError(422, "CONTEXT_REQUIRED_SOURCE_MISSING", "指定原句不在本章，请重新选择；未生成提案。")
        if (original.find(self.old, at+1) != -1
                or self.first and original[:at].strip()):
            raise AppError(422, "AGENT_LOCAL_EDIT_AMBIGUOUS", "原句重复或与指定首句位置不符，请框选具体文字。")
        return splice_suggestion(original, at, at+len(self.old), self.new)

def parse_literal_edit(goal: str | None) -> LiteralEdit | None:
    goal = goal or ""
    masked = _QUOTE.sub(lambda m: " " * len(m[0]), goal)
    strict_local = bool(_KEEP.search(masked))
    if not strict_local:
        return None
    if not _VERB.search(masked):
        # Simply referring to a required source is not a literal replacement;
        # a narrowed instruction to edit without a target must never escalate.
        if _EDIT_INTENT.search(masked):
            raise AppError(422, "AGENT_LOCAL_EDIT_AMBIGUOUS", "请指定原句和替换文字；不会改写整章。")
        return None
    quotes = list(_QUOTE.finditer(goal))
    # Never invent a source, destination, mapping, or negated/compound edit.
    if len(quotes) == 2 and len(list(_VERB.finditer(masked))) == 1:
        old, new = quotes
        middle = goal[old.end():new.start()]
        verb = _VERB.search(middle)
        leading_clause = re.split(r"[，。；,;]",goal[:old.start()])[-1]
        if (verb and _CONNECT.fullmatch(middle[:verb.start()]) and
                re.fullmatch(r"[\s：:]*",middle[verb.end():]) and
                not _NEG.search(middle[:verb.start()]) and
                not re.search(r"(?:不要|不能|禁止|无需|假如|例如|举例|假设|如果)[^，。；]{0,32}$", leading_clause)
                and old[0][1:-1] and new[0][1:-1] and old[0][1:-1] != new[0][1:-1]):
            return LiteralEdit(old[0][1:-1], new[0][1:-1], bool(_FIRST.search(masked)))
    raise AppError(422, "AGENT_LOCAL_EDIT_AMBIGUOUS", "局部替换需要一处明确的原句和替换文字；请框选原句或澄清，不会改写整章。")

def verify_literal_result(goal: str | None, original: str, candidate: str) -> None:
    edit = parse_literal_edit(goal)
    if edit is not None and edit.apply(original) != candidate:
        raise AppError(409, "AGENT_LOCAL_EDIT_SCOPE_MISMATCH", "此提案没有逐字保留指定范围外的原文，不可采用，请重新生成。")
