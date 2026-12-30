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
    evidence_origin: str = ""
    evidence_text: str = ""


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
        return degraded or self.over_budget or any(not code.startswith("history_") for code in self.missing)


def pack(*, passages, parts, hints, aliases, available, pinned, required=(), recent_ids=None, checks=None, prepared_search=None):
    # Reserve room for continuity and independent text search before optional
    # background; pinning may exceed the soft budget but cannot bypass policy.
    sections, refs, omitted = {}, {}, {}
    decisions = []
    cost = 0
    fixed_cost=0
    wanted={(p.key,r.get("id")) for g in (checks.groups if checks else ()) for p in g.parts for r in p.refs if r.get("id")}
    def wanted_row(p):return any((p.key,r.get("id")) in wanted for r in p.refs) if wanted else False
    parts = sorted(parts,key=lambda p:(not p.pinned,not wanted_row(p),-p.priority,p.key))
    chosen = set()
    chosen_order = []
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
        chosen_order.append(i)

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
        if (checks and any(g.kind=="action" and g.status=="historical" and len(g.fragments)==2
                           for g in checks.groups)
                and p.key=="story_facts" and not p.pinned
                and p.text.strip()=="【故事事实】\n（暂无故事事实）"):
            # This placeholder has no actual fact to preserve. Consider it
            # after a coherent causal pair, not before; if sent, charge it.
            pending.append(i)
            continue
        # Nonmandatory background gets a smaller first share when concrete
        # history is waiting. Exact pins remain independent of soft limits.
        cap=available//3
        if checks and checks.groups:
            reserve=sum(len(f.text)+len(f.passage.title)+40 for f in checks.fragments())
            cap=min(cap,max(0,available-reserve))
        if p.pinned or (wanted_row(p) and cost+len(contribution(p))+2<=available) or (p.priority >= 1 and cost + len(contribution(p)) + 2 <= cap):
            add(i)
        else:
            pending.append(i)
    picked = select_continuation(passages=passages, hints=hints, budget=max(0, available-cost-2),
                                recent_ids=recent_ids,
                                aliases=aliases, required=required, pins=pinned, checks=checks, prepared_search=prepared_search)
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
        if p.priority < 1 and not wanted_row(p):
            omitted[p.key] += 1
            decisions.append({"part_key": p.key, "reason": "low_relevance"})
            continue
        if cost + material_cost + len(contribution(p)) + 2 > available:
            omitted[p.key] += 1
            decisions.append({"part_key": p.key, "reason": "budget"})
            continue
        add(i)
    # The state row and its literal corroboration are different things.
    # Under the extension, if an exact *same-origin* original was delivered
    # by the text chooser, keep the state and its row ref but do not repeat
    # the already delivered embedded quote. Unselected or differently
    # sourced text never removes evidence. No third selection pass.
    if checks is not None and sections.get("ledger_facts"):
        delivered = {}
        for f in picked.fragments:
            if f.passage.kind=="node":
                delivered.setdefault(f.passage.node_id,[]).append(f.text)
        rewritten=[]
        saved=0
        for i in chosen_order:
            p=parts[i]
            if p.key!="ledger_facts":continue
            val=p.text
            if rewritten and val.startswith("【") and "\n" in val:
                val=val.split("\n",1)[1]
            line="\n  原文证据："+p.evidence_text
            if (p.evidence_origin and p.evidence_text and val.endswith(line) and
                    any(p.evidence_text in text for text in delivered.get(p.evidence_origin,()))):
                val=val[:-len(line)]
                saved+=len(line)
                if p.pinned:fixed_cost-=len(line)
            rewritten.append(val)
        if saved:
            updated="\n".join(rewritten)
            if len(sections["ledger_facts"])-len(updated)!=saved:
                raise ValueError("inconsistent evidence removal accounting")
            sections["ledger_facts"]=updated
            cost-=saved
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

