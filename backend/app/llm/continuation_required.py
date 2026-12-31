"""Explicit mandatory source requests. Never treat the instruction itself as evidence."""
from __future__ import annotations
import re
from dataclasses import dataclass
from app.errors import AppError
from app.llm.continuation_selection import Passage, Fragment

_CHAPTER = re.compile(r"第\s*([0-9一二三四五六七八九十百零〇两]+)\s*章")
_QUOTE = re.compile(r'「[^」]+」|『[^』]+』|“[^”]+”|‘[^’]+’|"[^"]+"')
_FORCE = re.compile(r"必须|务必|一定要|不可省略|不得遗漏|找不到就停止|逐字")
_SOURCE = re.compile(r"原文|原话|逐字|原句|逐字引用")
_SENTENCE = re.compile(r"[。！？；\n!?;]")

@dataclass(frozen=True)
class RequiredSource:
    ordinal: int | None
    anchor: str | None

def _ordinal(text: str) -> int:
    if text.isdigit(): return int(text)
    numbers=dict(zip("零〇一二三四五六七八九两",(0,0,1,2,3,4,5,6,7,8,9,2)))
    numbers.update({str(i): i for i in range(10)})
    if not any(unit in text for unit in "十百"):
        # “第一〇二章”按位记数，不能退化为最后一位的第二章。
        return int("".join(str(numbers[c]) for c in text))
    total=0; digit=0
    for c in text:
        if c in numbers: digit=numbers[c]
        elif c in "十百": total+=(digit or 1)*({"十":10,"百":100}[c]);digit=0
    return total+digit

_NEGATE = re.compile(r"不必|不需要|无需|不用|不要|不要求|不一定|可以不|禁止|(?:不得|不能)(?:逐字|引用|照录|摘录|保留|照抄)")
_STOP = re.compile(r"(?:找不到|无法找到|没有原文|缺少原文|无法引用|不在前文).{0,16}(?:停止|暂停|不要继续|不要生成|不继续|不生成)")
_OPEN = {"「":"」","『":"』","“":"”","‘":"’",'"':'"'}

# An editing command to preserve the other words does not by itself order a
# mandatory retrieval of some unspecified original. Agent operation prose
# also mentions node identity labels and replacement destinations.
_SOURCE_ACTION = re.compile(r"原文|原话|原句|引用|照录|摘录|照抄")
_EDIT_PRESERVE = re.compile(r"保持|保留|不变|原样|不动")
_EDIT_REST = re.compile(r"其余|其他|剩余|选区外|未修改部分|未改部分")
_CITATION_ACTION = re.compile(r"引用|照录|摘录|照抄")
_REPLACEMENT = re.compile(r"改(?:为|成|写为)|修改为|替换(?:为|成)|换(?:成|为)|变为")
_OPERATION_NODE_LABEL = re.compile(
    r"(?:原文章节|原文节点|引用的?章节|来源章节|来源节点).*?(?:节点\s*)?"
    r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}"
)


def _clauses(request: str):
    """Split author instructions only outside quoted original text."""
    close=None; start=0
    for i,c in enumerate(request):
        if close:
            if c==close: close=None
            continue
        if c in _OPEN:
            close=_OPEN[c]
        elif c in "。！？；;!?，,\n":
            if request[start:i].strip():
                yield request[start:i].strip(), c in "，,"
            start=i+1
    if request[start:].strip(): yield request[start:].strip(), False

# A chapter is a forward binding, and an unqualified continuation of a
# quoted list inherits that binding. Explicit "前文/不限章节" starts a new
# unrestricted (but still authorized) search. Do not infer a chapter
# backward from some later quoted item.
CURRENT_CHAPTER = -1
_CURRENT_SOURCE = re.compile(r"本章|当前(?:章|章节)|目标(?:章|章节)")
_GENERAL_SOURCE = re.compile(r"前文|此前正文|此前原文|历史正文|不限(?:定)?章(?:节)?|任意前文章节")
_ITEM_CONNECTOR = r"(?:以及|并且|同时|但是|但|而且|另外|还有|还要|和|与|及|、|并)"
_CONTINUATION = re.compile(r"^(?:" + _ITEM_CONNECTOR + r"|第)")
_ITEM_START = re.compile(
    r"^(?:必须|务必|一定要|不必|不需要|无需|不用|不要|不要求|禁止|不得|不能|"
    r"逐字|引用|摘录|照录|请|前文|此前正文|不限|第\s*[0-9一二三四五六七八九十百零〇两]+\s*章)"
)


def _source_items(clause: str):
    """Separate explicit source items outside literals.

    This also prevents negation in one item from erasing a distinct mandatory
    item. Bare quoted lists stay together (retain shared scope; ambiguous
    suffix-only chapter references are still rejected).
    """
    literals = list(_QUOTE.finditer(clause))
    masked = _QUOTE.sub(lambda match: " " * len(match.group()), clause)
    start = 0
    for join in re.finditer(_ITEM_CONNECTOR, masked):
        prefix = masked[start:join.start()]
        has_source = any(start <= q.start() < q.end() <= join.start() for q in literals)
        if not has_source:
            has_source = bool(_CHAPTER.search(prefix) and _SOURCE.search(prefix))
        if not has_source or not _ITEM_START.match(clause[join.end():].lstrip()):
            continue
        yield clause[start:join.start()].strip()
        start = join.start()
    yield clause[start:].strip()



def _ambiguous_source() -> None:
    raise AppError(422, "CONTEXT_REQUIRED_SOURCE_UNRESOLVED",
                   "必须引用的原文与章节对应不明确；请逐项指定章节或原句后重试。")


def _bind_quoted_sources(command, quotes, scope):
    results = []
    offset = 0
    for quote in quotes:
        gap = command[offset:quote.start()]
        # Replacement values are new author text, not source citations.
        # A later explicitly mandatory quotation is still separately required.
        replacement = _REPLACEMENT.search(gap)
        if results and replacement and not re.search(r"必须|务必|逐字|原句|原话|引用|照录|摘录|保留",gap[replacement.end():]):
            offset = quote.end()
            continue
        chapters = {_ordinal(m.group(1)) for m in _CHAPTER.finditer(gap)}
        if len(chapters) > 1:
            _ambiguous_source()
        if chapters:
            scope = next(iter(chapters))
        elif _CURRENT_SOURCE.search(gap):
            scope = CURRENT_CHAPTER
        elif _GENERAL_SOURCE.search(gap):
            scope = None
        results.append(RequiredSource(scope, quote.group()[1:-1]))
        offset = quote.end()

    # Preserve the established single-literal postfix syntax ("甲"的第二章原话).
    # A trailing chapter in a multiple-literal list has no unambiguous
    # preceding item/group scope. Ask the author rather than guessing.
    trailing = {_ordinal(m.group(1)) for m in _CHAPTER.finditer(command[offset:])}
    if trailing:
        if len(results) != 1 or len(trailing) != 1:
            _ambiguous_source()
        chapter = next(iter(trailing))
        local_prefix = {_ordinal(m.group(1)) for m in _CHAPTER.finditer(command[:quotes[0].start()])}
        if local_prefix and local_prefix != {chapter}:
            _ambiguous_source()
        scope = chapter
        results[0] = RequiredSource(scope, results[0].anchor)
    return results, scope


def parse_required_sources(request: str, *, operation: bool = False) -> tuple[RequiredSource,...]:
    results=[]
    clauses=list(_clauses(request))
    items=[]
    for index, (clause, _) in enumerate(clauses):
        stop = bool(index+1<len(clauses) and _STOP.search(clauses[index+1][0]))
        for part in _source_items(clause):
            if part:
                items.append((part, stop, index > 0 and clauses[index-1][1]))
    preceding_required=False
    scope = None
    for clause,follow_stop,after_comma in items:
        quote_matches=list(_QUOTE.finditer(clause))
        # Only inspect command prose. Nested quotations, chapter ordinals,
        # negations and imperative words inside a literal are not instructions.
        command=_QUOTE.sub(lambda match:" "*len(match.group()),clause)
        bare_quote = after_comma and quote_matches and not command.strip()
        inherited = preceding_required and bool(_CONTINUATION.match(command) or bare_quote)
        # "其余所有文字必须逐字保持不变" restricts editing, not source
        # retrieval. Quoted/identified originals and actual source requests
        # retain the hard gate, including missing chapter/anchor errors.
        generic_preservation = (not quote_matches
            and not _CHAPTER.search(command) and not _CURRENT_SOURCE.search(command)
            and _EDIT_PRESERVE.search(command)
            and (not _SOURCE_ACTION.search(command)
                 or (_EDIT_REST.search(command) and not _CITATION_ACTION.search(command))))
        if generic_preservation:
            preceding_required=False
            scope=None
            continue
        if operation and quote_matches:
            # A generated "原文章节：节点 <UUID>「标题」" identifies the
            # chapter; its title is not a quoted sentence from the chapter.
            if (_OPERATION_NODE_LABEL.search(command)
                    and not re.search(r"原句|原话", command)):
                preceding_required=False
                scope=None
                continue
            # A model may describe the new value in a separate clause after
            # the true original. The first quote following "替换为" in such
            # an operation is a destination, not another original.
            prefix = command[:quote_matches[0].start()]
            change = _REPLACEMENT.search(prefix)
            if change and not _SOURCE_ACTION.search(prefix[change.end():]):
                preceding_required=False
                scope=None
                continue
        explicit = (_SOURCE.search(command) or quote_matches) and re.search(
            r"引用|逐字|原话|原句|参考|照录|摘录|保留|照抄", command)
        inherited_source = inherited and bool(quote_matches or _SOURCE.search(command))
        if not (explicit or inherited_source):
            preceding_required=False
            scope = None
            continue
        force=_FORCE.search(command)
        if not (force or follow_stop or inherited):
            preceding_required=False
            scope = None
            continue
        if _NEGATE.search(command) and not _STOP.search(command):
            preceding_required=False
            scope = None
            continue
        if any(c in command for c in (*_OPEN, *_OPEN.values())):
            _ambiguous_source()
        if not inherited:
            scope = None
        preceding_required=True
        if quote_matches:
            bound, scope = _bind_quoted_sources(command, quote_matches, scope)
            results.extend(bound)
            continue
        chapters=list(_CHAPTER.finditer(command))
        if chapters:
            for i,chapter in enumerate(chapters):
                tail=clause[chapter.end():chapters[i+1].start() if i+1<len(chapters) else len(clause)]
                match=re.match(r"(?:的)?\s*([^，,。！？；\n]{2,40}?)(?:的)?(?:原文|原话|原句)",tail)
                anchor=match.group(1).strip() if match else None
                scope = _ordinal(chapter.group(1))
                results.append(RequiredSource(scope,anchor))
        else:
            # Mandatory originals must have identifiable, authorized sources.
            raise AppError(422,"CONTEXT_REQUIRED_SOURCE_UNRESOLVED","请指定必须引用的原文章节或原句；本次未发送。")
    return tuple(dict.fromkeys(results))

def chapter_title_index(timeline):
    """Resolve title identities from the complete authorized timeline before output exclusion."""
    result={}
    for node in timeline:
        match=_CHAPTER.search(node.title or "")
        if match:
            result.setdefault(_ordinal(match.group(1)),set()).add(node.id)
    return result

def resolve_required_sources(requirements, passages: list[Passage], *, chapters=None, current_id=None) -> tuple[Fragment,...]:
    results=[]
    for requirement in requirements:
        candidates = [p for p in passages if p.node_id != current_id or requirement.ordinal == CURRENT_CHAPTER]
        if chapters is not None and requirement.ordinal in chapters:
            eligible=[p for p in candidates if p.node_id in chapters[requirement.ordinal]]
        else:
            named=[p for p in candidates if (m:=_CHAPTER.search(p.title)) is not None
                and requirement.ordinal is not None and _ordinal(m.group(1))==requirement.ordinal]
            eligible=named or [p for p in candidates if requirement.ordinal is None or p.order+1==requirement.ordinal]
        if not requirement.anchor:
            # A whole chapter is the reference if the author gave no narrower anchor.
            matches=[Fragment(p,p.start,p.end,"author_required") for p in eligible]
        else:
            matches=[]
            for p in eligible:
                at=p.text.find(requirement.anchor)
                if at<0: continue
                prior=list(_SENTENCE.finditer(p.text,0,at))
                start=prior[-1].end() if prior else 0
                # The anchor's final character may itself end the sentence.
                # Start there, not one character later, or the next sentence
                # becomes mandatory and can consume the entire input window.
                after=_SENTENCE.search(p.text,at+len(requirement.anchor)-1)
                end=after.end() if after else len(p.text)
                matches.append(Fragment(p,p.start+start,p.start+end,"author_required"))
        if not matches:
            raise AppError(422,"CONTEXT_REQUIRED_SOURCE_MISSING","作者指定的必需原文不在已授权且可见的前文中；本次未发送，请核对章节、引文或排除项。")
        # Explicit quotation can match multiple authorised independent contexts.
        # Preserve each rather than arbitrarily selecting one occurrence.
        results.extend(matches)
    return tuple(dict.fromkeys(results))

