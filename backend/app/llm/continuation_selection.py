"""Bounded, deterministic continuation selection from already authorised spans.

No database or policy decisions here. Offsets are Python code-point offsets
in the original source (summary offsets are in the summary, not body).
"""
from __future__ import annotations

import math
import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from typing import Mapping, Sequence

from app.llm.context_selection import _bigrams

_TEXT_HEADER = "【前文原文｜按时间排列；节选不代表全文】"
_DISTANT_HEADER = "【相关早期原文｜按时间排列；节选不代表全文】"
_SUMMARY_HEADER = "【前情摘要｜已核版本】"
_SENTENCE = re.compile(r"[。！？！？；\n!?;]")
_QUOTED = re.compile(r"[「『《“\"]([^」』》”\"]{2,24})[」』》”\"]")
_WORD = re.compile(r"[\w]+")
# Closed set of grammar words, not story terms.
_WEAK = set("他们 她们 我们 你们 自己 一个 一些 什么 这个 那个 这样 那样 时候 然后 可以 可能 已经 因为 所以 但是 于是 还是 继续 进行 本章 前文 作者 续写 章节 故事 写作 核对 所有 想起 当年 那间 那里 这里 走进 地方 的人 的事 的话 的一".split())
_WEAK.update(("她的", "他的", "我的", "你的", "了她", "了他", "着她", "着他"))
_MAX_HINTS = 192
_MAX_SECOND = 16
_MAX_WINDOWS = 16
_WINDOW_RADIUS = 180
_TAIL_MIN = 420
_SHORT = 2200


class SourceIntegrityError(ValueError):
    """The authorised source identities/ranges cannot be trusted."""

@dataclass(frozen=True)
class Passage:
    node_id: str
    title: str
    text: str
    order: int
    kind: str = "node"
    start: int = 0
    content_hash: str = ""
    revision: str | None = None
    summary_id: str | None = None
    source_length: int | None = None
    pinned: bool = False
    continuity: bool = False
    # Authorised navigation-only metadata; never rendered as past events.
    navigation: str = ""

    @property
    def end(self) -> int:
        return self.start + len(self.text)


@dataclass(frozen=True, slots=True)
class Fragment:
    passage: Passage
    start: int
    end: int
    reason: str

    @property
    def text(self) -> str:
        return self.passage.text[self.start - self.passage.start:self.end - self.passage.start]

    def ref(self) -> dict:
        p = self.passage
        return {
            "type": "summary" if p.kind == "summary" else "node",
            "node_id": p.node_id, "title": p.title,
            "start": self.start, "end": self.end,
            "content_hash": p.content_hash, "revision": p.revision,
            "summary_id": p.summary_id, "source_kind": p.kind,
            "reason": self.reason,
            "partial": self.start != 0 or p.source_length is None or self.end != p.source_length,
        }


@dataclass(frozen=True)
class Selection:
    fragments: tuple[Fragment, ...]
    adjacent: str
    adjacent_refs: list[dict]
    summaries: str
    summary_refs: list[dict]
    used_chars: int
    missing: tuple[str, ...]
    decisions: tuple[dict, ...]
    over_budget: bool
    rounds: int


@dataclass(frozen=True, slots=True)
class _Hit:
    index: int
    start: int
    end: int
    score: float
    round: int


def _fold(text: str) -> str:
    # Unicode lowercasing can expand a code point (e.g. capital dotted I);
    # keep search offsets aligned with Python slicing of the original source.
    lowered = text.lower()
    if lowered == text:
        return text
    if len(lowered) == len(text):
        return lowered
    return "".join(c.lower() if len(c.lower()) == 1 else c for c in text)


def _ngrams(text: str) -> set[str]:
    folded = _fold(text)
    terms = _bigrams(folded)
    for word in _WORD.findall(folded):
        for size in (3, 4):
            terms.update(word[i:i + size] for i in range(len(word) - size + 1))
        if word.isascii() and 2 <= len(word) <= 24:
            terms.add(word)
    return {term for term in terms if term not in _WEAK and not term.isdigit()}


def _matching_terms(text: str, terms: Sequence[str], *, folded: str | None = None) -> dict[str, list[int]]:
    """Find literal hits, bounded by distinct neighbouring windows later."""
    lowered = folded if folded is not None else _fold(text)
    find = lowered.find
    results = {}
    for term in terms:
        hit = find(term)
        if hit < 0:
            continue
        offsets = [hit]
        # Skip dense repetitions (still keep separated occurrences).
        step = len(term) if len(term) > 24 else 24
        hit = find(term, hit + step)
        while hit >= 0:
            offsets.append(hit)
            hit = find(term, hit + step)
        results[term] = offsets
    return results


def _weights(passages: Sequence[Passage], terms: set[str], strong: set[str], *, direct: bool = False, frequency_out: dict[str, set[str]] | None = None, folded: Sequence[str] | None = None) -> dict[str, float]:
    # Document frequency by chapter, not by body/summary count.
    terms = {term for term in terms if len(term) >= 2}
    chapters = {p.node_id for p in passages}
    ordered_terms = sorted(terms, key=lambda s: (-len(s), s))[:_MAX_HINTS]
    ordered_terms = sorted(set(ordered_terms) | strong)
    n = max(1, len(chapters))
    texts = folded if folded is not None else [_fold(p.text) for p in passages]
    by_chapter = tuple(zip((p.node_id for p in passages), texts))
    result = {}
    for term in ordered_terms:
        # Distinct document counts can only increase. Stop tracking a weak
        # term once it has irreversibly crossed the original 60% cutoff.
        discardable = n >= 4 and term not in strong and not (direct and len(term) >= 3)
        ids = set()
        for node_id, text in by_chapter:
            if term in text:
                ids.add(node_id)
                if discardable and len(ids) > n * .60:
                    ids.clear()
                    break
        if not ids:
            continue
        if frequency_out is not None:
            frequency_out[term] = ids
        score = len(term) * (1 + math.log((n + 1) / (len(ids) + 1)))
        if term in strong:
            score *= 3
        result[term] = score
    return result


def _clusters(p: Passage, index: int, weights: Mapping[str, float], round_: int, *, folded: str | None = None) -> list[_Hit]:
    text = p.text
    matches = _matching_terms(text, weights, folded=folded)
    if not matches:
        return []
    offsets = [(pos, pos + len(term), term)
               for term, positions in matches.items() for pos in positions]
    if len(offsets) > 1:
        offsets.sort()
    clusters = []
    first_offset = offsets[0]
    start, end = first_offset[0], first_offset[1]
    terms = {first_offset[2]}
    for a, b, term in offsets[1:]:
        if a > end + 72 or a - start > 260:
            clusters.append((start, end, terms))
            start, end, terms = a, b, {term}
            continue
        if b > end:
            end = b
        terms.add(term)
    clusters.append((start, end, terms))
    hits = []
    text_length = len(text)
    sentence_finditer = _SENTENCE.finditer
    sentence_search = _SENTENCE.search
    for a, b, terms in clusters:
        # Nested ngrams do not multiply the evidence just because a phrase is long.
        # 按长度降序：一个词只要被已保留的更长词包含就不是极大词（O(k log k)）。
        if len(terms) == 1:
            score = weights[next(iter(terms))]
        else:
            maximal: list[str] = []
            for term in sorted(terms, key=len, reverse=True):
                if not any(term in longer for longer in maximal):
                    maximal.append(term)
            score = sum(sorted((weights[t] for t in maximal), reverse=True)[:5])
        if score < 3.0:
            continue
        start, end = max(0, a - 72), min(text_length, b + _WINDOW_RADIUS)
        # Preserve adjacent sentence/result. Do not extend beyond authorised span.
        before = list(sentence_finditer(text, max(0, start - 80), start))
        if before:
            start = before[-1].end()
        after = sentence_search(text, end, min(text_length, end + 80))
        if after:
            end = after.end()
        hits.append(_Hit(index, start + p.start, end + p.start, score, round_))
    if not hits:
        return []
    # Identical window text cannot create a second independent clue in one source.
    if len(hits) > 1:
        hits.sort(key=lambda h: (-h.score, h.start, h.end))
    seen = set()
    result = []
    for hit in hits:
        signature = text[hit.start - p.start:hit.end - p.start].strip()
        if signature in seen:
            continue
        seen.add(signature)
        result.append(hit)
        if len(result) >= _MAX_WINDOWS:
            break
    return result


def _group_key(p: Passage) -> tuple:
    return (p.node_id, p.kind, p.content_hash, p.revision, p.summary_id)


def _merge(fragments: Sequence[Fragment]) -> list[Fragment]:
    result: list[Fragment] = []
    ordered = sorted(fragments, key=lambda f: (f.passage.order, f.passage.node_id,
                     f.passage.kind, f.start, f.end, f.passage.start))
    for f in ordered:
        if result:
            last = result[-1]
            if (f.passage == last.passage and f.start <= last.end):
                reason = last.reason if last.reason == f.reason else "combined"
                result[-1] = Fragment(f.passage, last.start, max(f.end, last.end), reason)
                continue
            if _group_key(f.passage) == _group_key(last.passage) and f.start < last.end:
                overlap = min(last.end, f.end) - f.start
                if last.text[f.start-last.start:f.start-last.start+overlap] != f.text[:overlap]:
                    raise SourceIntegrityError("inconsistent authorised overlap")
                if f.end <= last.end:
                    continue
                f = Fragment(f.passage, last.end, f.end, f.reason)
        result.append(f)
    return result


def _render(fragments: Sequence[Fragment]) -> tuple[str, str]:
    sections, summaries = [], []
    for f in fragments:
        p = f.passage
        complete = f.start == 0 and p.source_length is not None and f.end == p.source_length
        label = f"{p.title}（{'全文' if complete else '节选'} {f.start}:{f.end}）"
        (summaries if p.kind == "summary" else sections).append(label + "\n" + f.text)
    return (
        _TEXT_HEADER + "\n" + "\n\n".join(sections) if sections else "",
        _SUMMARY_HEADER + "\n" + "\n\n".join(summaries) if summaries else "",
    )


def _cost(fragments: Sequence[Fragment]) -> int:
    text, summaries = _render(fragments)
    # Extra separator between the two blocks is counted conservatively.
    return len(text) + len(summaries) + (2 if text and summaries else 0)


def select_continuation(*, passages: Sequence[Passage], hints: str, budget: int,
                        recent_ids: set[str] | None = None,
                        aliases: Mapping[str, Sequence[str]] | None = None,
                        required: Sequence[str] = (),
                        pins: frozenset[str] = frozenset(), checks=None,
                        prepared_search=None) -> Selection:
    """Two independent rounds of literal evidence retrieval and bounded packing.

    Input is a filtered, version-consistent snapshot, not a search scope.
    The caller supplies real latest-tail eligibility and hard requirements.
    Terms and decisions never carry the text of rejected candidates.
    """
    if prepared_search is not None and "validated" in prepared_search:
        items=prepared_search["validated"]
    else:
        items = sorted((p for p in passages if p.text and p.kind in ("node", "summary")),
                       key=lambda p: (p.order, p.node_id, p.kind, p.start))
        if any(p.start < 0 or (p.source_length is not None and p.end > p.source_length)
               for p in items):
            raise SourceIntegrityError("invalid authorised source range")
        # Reject contradictory versions and overlapping source content before
        # ranking, even when a contained fragment would otherwise be skipped.
        identity={}
        span_groups=defaultdict(list)
        for passage in items:
            group=_group_key(passage)
            slot=(passage.node_id,passage.kind)
            version=(*group[2:],passage.source_length)
            if slot in identity and identity[slot]!=version:
                raise SourceIntegrityError("conflicting authorised source versions")
            identity[slot]=version
            span_groups[group].append(passage)
        for spans in span_groups.values():
            ordered=sorted(spans,key=lambda p:(p.start,p.end))
            for i,p in enumerate(ordered):
                for other in ordered[i+1:]:
                    if other.start>=p.end: break
                    end=min(p.end,other.end)
                    if p.text[other.start-p.start:end-p.start]!=other.text[:end-other.start]:
                        raise SourceIntegrityError("inconsistent authorised overlap")
        if prepared_search is not None: prepared_search["validated"]=items
    budget = max(0, budget)
    selected: list[Fragment] = []
    # choose() 只维护 selected_by_source；selected 在尾部一次性展开。
    selected_version = 0
    decisions: dict[int, str] = {}
    unmatched_names=set()
    if prepared_search is not None and "direct" in prepared_search:
        explicit,weights,continuity,tail_index,folded,first=prepared_search["direct"]
        unmatched_names=prepared_search.get("identity_unmatched",set())
    else:
        explicit = {x.lower() for x in _QUOTED.findall(hints)}
        strong = explicit | {x.lower() for x in required if x}
        aliases = aliases or {}
        if checks is not None:
            from app.llm.continuation_identity import IdentityNames
            resolver=IdentityNames.coerce(aliases)
            terms=resolver.terms_for(hints)
            strong.update(n.lower() for n in terms)
            # A short known name inside the longer author's explicit name
            # is not a lexical expansion seed for another identity.
            unmatched_names={n.lower() for n in resolver.owners if n not in terms}
        else:
            alias_count = Counter(alias.lower() for values in aliases.values() for alias in set(values))
            lower_hints = hints.lower()
            for name, values in aliases.items():
                names = [name.lower(), *(v.lower() for v in values if alias_count[v.lower()] == 1)]
                if any(name in lower_hints for name in names if len(name) >= 2):
                    strong.update(name for name in names if len(name) >= 2)
        # Latest authorised original tail offers scene clues, but may not license
        # other material; it is only a weak expansion source.
        continuity = [i for i, p in enumerate(items) if p.kind == "node" and p.continuity]
        tail_index = max(continuity, key=lambda i: (items[i].order, items[i].end), default=None)
        query_terms = (_ngrams(hints)-unmatched_names) | strong
        folded = [_fold(p.text) for p in items]
        first_frequency: dict[str,set[str]] = {}
        weights = _weights(items, query_terms, strong, direct=True,frequency_out=first_frequency,folded=folded)
        terms_by_node: dict[str, dict[str, float]] = {}
        for term, weight in weights.items():
            for node_id in first_frequency[term]:
                terms_by_node.setdefault(node_id, {})[term] = weight
        first = [hit for i,p in enumerate(items)
                 if p.node_id in terms_by_node
                 for hit in _clusters(p,i,terms_by_node[p.node_id],1,folded=folded[i])]

        if prepared_search is not None:
            prepared_search["direct"]=(explicit,weights,continuity,tail_index,folded,first)
            prepared_search["identity_unmatched"]=unmatched_names

    # A proposal changes at most one source group. Track exact render cost
    # incrementally; never repeatedly sort and render all already-selected
    # chapters for each unsuccessful candidate.
    selected_by_source: dict[tuple,list[Fragment]] = {}
    headers = {"node": _TEXT_HEADER, "summary": _SUMMARY_HEADER, "distant": _DISTANT_HEADER}
    counts = dict.fromkeys(headers, 0)
    units = dict.fromkeys(headers, 0)

    def body_cost(group):
        total=0
        for f in group:
            p=f.passage
            complete=f.start==0 and p.source_length is not None and f.end==p.source_length
            label=f"{p.title}（{'全文' if complete else '节选'} {f.start}:{f.end}）"
            total+=len(label)+1+(f.end-f.start)
        return total

    def render_cost(counts_,units_):
        # 只收取实际存在的分组标题和分隔符。第一个块的外部分隔由 pack 预留。
        sizes = [units_[kind] + (counts_[kind]-1)*2 + len(header)+1
                 for kind, header in headers.items() if counts_[kind]]
        return sum(sizes) + 2 * max(0, len(sizes)-1)

    def choose(f: Fragment, *, forced: bool = False) -> bool:
        nonlocal selected_version
        key=_group_key(f.passage)
        # A remote optional scene must not reintroduce a known unrelated
        # promise or an isolated old vow when a verified release did not fit.
        if not forced and f.reason not in ("history_evidence", "continuity") and any(
                _group_key(b.passage)==key and f.start<b.end and b.start<f.end for b in blocked):
            return False
        old=selected_by_source.get(key,[])
        if any(s.start<=f.start and s.end>=f.end for s in old):
            return True
        kind=f.passage.kind
        if kind == "node" and recent_ids is not None and f.passage.node_id not in recent_ids:
            kind = "distant"
        if not old:
            # Fast path: one new source group; compute the same render cost
            # inline without dict copies or re-merging.
            passage = f.passage
            complete = f.start == 0 and passage.source_length is not None and f.end == passage.source_length
            label = f"{passage.title}（{'全文' if complete else '节选'} {f.start}:{f.end}）"
            new_count = counts[kind] + 1
            new_unit = units[kind] + len(label) + 1 + (f.end - f.start)
            if not forced:
                total = 0
                blocks = 0
                for other_kind, header in headers.items():
                    if other_kind == kind:
                        count_value, unit_value = new_count, new_unit
                    else:
                        count_value, unit_value = counts[other_kind], units[other_kind]
                    if not count_value:
                        continue
                    total += unit_value + (count_value - 1) * 2 + len(header) + 1
                    blocks += 1
                if total + 2 * (blocks - 1 if blocks > 1 else 0) > budget:
                    return False
            counts[kind] = new_count
            units[kind] = new_unit
            selected_by_source[key] = [f]
            selected_version += 1
            return True
        proposal=_merge([*old,f])
        next_counts=dict(counts)
        next_units=dict(units)
        next_counts[kind]+=len(proposal)-len(old)
        next_units[kind]+=body_cost(proposal)-body_cost(old)
        if not forced and render_cost(next_counts,next_units)>budget:
            return False
        counts.update(next_counts)
        units.update(next_units)
        selected_by_source[key]=proposal
        selected_version += 1
        return True

    blocked=list(checks.unbound) if checks is not None else []
    for i, p in enumerate(items):
        if p.pinned or p.node_id in pins:
            choose(Fragment(p, p.start, p.end, "pinned"), forced=True)
            decisions[i] = "pinned"

    def cost_with(fragments):
        """Trial the same merged source groups and headers as choose, without new scans."""
        n=dict(counts);u=dict(units)
        pending=defaultdict(list)
        for f in fragments:pending[_group_key(f.passage)].append(f)
        for key,additions in pending.items():
            old=selected_by_source.get(key,[])
            proposal=_merge([*old,*additions])
            p=additions[0].passage
            kind="distant" if p.kind=="node" and recent_ids is not None and p.node_id not in recent_ids else p.kind
            n[kind]+=len(proposal)-len(old)
            u[kind]+=body_cost(proposal)-body_cost(old)
        return render_cost(n,u)

    # Reserve latest tail before independent evidence. One clear causal
    # question needs its reason AND verified result, not just its first mark.
    # Keep a real (possibly shortened) near tail whenever both fit together.
    paired=()
    if tail_index is not None:
        p = items[tail_index]
        size = min(len(p.text), _TAIL_MIN, max(1, budget // 3))
        if checks and checks.groups:
            permitted={id(q) for q in items}
            first_group=next((g for g in checks.groups if g.fragments and id(g.fragments[0].passage) in permitted),None)
            first_soft=first_group.fragments[0] if first_group else None
            reserve=(first_soft,) if first_soft is not None else ()
            # Exact literal pins were already handled above, and required
            # ranges outside items are not charged a second time.
            if (first_group and first_group.kind=="action" and first_group.status=="historical"
                    and len(first_group.fragments)==2 and all(id(f.passage) in permitted for f in first_group.fragments)):
                together=tuple(first_group.fragments)
                one_tail=Fragment(p,p.end-1,p.end,"continuity")
                if cost_with((*together,one_tail))<=budget:
                    reserve=paired=together
            if paired or (first_soft is not None and first_soft.passage is not p
                          and _group_key(first_soft.passage) not in selected_by_source):
                for _ in range(12):
                    if not size:break
                    tail=Fragment(p,p.end-size,p.end,"continuity")
                    if cost_with((*reserve,tail))<=budget:break
                    if size==1:
                        # A complete pair which cannot coexist with a real
                        # tail is not reserved. For the original single
                        # clue, retain the existing fallback behaviour.
                        size=0 if cost_with(reserve)<=budget else min(len(p.text),_TAIL_MIN,max(1,budget//3))
                        break
                    size=max(1,size//2)
        while size:
            f = Fragment(p, p.end - size, p.end, "continuity")
            if choose(f):
                decisions[tail_index] = "continuity"
                break
            size = size // 2
        # Honor the feasible two-piece reservation before broad soft
        # allocation. The normal two-layer allocator then accounts for every
        # group, finds these exact ranges already present, and marks genuine
        # later gaps. These remain ordinary optional fragments, never pins.
        if paired and cost_with(paired)<=budget:
            for f in paired:choose(f)

    # Reserve a compact evidence slice before broad lexical windows. This
    # is optional material, never promoted to an author pin. A changed state
    # needs its later change first, even when the old statement costs less.
    check_missing=[]
    if checks is not None:
        from app.llm import continuation_checks
        try:
            check_missing, deferred=continuation_checks.allocate_evidence(checks,items,choose)
            blocked.extend(deferred)
        except SourceIntegrityError:raise
        except (TypeError,ValueError,RuntimeError,ArithmeticError,LookupError,AttributeError) as exc:
            raise continuation_checks.ChecksUnavailable("optional allocation failed") from exc
    # Expand at most one round using specific, discriminative shared words
    # from a small number of strong hits, primarily their navigation/title.
    # No recursive expansion and no use of rejected secret text.
    if prepared_search is not None and "expansion" in prepared_search:
        second,rounds=prepared_search["expansion"]
    else:
        seeds = sorted(first, key=lambda h: (-h.score, items[h.index].order, h.start))[:8]
        seed_nodes = {items[h.index].node_id for h in seeds}
        expansion: set[str] = set()
        for h in seeds:
            p = items[h.index]
            if h.score >= 5:
                expansion.update(_ngrams(p.title + " " + p.navigation))
                expansion.update(_ngrams(p.text[h.start - p.start:h.end - p.start]))
        if tail_index is not None and not seeds:
            p = items[tail_index]
            expansion.update(_ngrams(p.text[-_TAIL_MIN:]))
        expansion -= set(weights) | unmatched_names
        # Favour shared, substantive phrases with two independent chapters;
        # generic terms recurring across most chapters are weak.
        second_frequency: dict[str, set[str]] = {}
        second_weights = _weights(items, expansion, set(), frequency_out=second_frequency,folded=folded)
        chapter_count = max(1, len({p.node_id for p in items}))
        second_terms = sorted(second_weights, key=lambda term: (-second_weights[term], term))
        second = []
        selected_terms = {}
        for term in second_terms:
            if len(term) < 2:
                continue
            found = second_frequency[term]
            if len(found) >= 2 and len(found) / chapter_count <= .60 and (not seed_nodes or found - seed_nodes):
                selected_terms[term] = second_weights[term]
            if len(selected_terms) >= _MAX_SECOND:
                break
        if selected_terms:
            second_by_node: dict[str, dict[str, float]] = {}
            for term, weight in selected_terms.items():
                for node_id in second_frequency[term]:
                    if node_id not in seed_nodes:
                        second_by_node.setdefault(node_id, {})[term] = weight
            second = [hit for i, p in enumerate(items)
                      if p.node_id in second_by_node
                      for hit in _clusters(p, i, second_by_node[p.node_id], 2, folded=folded[i])]
        # Old lexical expansion needs a direct match. Independent checked
        # history fragments above are not contingent on a lexical hit.
        if not first: second=[]
        rounds=2 if selected_terms and first else 1
        if prepared_search is not None: prepared_search["expansion"]=(second,rounds)

    # Keep original wording when both channels span the same fact. Summaries
    # able to match more strongly are independently eligible, not gated by text.
    hits = sorted(first + second, key=lambda h: (h.round, -h.score,
                  items[h.index].kind == "summary", items[h.index].order, h.start))
    by_node: dict[str, list[_Hit]] = defaultdict(list)
    for hit in hits:
        by_node[items[hit.index].node_id].append(hit)

    summary_index_version = -1
    node_full_fragments: set[str] = set()
    node_fragment_texts: dict[str, list[str]] = {}

    def duplicate_summary(hit: _Hit) -> bool:
        nonlocal summary_index_version, node_full_fragments, node_fragment_texts
        p = items[hit.index]
        if p.kind != "summary":
            return False
        # 已选片段只在成功 choose 时变化：按版本号懒建索引，避免每条摘要命中
        # 都线性扫描全部已选片段。
        if summary_index_version != selected_version:
            full: set[str] = set()
            texts: dict[str, list[str]] = {}
            for group in selected_by_source.values():
                for s in group:
                    sp = s.passage
                    if sp.kind != "node":
                        continue
                    texts.setdefault(sp.node_id, []).append(s.text)
                    if s.start == 0 and sp.source_length is not None and s.end == sp.source_length:
                        full.add(sp.node_id)
            node_full_fragments = full
            node_fragment_texts = texts
            summary_index_version = selected_version
        if p.node_id in node_full_fragments:
            return True
        quote = p.text[hit.start - p.start:hit.end - p.start].strip()
        # Exact containment is safe. Near-exact paraphrases are not guessed to
        # have identical meaning; leave them to budget ordering.
        evidence = node_fragment_texts.get(p.node_id, ())
        if any(quote and quote in text for text in evidence):
            return True
        # When every actually matching summary sentence is already present
        # verbatim in the selected original, do not add incidental summary filler.
        relevant = [sentence.strip() for sentence in re.split(r"[。！？；\n]", quote)
                    if sentence.strip() and any(term in sentence.lower() for term in weights)]
        return bool(relevant) and all(any(sentence in text for text in evidence)
                                      for sentence in relevant)

    action_gap = False
    request_actions = re.findall(r"([\u4e00-\u9fff]{2})(?:的)?(?:结果|后果|结局)", hints)
    if request_actions:
        node_items=[p for p in items if p.kind=="node"]
        by_order=defaultdict(list)
        for p in node_items: by_order[p.order].append(p)
        for action in dict.fromkeys(request_actions):
            if action in {"动作","行动","承接","需要","查看","确认","明确","事情","事件","剧情"}:
                action_gap=True
                continue
            verb, obj = action
            anchor_hits=[h for h in first if items[h.index].kind=="node" and
                         action in items[h.index].text[h.start-items[h.index].start:h.end-items[h.index].start]]
            if explicit:
                anchor_hits=[h for h in anchor_hits if any(w in _fold(items[h.index].text[h.start-items[h.index].start:h.end-items[h.index].start]) for w in explicit)]
            pattern=re.compile(re.escape(verb)+r"(?:了|过|着|开|完|好|掉|起|上|下|到){0,3}"+re.escape(obj))
            candidates=[]
            def find_result(p,offset,confirmed):
                for match in pattern.finditer(p.text,offset):
                    before=list(_SENTENCE.finditer(p.text,max(0,match.start()-160),match.start()))
                    start=before[-1].end() if before else max(0,match.start()-100)
                    after=_SENTENCE.search(p.text,match.end())
                    end=after.end() if after else min(len(p.text),match.end()+160)
                    sentence=p.text[start:end]
                    immediate=p.text[max(start,match.start()-10):match.start()]
                    if re.search(r"打算|准备|想要|如果|尚未|没有|还没|不会|不曾",immediate): continue
                    if not re.search(r"了|终于|完成|结果|发现|露出|里面|成功|已经|交给|变成",sentence): continue
                    # 同章相隔很远也可能已换场，保留候选原句，但不能把另一人的
                    # 同类动作当成已核实结果。近距离承接或结果句重现锚点才消除缺口。
                    qualified=(confirmed and match.start()-offset <= _WINDOW_RADIUS) or bool(
                        explicit and any(w in _fold(sentence) for w in explicit))
                    return Fragment(p,p.start+start,p.start+end,"action_result" if qualified else "possible_action_result")
                return None
            for h in anchor_hits:
                p=items[h.index]
                local_start=h.start-p.start
                # Look after the literal intent, not after the entire first-hit
                # window: short scenes can already contain the actual completion.
                pos=p.text.find(action,local_start,h.end-p.start)
                f=find_result(p,pos+len(action),True) if pos>=0 else None
                if f: candidates.append(f);continue
                for following in by_order.get(p.order+1,[]):
                    f=find_result(following,0,False)
                    if f: candidates.append(f)
            unique=list(dict.fromkeys(candidates))
            if not unique:
                action_gap=True
            else:
                # At most two relevant results; uncertain cross-scene pronouns
                # never become an assertion of identity.
                accepted=[f for f in unique[:2] if choose(f)]
                if len(unique)!=1 or not accepted or any(f.reason!="action_result" for f in accepted):
                    action_gap=True

    accepted_hits: list[_Hit] = []
    # One lead per chapter, then separated windows. Keep new evidence in the
    # same chapter, rather than treating a selected tail as a whole-chapter hit.
    leads = {row[0] for row in by_node.values()}
    for hit in sorted(hits, key=lambda h: (h not in leads, h.round, -h.score,
                         items[h.index].kind == "summary", items[h.index].order, h.start)):
        p = items[hit.index]
        if duplicate_summary(hit):
            decisions.setdefault(hit.index, "duplicate")
            continue
        f = Fragment(p, hit.start, hit.end, "direct_match" if hit.round == 1 else "related_match")
        if choose(f):
            accepted_hits.append(hit)
            decisions[hit.index] = f.reason
        else:
            decisions.setdefault(hit.index, "budget")

    # Expand only relevant scenes / recent continuity. Short chapters may be
    # whole; long, unbroken padding is never automatically admitted.
    if tail_index is not None:
        p = items[tail_index]
        target = len(p.text) if len(p.text) <= _SHORT else min(1800, len(p.text))
        choose(Fragment(p, p.end - target, p.end, "continuity"))
    for hit in accepted_hits:
        p = items[hit.index]
        if p.kind == "node" and len(p.text) <= _SHORT:
            choose(Fragment(p, p.start, p.end, "relevant_scene"))
        elif p.kind == "node":
            choose(Fragment(p, max(p.start, hit.start - 180),
                            min(p.end, hit.end + 320), "scene_extension"))

    # Materialise the final selection from per-source groups once.
    selected = [piece for group in selected_by_source.values() for piece in group]
    # Never retain a redundant summary when its source is now wholly present.
    full_nodes = {f.passage.node_id for f in selected
                  if f.passage.kind == "node" and f.start == 0 and
                  f.passage.source_length is not None and f.end == f.passage.source_length}
    selected = [f for f in selected if f.passage.kind != "summary" or
                f.passage.node_id not in full_nodes or f.passage.pinned or
                f.passage.node_id in pins]
    selected = _merge(selected)
    by_passage=defaultdict(list)
    for f in selected: by_passage[f.passage].append(f)
    for i, p in enumerate(items):
        actual = by_passage[p]
        if actual:
            decisions[i] = "included_" + actual[0].reason
        else:
            decisions[i] = ("duplicate" if p.kind == "summary" and p.node_id in full_nodes
                            else decisions.get(i, "low_relevance"))
    missing = tuple(term for term in required if not any(term.lower() in f.text.lower() for f in selected))
    if action_gap: missing += ("action_result",)
    missing += tuple(dict.fromkeys(check_missing))
    if tail_index is not None and not any(
        f.passage == items[tail_index] and f.end == items[tail_index].end
        for f in selected
    ):
        missing += ("recent_continuity",)
    adj, summaries = _render(selected)
    used = len(adj) + len(summaries) + (2 if adj and summaries else 0)
    if recent_ids is not None and counts["distant"]:
        # _render 的预览合并近远章，实际输出分块。未保留近章时只需替换标题。
        used += len(_DISTANT_HEADER)+1 if counts["node"] else len(_DISTANT_HEADER)-len(_TEXT_HEADER)
    return Selection(tuple(selected), adj,
                     [f.ref() for f in selected if f.passage.kind == "node"],
                     summaries, [f.ref() for f in selected if f.passage.kind == "summary"],
                     used, missing,
                     tuple({"node_id": p.node_id, "source_kind": p.kind,
                            "start": p.start, "end": p.end, "reason": decisions.get(i, "included")}
                           for i, p in enumerate(items)),
                     used > budget, rounds)







