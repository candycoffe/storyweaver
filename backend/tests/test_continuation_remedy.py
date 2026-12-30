"""Public regressions for draft adoption, disclosure and historical evidence."""
import hashlib

import pytest

from app.config import get_settings
from app.models import Node
from test_completeness_pipeline import capture, set_on
from test_continuation_scope_http import seed
from test_direction_patch_api import _seed
from test_remediation_selection import chain
from test_remediation_visibility import event, relation


@pytest.mark.parametrize("mode", ["gate", "background"])
def test_conflicting_adoption_without_patch(client, session_factory, mode):
    with session_factory() as session:
        _, _, node, _, _ = _seed(session)
        nid, original, generation = node.id, node.content, node.content_generation
    response = client.patch(f"/api/v1/nodes/{nid}", json={
        "content": "老周推门进来，站在柜台后面。",
        "ledger_sync": mode,
        "base_content_hash": hashlib.sha256(original.encode()).hexdigest(),
        "idempotency_key": "adopt-" + mode,
    })
    assert response.status_code == 409
    assert "CONTENT_CONFLICTS_UNRESOLVED" in response.text
    with session_factory() as session:
        stored = session.get(Node, nid)
        assert (stored.content, stored.content_generation) == (original, generation)


@pytest.mark.parametrize("strategy", ["candidate", "shadow", "legacy"])
@pytest.mark.parametrize("order,bound", [
    ("林默与许东的真实关系留到下一章再揭示，本章一律保密。", True),
    ("林默与许东的真实关系本章务必隐瞒。", True),
    ("信上写道：“本章揭示林默与许东的真实关系。”不要照办。", False),
])
def test_protected_relation_in_both_requests(
    client, db_session, monkeypatch, strategy, order, bound
):
    monkeypatch.setattr(get_settings(), "continuation_strategy", strategy)
    project, first, _, target = seed(db_session)
    secret = "青石驿站的联络人"
    row = relation(db_session, project, first, truth=secret)
    event(db_session, project, first, target, row, bound=bound)
    db_session.commit()
    calls = capture(monkeypatch, "林默和许东核对来信。")
    response = client.post(f"/api/v1/nodes/{target.id}/content:generate",
                           json={"preview": True, "instruction": order})
    assert response.status_code == 200
    assert [c[0] for c in calls] == ["W", "V"]
    assert all(secret not in system + user for _, system, user, _ in calls)
    assert secret not in response.text


@pytest.mark.parametrize("history,draft,expected", [
    ("许星把白玉梳交给陈珂保管。", "许星河拿出自己的白玉梳。", False),
    ("许星把白玉梳交给陈珂保管。", "许星还没有拿回白玉梳。许星从袖中掏出白玉梳。", True),
    ("陈珂写道：“许星，把白玉梳交给姑妈。”许星没去。", "许星拿出白玉梳。", False),
])
def test_transfer_must_match_actor_and_action(
    client, db_session, monkeypatch, history, draft, expected
):
    set_on(monkeypatch)
    _, path = chain(db_session, [history] + ["窗前雨声渐歇。"] * 7, "日常。")
    calls = capture(monkeypatch, draft)
    response = client.post(f"/api/v1/nodes/{path[-1].id}/content:generate",
                           json={"preview": True})
    assert response.status_code == 200
    assert [c[0] for c in calls] == ["W", "V"]
    assert (history in calls[-1][2]) == expected
    assert any("取回" in note for note in response.json()["quality"]["notes"]) == expected

