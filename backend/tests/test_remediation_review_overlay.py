"""Permanent regressions: patch review state, actual messages, cache and preview rollback."""
from __future__ import annotations

import json
from dataclasses import FrozenInstanceError

import pytest

from app.config import get_settings
from app.llm.base import LLMResult
from app.llm.providers import FakeProvider
from app.models import Node, Project
from app.services import ledger
from app.services.ledger_patch import LedgerPatch, build_overlay
from app.services.review_state import load_review_state
from test_continuation_matrix_entry import ordinary, sse

OLD = "鸢尾旧站"
NEW = "乌木书馆"
SIBLING = "珊瑚亭禁区"
KEPT = "手腕不可负重"
DIRECTION = "移动至新地点"
DRAFT = "沈青放下纸卷，慢慢合上门。"


def seed(client, session_factory):
    pid = client.post("/api/v1/projects", json={"title": "隔离补丁"}).json()["id"]
    def node(name, parent=None):
        r = client.post(f"/api/v1/projects/{pid}/nodes", json={
            "title": name, "summary": "继续场景", "parent_id": parent,
            "content": "短场景。" if parent is None else "",
        })
        assert r.status_code == 201, r.text
        return r.json()["id"]
    root = node("根")
    target = node("甲", root)
    sibling = node("乙", root)
    assert client.post(f"/api/v1/nodes/{sibling}/select").status_code == 200
    with session_factory() as db:
        project = db.get(Project, pid)
        def fact(n, name, predicate, value):
            return ledger.write_fact(db, project, db.get(Node, n), dict(
                subject_type="character", subject_name=name, predicate=predicate, value=value,
            ), source="author")[0]
        old = fact(root, "沈青", "location", OLD)
        fact(root, "沈青", "限制", KEPT)
        fact(sibling, "沈青", "location", SIBLING)
        fid = old.id
        db.commit()
    assert client.post(f"/api/v1/nodes/{target}/select").status_code == 200
    return pid, root, target, sibling, fid


def patch(fid, add=True):
    evidence = {"direction_quote": DIRECTION, "ledger_entry": "作者依据"}
    ops = [{"type": "supersede_fact", "target_fact_id": fid, "evidence": evidence}]
    if add:
        ops.append({"type": "add_fact", "subject_name": "沈青", "subject_type": "character",
                    "predicate": "location", "value": NEW, "confidence": "fact",
                    "evidence": evidence})
    return {"operations": ops, "summary": "地点修正"}


def capture(monkeypatch):
    calls = []
    state = {"fail": False}
    oldjson = FakeProvider.generate_json
    def writer(self, *, user, system, **kw):
        calls.append(("writer", system + "\n" + user))
        return LLMResult(text=DRAFT, model=self.model)
    def stream(self, *, user, system, on_delta, **kw):
        calls.append(("writer", system + "\n" + user))
        on_delta(DRAFT)
        return LLMResult(text=DRAFT, model=self.model)
    def reviewer(self, *, user, system, task, **kw):
        if task != "semantic_audit":
            return oldjson(self, user=user, system=system, task=task, **kw)
        calls.append(("review", system + "\n" + user))
        findings = []
        if state["fail"]:
            state["fail"] = False
            findings.append({"rule_id": "semantic.hollow_assertion", "severity": "FAIL",
                             "excerpt": "慢慢合上门", "reason": "动作尚需明确", "suggestion": "放慢动作"})
        return LLMResult(text=json.dumps({"findings": findings}, ensure_ascii=False), model=self.model)
    monkeypatch.setattr(FakeProvider, "generate_text", writer)
    monkeypatch.setattr(FakeProvider, "generate_text_stream", stream)
    monkeypatch.setattr(FakeProvider, "generate_json", reviewer)
    return calls, state


@pytest.mark.parametrize("strategy", ["legacy", "shadow", "candidate"])
@pytest.mark.parametrize("add", [False, True])
@pytest.mark.parametrize("entry", ["ordinary", "sse"])
def test_patch_review_effective_state_and_rewrite(client, session_factory, monkeypatch, strategy, add, entry):
    monkeypatch.setattr(get_settings(), "continuation_strategy", strategy)
    pid, root, target, sibling, fid = seed(client, session_factory)
    calls, state = capture(monkeypatch)
    state["fail"] = True
    result = (ordinary if entry == "ordinary" else sse)(client, target, {
        "preview": True, "direction": DIRECTION, "ledger_patch": patch(fid, add),
        "author_excludes": ["ledger_facts"],
    })
    assert result["content"] == DRAFT
    assert [kind for kind, _ in calls] == ["writer", "review", "writer", "review"]
    for kind, text in calls:
        assert SIBLING not in text
        if kind == "review":
            assert OLD not in text
            from app.services.continuation_flow import enabled
            if enabled():
                assert NEW not in text and KEPT not in text
            else:
                assert (NEW in text) == add
                assert KEPT in text
    # The temporary state is never persisted by preview and does not contaminate
    # the next request, even after semantic feedback rewriting.
    with session_factory() as db:
        state_read = load_review_state(db, db.get(Project, pid), db.get(Node, target))
        assert OLD in {row.value for row in state_read.facts}
        assert NEW not in {row.value for row in state_read.facts}
        assert db.get(Node, target).content in (None, "")
    calls.clear()
    ordinary(client, target, {"preview": True})
    reviews = [text for kind, text in calls if kind == "review"]
    assert reviews and OLD in reviews[0] and NEW not in reviews[0] and SIBLING not in reviews[0]


@pytest.mark.parametrize("strategy", ["legacy", "shadow", "candidate"])
def test_manual_audit_cache_keys_include_patch_and_scope(client, session_factory, monkeypatch, strategy):
    monkeypatch.setattr(get_settings(), "continuation_strategy", strategy)
    _, _, target, _, fid = seed(client, session_factory)
    calls, _ = capture(monkeypatch)
    url = f"/api/v1/nodes/{target}/content:audit"
    base = {"content": DRAFT, "ledger_patch": patch(fid, True)}
    for _ in range(2):
        r = client.post(url, json=base)
        assert r.status_code == 200, r.text
    assert len(calls) == 1 and NEW in calls[0][1] and OLD not in calls[0][1]
    other = {**base, "ledger_patch": patch(fid, False)}
    assert client.post(url, json=other).status_code == 200
    assert len(calls) == 2 and NEW not in calls[-1][1] and OLD not in calls[-1][1]
    # Even a patch note change with identical semantic render changes the
    # author-approved review state identity.
    assert client.post(url, json={**other, "ledger_patch": {**other["ledger_patch"], "summary": "另一意图"}}).status_code == 200
    assert len(calls) == 3
    assert client.post(url, json={"content": DRAFT}).status_code == 200
    assert len(calls) == 4 and OLD in calls[-1][1] and NEW not in calls[-1][1]


def test_immutable_review_fact_view_with_and_without_setting_id(client, session_factory):
    pid, root, target, sibling, fid = seed(client, session_factory)
    from app.models import SettingItem
    with session_factory() as db:
        project, node = db.get(Project, pid), db.get(Node, target)
        item = SettingItem(project_id=pid, type="character", name="北川")
        db.add(item)
        db.flush()
        ledger.write_fact(db, project, db.get(Node, root), {
            "subject_type": "character", "subject_name": "北川", "subject_id": item.id,
            "predicate": "location", "value": "银座",
        }, source="author")
        overlay = build_overlay(db, project, LedgerPatch.model_validate(patch(fid)), direction=DIRECTION, node_id=target)
        view = load_review_state(db, project, node, overlay)
        persistent = next(row for row in view.facts if row.subject_name == "北川")
        temporary = next(row for row in view.facts if row.value == NEW)
        assert persistent.subject_id == item.id and temporary.subject_id is None
        assert temporary.id.startswith("patch-fact-")
        assert persistent.source_identity != temporary.source_identity
        with pytest.raises(FrozenInstanceError):
            temporary.value = "不能原地改"

def test_supersede_does_not_reappear_from_extraction(client, session_factory):
    from app.services.ledger_patch import commit_overlay, filter_extraction_for_patch, resolve_patch_revoked_facts
    pid, root, target, sibling, fid = seed(client, session_factory)
    with session_factory() as db:
        project, node = db.get(Project, pid), db.get(Node, target)
        model = LedgerPatch.model_validate(patch(fid, False))
        overlay = build_overlay(db, project, model, direction=DIRECTION, node_id=target)
        raw = {"facts": [
            {"subject_name": "沈青", "subject_type": "character", "predicate": "location", "value": OLD},
            {"subject_name": "沈青", "subject_type": "character", "subject_id": "other-explicit-id", "predicate": "location", "value": OLD},
            {"subject_name": "沈青", "subject_type": "character", "predicate": "location", "value": NEW},
        ]}
        before = resolve_patch_revoked_facts(db, project, node, model)
        first, dropped = filter_extraction_for_patch(raw, model, revoked_facts=before)
        assert dropped == 1 and first["facts"] == raw["facts"][1:]
        commit_overlay(db, project, node, overlay)
        db.commit()
    with session_factory() as db:
        project, node = db.get(Project, pid), db.get(Node, target)
        after = resolve_patch_revoked_facts(db, project, node, model)
        filtered, dropped = filter_extraction_for_patch(raw, model, revoked_facts=after)
        assert dropped == 1 and filtered == first


def test_patch_same_description_events_and_knowledge_provenance(client, session_factory):
    pid, root, target, sibling, fid = seed(client, session_factory)
    with session_factory() as db:
        project, node, ancestor = db.get(Project, pid), db.get(Node, target), db.get(Node, root)
        relation = ledger.write_relation(db, project, ancestor, {
            "a_name":"沈青", "b_name":"北川", "surface":"邻居", "true_relation":"暗线",
            "known_by":{"沈青":False, "北川":False},
        }, source="author")[0]
        event = ledger.write_event(db, project, ancestor, {
            "kind":"reveal", "description":"相同描述", "state":"planned",
        }, source="author")[0]
        data = {"operations":[
            {"type":"update_known_by", "relation_id":relation.id, "known_by":{"沈青":True},
             "evidence":{"direction_quote":DIRECTION,"ledger_entry":"知情"}},
            {"type":"update_known_by", "relation_id":relation.id, "known_by":{"北川":True},
             "evidence":{"direction_quote":DIRECTION,"ledger_entry":"知情"}},
            {"type":"add_event", "kind":"reveal", "description":"相同描述",
             "state":"planned", "evidence":{"direction_quote":DIRECTION,"ledger_entry":"另一事件"}},
        ]}
        overlay = build_overlay(db, project, LedgerPatch.model_validate(data), direction=DIRECTION, node_id=target)
        view = load_review_state(db, project, node, overlay)
        row = next(r for r in view.relations if r.id == relation.id)
        assert json.loads(row.known_by_json) == {"沈青": True, "北川": True}
        assert row.valid_from_node == root and row._resolved_scope == root
        assert len({e.id for e in view.events if e.description == "相同描述"}) == 2
        assert event.id in {e.id for e in view.events}


def test_committed_patch_marker_is_bound_to_confirmed_generation_even_aba(client, session_factory):
    from app.services.ledger_patch import load_committed_patch, save_committed_patch, patch_hash
    from app.models import AppConfig
    pid, root, target, sibling, fid = seed(client, session_factory)
    model = LedgerPatch.model_validate(patch(fid, False))
    with session_factory() as db:
        node = db.get(Node, target)
        node.content = DRAFT
        node.content_generation += 1
        save_committed_patch(db, target, model, patch_hash(model))
        db.commit()
        assert load_committed_patch(db, target, require_current_version=True) is not None
        node.content = "修改过的稿。"
        node.content_generation += 1
        db.commit()
        assert load_committed_patch(db, target, require_current_version=True) is None
        node.content = DRAFT
        node.content_generation += 1
        db.commit()
        assert load_committed_patch(db, target, require_current_version=True) is None
        assert db.get(AppConfig, f"ledger_patch_commit:{target}") is not None
        assert load_committed_patch(db, target) is not None

def test_confirmed_history_survives_marker_clear_and_keeps_adoption_order(client, session_factory):
    from app.services.ledger_patch import (
        clear_committed_patch, load_committed_patch, load_confirmed_patch_snapshots,
        save_committed_patch, save_confirmed_patch_snapshot, patch_hash,
    )
    pid, root, target, sibling, fid = seed(client, session_factory)
    first = LedgerPatch.model_validate(patch(fid, False))
    second = LedgerPatch.model_validate({"operations":[{"type":"framing","description":"仅本次回忆",
        "evidence":{"direction_quote":DIRECTION,"ledger_entry":"回忆依据"}}]})
    with session_factory() as db:
        node = db.get(Node, target)
        node.content = DRAFT
        node.content_generation += 1
        save_committed_patch(db, target, first, patch_hash(first))
        save_confirmed_patch_snapshot(db, target, second, patch_hash(second))
        # Same digest is not another adopted historical patch.
        save_confirmed_patch_snapshot(db, target, first, patch_hash(first))
        clear_committed_patch(db, target)
        db.commit()
    with session_factory() as db:
        assert load_committed_patch(db, target) is None
        assert [patch_hash(x) for x in load_confirmed_patch_snapshots(db, target)] == [patch_hash(first), patch_hash(second)]
        node = db.get(Node, target)
        node.content = "新稿。"
        node.content_generation += 1
        db.commit()
        assert load_confirmed_patch_snapshots(db, target) == ()
        node.content = DRAFT
        node.content_generation += 1
        db.commit()
        assert load_confirmed_patch_snapshots(db, target) == ()

def test_patch_cleanup_does_not_treat_config_prefix_underlines_as_wildcards(client, session_factory):
    from app.models import AppConfig
    from app.services.ledger_patch import cleanup_orphan_committed_patches
    with session_factory() as db:
        other = "ledgerXpatchXsnapshot:ordinary-config"
        dead = "ledger_patch_snapshot:deleted-node"
        db.add_all([AppConfig(key=other,value="{}"), AppConfig(key=dead,value="{}")])
        db.commit()
        assert cleanup_orphan_committed_patches(db) == 1
        db.commit()
        assert db.get(AppConfig, other) is not None
        assert db.get(AppConfig, dead) is None
