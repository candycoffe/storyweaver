"""Continuation check integration and safe reporting, shared by HTTP and Agent."""
from __future__ import annotations

import hashlib
import json

from app.config import get_settings
from app.errors import AppError
from app.models import Node
from functools import lru_cache
from sqlalchemy import select, func, literal, bindparam
from app.services.consistency_audit import Conflict


def enabled(mode="generate"):
    settings=get_settings()
    return mode=="generate" and settings.continuation_strategy=="candidate" and settings.continuation_checks


def visible_conflicts(conflicts, visibility, context=None):
    """Keep hard blockers, never bring excluded or hidden evidence back out.

    The local audit has exact row provenance. The writing-side snapshot contains
    only permitted parts; a row missing from it cannot become a rewrite hint
    via full-state deterministic rules. Unknown/old snapshots fail closed.
    """
    visible=[]
    hidden=[]
    policy=getattr(context,"policy",None)
    block_allowed=getattr(context,"policy_allowed",{})
    history=getattr(context,"checks_history",None)
    keys={"narrative_fact":"ledger_facts","character_relation":"ledger_relations",
          "narrative_event":"open_events","setting_item":"character_cards"}
    excludes=set(policy.author_excludes) if policy else set()
    allowed_refs=set()
    if history is not None:
        allowed_refs={(part.key,ref.get("id")) for part in history.parts for ref in part.refs}
    def authorised(item):
        if item.source_type == "node":
            return bool(policy and history and policy.source_allowed("node") and item.source_id not in excludes
                        and any(p.kind=="node" and p.node_id==item.source_id and item.ledger_entry in p.text
                                for p in history.passages))
        if item.source_type == "story_bible":
            # The completeness-history snapshot deliberately excludes project
            # metadata; validate against the already scoped story-facts block,
            # including its authorised reference and exact visible text.
            block=context.block("story_facts") if context is not None else None
            return bool(policy and block and policy.source_allowed("story_bible") and
                        item.source_id not in excludes and "story_facts" not in excludes and block_allowed.get("story_facts",False)
                        and block.included and item.ledger_entry.rstrip("。") in block.text
                        and any(ref.get("id")==item.source_id for ref in block.source_refs))
        key=keys.get(item.source_type)
        if (policy is None or not key or not item.source_id or item.source_id in excludes
                or key in excludes or not block_allowed.get(key,False)
                or not policy.source_allowed(item.source_type)):
            return False
        # Setting cards are project-owned by the deterministic entity loader.
        # Legal card references may be budget-dropped; individual exclusions
        # plus the category gate still apply.
        if item.source_type=="setting_item":
            return True
        return (key,item.source_id) in allowed_refs
    for item in conflicts:
        if not authorised(item) or any(visibility.restricted(value) for value in (
                item.label,item.excerpt,item.ledger_entry,item.suggestion,item.entity)):
            hidden.append(item)
        else:
            visible.append(item)
    # Warnings concerning an out-of-scope row are local diagnostics only.
    # At least one hidden hard blocker is represented by one generic action,
    # irrespective of how many protected rows or values exist.
    if any(c.severity=="error" for c in hidden):
        visible.append(Conflict(rule_id="ledger.scoped_review",label="正文一致性待核",
            severity="error",start=0,end=0,excerpt="",ledger_entry="",
            suggestion="请核对本稿与已确认的约束。",entity=""))
    return visible


def related_rewrite_groups(inspection, conflicts, semantic=None):
    """Only supplement evidence for an already-selected genuine blocker."""
    if inspection is None:return ()
    material=[" ".join((item.excerpt,item.ledger_entry,item.entity))
              for item in conflicts if item.severity=="error"]
    material.extend(f.get("excerpt","") for f in (semantic or {}).get("findings",[])
                    if f.get("severity")=="FAIL" and f.get("excerpt"))
    return tuple(g for g in getattr(inspection,"groups",()) if len(g.subject)>=2
                 and len(g.object)>=2 and any(g.subject in item and g.object in item for item in material))[:6]


@lru_cache(maxsize=1)
def _snapshot_statement():
    """Private, project-scoped version fence; one SQL statement, no manuscript.

    Public ledger writes append immutable snapshots. Their identity and
    invalidation/quarantine fields distinguish A->B->A and expired versions.
    Legacy/import rows with no version need actual field values, not timestamps.
    Related author/target source metadata includes same-second policy changes.
    """
    from app.models import (Project, NarrativeFact, CharacterRelation, NarrativeEvent,
                            LedgerStateChange, NodeSummary, SettingItem, OutlineItem, BeatCard)
    def packed(model, names, where, order):
        table=model.__table__
        rows=select(func.json_array(*(table.c[n] for n in names)).label("row_stamp")).where(where).order_by(table.c[order]).subquery()
        return select(func.group_concat(rows.c.row_stamp,literal("\n"))).scalar_subquery()
    project_id = bindparam("snapshot_project_id")
    versions=LedgerStateChange.__table__
    parts=[packed(LedgerStateChange,("seq","kind","entry_id","scope_node","source","generation","content_hash",
                                    "invalidated","quarantine_reason","evidence_start","evidence_end"),
                  versions.c.project_id==project_id,"seq")]
    for kind,model in (("fact",NarrativeFact),("relation",CharacterRelation),("event",NarrativeEvent)):
        t=model.__table__
        controlled=select(versions.c.seq).where(versions.c.project_id==project_id,
                                      versions.c.kind==kind,versions.c.entry_id==t.c.id).exists()
        parts.append(packed(model,tuple(c.key for c in t.columns),(t.c.project_id==project_id)&~controlled,"id"))
    parts.append(packed(Project,("id","title","theme","writing_style_json","story_bible_json",
                 "story_bible_meta_json","generation_settings_json","user_id","status","work_type"),
                 Project.id==project_id,"id"))
    parts.append(packed(Node,("id","parent_id","title","summary","core","content_generation",
                 "outline_item_id","updated_at"),Node.project_id==project_id,"id"))
    parts.append(packed(NodeSummary,("id","node_id","content_generation","revision_id","source_hash",
                 "summary","source_refs_json","status"),NodeSummary.project_id==project_id,"id"))
    parts.append(packed(SettingItem,("id","type","name","role","description","traits_json","tags_json"),
                 SettingItem.project_id==project_id,"id"))
    for model in (OutlineItem,BeatCard):
        parts.append(packed(model,tuple(c.key for c in model.__table__.columns),
                            model.project_id==project_id,"id"))
    # Single SELECT gives one SQLite read snapshot. Hash does not leave the
    # process or go into source refs, diagnostics, or author-visible errors.
    return select(*parts)


def input_snapshot(session, project_id):
    # Only cache the SQL expression. Actual values are read at every fence.
    payload=session.execute(_snapshot_statement(), {"snapshot_project_id": project_id}).one()
    h=hashlib.sha256()
    for value in payload:
        raw=(value or "").encode("utf-8")
        h.update(len(raw).to_bytes(8,"big"));h.update(raw)
    return h.hexdigest()


def verify_input_snapshot(session,project_id,stamp):
    if input_snapshot(session,project_id)!=stamp:
        raise AppError(409,"CONTEXT_SOURCE_CHANGED","续写依据已经变化，请重新发起本次请求。")


def source_fingerprint(context):
    """Hash the server's authorised snapshot, never disclose its hidden content."""
    if context is None or context.checks_history is None:return None
    history=context.checks_history
    def normal(value):
        if isinstance(value,(frozenset,set)):return sorted(value)
        if isinstance(value,(tuple,list)):return [normal(item) for item in value]
        if isinstance(value,dict):return {k:normal(v) for k,v in value.items()}
        return value
    h=hashlib.sha256()
    def add(value):
        h.update(json.dumps(normal(value),ensure_ascii=False,sort_keys=True,default=str,
                            separators=(",",":")).encode("utf-8"));h.update(b"\n")
    add(context.source_stamp)
    add(getattr(context,"input_stamp",None))
    add(context.policy.as_dict() if context.policy else None)
    add(tuple(context.visibility.forbidden))
    for p in history.passages:
        add((p.node_id,p.title,p.order,p.kind,p.start,p.end,p.revision,p.content_hash,
             p.summary_id,hashlib.sha256(p.text.encode()).hexdigest()))
    for part in sorted(history.parts,key=lambda x:(x.key,x.text,json.dumps(x.refs,sort_keys=True,default=str))):
        add((part.key,part.text,part.refs))
    return h.hexdigest()


def validate_timeline(session, context):
    """Compare confirmed generations/edits in batches, not the full history.

    Same-request context, entity and effective ledger views remain frozen;
    no re-reading source text during window fitting. A subsequent actual
    generation/review may not mix a changed target ancestry into that snapshot.
    """
    validator=getattr(context,"validate_inputs",None)
    if validator is not None:validator()
    expected=context.source_stamp[0] if context.source_stamp else ()
    if not expected:return
    ids=[item[0] for item in expected]
    project_id = context.policy.project_id
    for start in range(0, len(ids), 400):
        batch = ids[start:start+400]
        # Compare the same five live fields on every check. Keep only one
        # batch in memory, including the parent across the batch boundary.
        rows = session.execute(select(Node.id, Node.content_generation, Node.updated_at,
                                      Node.parent_id, Node.project_id).where(Node.id.in_(batch)))
        live = {key: (generation, updated, parent, project)
                for key, generation, updated, parent, project in rows}
        for i, (key, generation, updated) in enumerate(expected[start:start+400], start):
            parent = ids[i-1] if i else None
            if live.get(key) != (generation, updated, parent, project_id):
                raise AppError(409,"CONTEXT_SOURCE_CHANGED","续写依据已经变化，请重新发起本次请求。")


def finish_report(report, inspection, context=None):
    """Notes and completeness describe only the returned draft/actual context."""
    if inspection is not None:
        for note in inspection.notes:
            if note not in report.notes:report.notes.append(note)
        report.history_partial=bool(report.history_partial or inspection.history_partial)
    if context is not None:
        diagnostics=(context.attempt_budgets[-1] if context.attempt_budgets else context.selection_diagnostics)
        if diagnostics.get("history_coverage")=="partial":
            report.history_partial=True
            note="本次实际写作仅覆盖部分有依据的历史线索。"
            if note not in report.notes:report.notes.append(note)
    if report.history_partial:
        report.passed=False
    if report.semantic=="skipped" and report.review_complete is None:
        report.review_complete=False
    if report.review_complete is False:
        report.passed=False
