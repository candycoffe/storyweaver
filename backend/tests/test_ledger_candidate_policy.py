"""The opt-in product path isolates model candidates without loosening strict API."""
from copy import deepcopy

import pytest
from sqlalchemy import select

from app.models import NarrativeFact, NodeRevision
from test_ledger_sync import (
    GATE_FACT, ScriptedProvider, install_provider, make_project, make_node, save_node,
)

BODY = "林默在旧书店里擦杯子。雨声很轻。雨声很轻。潮汐表印着春潮木签。"


def bad_fact(reason):
    item = dict(subject_type="prop", subject_name="潮汐表", predicate="status",
                value="具体标记", confidence="fact", evidence="潮汐表印着春潮木签")
    if reason == "not_in_text":
        item["evidence"] = "从来没有出现的证据"
    elif reason == "position_mismatch":
        item.update(evidence_start=0, evidence_end=2)
    elif reason == "ambiguous_quote":
        item["evidence"] = "雨声很轻"
    elif reason == "literal_mismatch":
        item["value"] = "印着青铜鱼"
    return item


@pytest.mark.parametrize("reason", ["not_in_text", "position_mismatch", "ambiguous_quote", "literal_mismatch"])
def test_safe_candidate_partial_writes_only_valid_with_one_call(client, session_factory, monkeypatch, reason):
    project = make_project(client)
    node = make_node(client, project, content="旧稿。")
    parsed = deepcopy(GATE_FACT)
    parsed["facts"].append(bad_fact(reason))
    provider = ScriptedProvider(parsed)
    install_provider(monkeypatch, provider)
    request = dict(ledger_sync="gate", ledger_candidate_policy="safe_partial", idempotency_key="mixed")
    reply = save_node(client, node["id"], BODY, **request)
    assert reply.status_code == 200, reply.text
    result = reply.json()
    job = result["ledger_sync"]
    assert result["content"] == BODY and job["status"] == "partial" and job["skipped"] == 1
    assert job["result"]["invalid_evidence_skipped"] == {"facts": 1}
    assert job["result"]["invalid_evidence_reasons"] == {reason: 1}
    assert job["result"]["no_changes"] is False
    # No duplicate model calls, writes, or revisions; a changed policy is not a replay.
    again = save_node(client, node["id"], BODY, **request)
    assert again.status_code == 200 and again.json()["ledger_sync"]["id"] == job["id"]
    changed = save_node(client, node["id"], BODY, ledger_sync="gate", idempotency_key="mixed")
    assert changed.status_code == 409
    assert provider.calls == 1
    with session_factory() as s:
        facts = s.scalars(select(NarrativeFact).where(NarrativeFact.project_id == project)).all()
        assert [(x.subject_name, x.value) for x in facts] == [("林默", "旧书店")]
        assert len(s.scalars(select(NodeRevision).where(NodeRevision.node_id == node["id"])).all()) == 1


def test_all_invalid_candidate_is_partial_not_no_change(client, monkeypatch):
    project = make_project(client)
    node = make_node(client, project, content="旧稿。")
    provider = ScriptedProvider({"facts": [bad_fact("not_in_text")], "relations": [], "events": []})
    install_provider(monkeypatch, provider)
    reply = save_node(client, node["id"], BODY, ledger_sync="gate", ledger_candidate_policy="safe_partial")
    assert reply.status_code == 200
    job = reply.json()["ledger_sync"]
    assert job["status"] == "partial" and job["result"]["no_changes"] is False and job["skipped"] == 1
    assert client.get(f"/api/v1/projects/{project}/ledger").json()["facts"] == []
    assert provider.calls == 1


def test_explicit_extract_old_strict_and_safe_partial_coexist(client, monkeypatch):
    project = make_project(client)
    node = make_node(client, project, content=BODY)
    batch = deepcopy(GATE_FACT)
    batch["facts"].append(bad_fact("not_in_text"))
    provider = ScriptedProvider(batch)
    install_provider(monkeypatch, provider)
    url = f"/api/v1/projects/{project}/ledger:extract"
    strict = client.post(url, json={"node_id": node["id"]})
    assert strict.status_code == 422
    assert client.get(f"/api/v1/projects/{project}/ledger").json()["facts"] == []
    partial = client.post(url, json={"node_id": node["id"], "ledger_candidate_policy": "safe_partial"})
    assert partial.status_code == 200, partial.text
    result = partial.json()
    assert result["status"] == "partial" and result["invalid_evidence_reasons"] == {"not_in_text": 1}
    assert [x["subject_name"] for x in result["facts"]] == ["林默"]
