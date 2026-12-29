"""候选选材的内存读模型。数据库授权与稿件有效性在进入该层前完成。"""
from dataclasses import dataclass, field
from app.llm.context_budget import Fit
from app.llm.context_manifest import REASON_BUDGET, REASON_EMPTY, REASON_INCLUDED, REASON_TRUNCATED
from app.llm.continuation_selection import select_continuation, _render, _TEXT_HEADER, _DISTANT_HEADER


@dataclass(frozen=True)
class Part:
    key: str
    text: str
    refs: list
    priority: int = 0
    pinned: bool = False
    constraint_subject: str = ""


@dataclass(frozen=True)
class CandidateFit(Fit):
    sections: dict = field(default_factory=dict)
    refs: dict = field(default_factory=dict)
    omitted: dict = field(default_factory=dict)
    reasons: tuple = ()
    missing: tuple = ()
    rounds: int = 0
    used_chars: int = 0
    fixed_chars: int = 0

    def update_manifest(self, blocks, allowed):
        degraded = super().update_manifest(blocks, allowed)
        for block in blocks:
            if not allowed.get(block.id, True):
                continue
            if block.id in ("adjacent_chapters", "chapter_summaries") and not block.text:
                kind = "node" if block.id == "adjacent_chapters" else "summary"
                matches = [r for r in self.reasons if r.get("source_kind") == kind and
                           r.get("part_key",block.id)==block.id]
                if matches:
                    block.dropped = True
                    block.reason = REASON_BUDGET if any(r["reason"] == "budget" for r in matches) else "low_relevance"
                continue
            if block.id not in self.omitted:
                continue
            block.text = self.sections.get(block.id, "")
            block.source_refs = self.refs.get(block.id, [])
            block.dropped = not bool(block.text)
            block.truncated = bool(block.text) and (self.omitted[block.id] > 0 or any(r.get("partial") for r in block.source_refs))
            if block.text:
                block.reason = REASON_TRUNCATED if block.truncated else REASON_INCLUDED
            else:
                decisions = [r["reason"] for r in self.reasons if r.get("part_key") == block.id]
                block.reason = REASON_BUDGET if "budget" in decisions else (
                    "low_relevance" if decisions else REASON_EMPTY)
            degraded |= block.reason == REASON_BUDGET
        return degraded or self.over_budget or bool(self.missing)


def pack(*, passages, parts, hints, aliases, available, pinned, required=(), recent_ids=None):
    # Reserve room for continuity and independent text search before optional
    # background; pinning may exceed the soft budget but cannot bypass policy.
    sections, refs, omitted = {}, {}, {}
    decisions = []
    cost = 0
    fixed_cost=0
    parts = sorted(parts, key=lambda p: (not p.pinned, -p.priority, p.key))
    chosen = set()
    seen = set()

    def contribution(p):
        val = p.text
        if sections.get(p.key) and "\n" in val and val.startswith("【"):
            val = val.split("\n", 1)[1]
        return val

    def add(i):
        nonlocal cost, fixed_cost
        p = parts[i]
        val = contribution(p)
        if not val:
            return
        prev = sections.get(p.key)
        delimiter = "\n" if prev else ""
        sections[p.key] = (prev or "") + delimiter + val
        delta=len(val)+(1 if prev else 2)
        cost += delta
        if p.pinned: fixed_cost += delta
        # Identical refs for the exact transmitted part must not multiply.
        existing = refs.setdefault(p.key, [])
        for ref in p.refs:
            if ref not in existing:
                existing.append(ref)
        chosen.add(i)

    pending = []
    for i, p in enumerate(parts):
        omitted.setdefault(p.key, 0)
        identity = (p.key, p.text)
        if not p.text:
            decisions.append({"part_key": p.key, "reason": "empty"})
            continue
        if identity in seen:
            decisions.append({"part_key": p.key, "reason": "duplicate"})
            continue
        seen.add(identity)
        if p.pinned or (p.priority >= 1 and cost + len(contribution(p)) + 2 <= available // 3):
            add(i)
        else:
            pending.append(i)
    picked = select_continuation(passages=passages, hints=hints, budget=max(0, available-cost-2),
                                recent_ids=recent_ids,
                                aliases=aliases, required=required, pins=pinned)
    adjacent, adjacent_refs = picked.adjacent, picked.adjacent_refs
    distant = ""
    if recent_ids is not None:
        # One selected range, one rendering, one manifest entry. Far evidence
        # is not the adjacent chapter block and follows its own exclusion.
        near_frags=[f for f in picked.fragments if f.passage.kind=="node" and f.passage.node_id in recent_ids]
        far_frags=[f for f in picked.fragments if f.passage.kind=="node" and f.passage.node_id not in recent_ids]
        adjacent,_=_render(near_frags)
        adjacent_refs=[f.ref() for f in near_frags]
        distant,_=_render(far_frags)
        if distant:
            distant=distant.replace(_TEXT_HEADER, _DISTANT_HEADER, 1)
        sections["related_memory"]=distant
        refs["related_memory"]=[f.ref() for f in far_frags]
        omitted["related_memory"]=sum(1 for r in picked.decisions if r.get("source_kind")=="node" and r.get("node_id") not in recent_ids and not r["reason"].startswith("included_"))
    material_cost=len(adjacent)+len(distant)+len(picked.summaries)+sum(2 for part in (adjacent,distant,picked.summaries) if part)
    for i in pending:
        p = parts[i]
        if p.priority < 1:
            omitted[p.key] += 1
            decisions.append({"part_key": p.key, "reason": "low_relevance"})
            continue
        if cost + material_cost + len(contribution(p)) + 2 > available:
            omitted[p.key] += 1
            decisions.append({"part_key": p.key, "reason": "budget"})
            continue
        add(i)
    for i in sorted(chosen):
        decisions.append({"part_key": parts[i].key, "reason": "included"})
    total=material_cost+cost
    source_decisions=tuple({**r,"part_key":("chapter_summaries" if r.get("source_kind")=="summary" else
                     "adjacent_chapters" if recent_ids is None or r.get("node_id") in recent_ids else "related_memory")}
                     for r in picked.decisions)
    return CandidateFit(
        adjacent, adjacent_refs, picked.summaries, picked.summary_refs, False,
        any(r.get("partial") for r in adjacent_refs),
        any(r.get("partial") for r in picked.summary_refs), total > available,
        sections, refs, omitted, source_decisions + tuple(decisions), picked.missing, picked.rounds, total, fixed_cost)

