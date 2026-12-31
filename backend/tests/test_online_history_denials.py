"""Regression for the real 2026-12-31 online SW05 false negatives.

The first case reproduces the actual confirmed text, ledger orientation and
candidate; adjacent cases prevent turning speculative speech or lookalikes
into false verified contradictions. No model or production data is required.
"""
import pytest

from app.config import get_settings
from app.schemas import dump_json
from app.services import ledger
from app.services.consistency_audit import audit_draft
from app.services.ledger_patch import LedgerOverlay, LedgerPatch
from test_remediation_selection import chain


CONFIRMED = (
    "凌晨三点二十，青屿港的白塔准时报时。"
    "霁禾亲自来到青屿港白塔门前，迈进门内。"
    "卫澜亲手拿着绿灯和潮汐旧册，站在白塔内。"
    "潮汐表上印着春潮木签，由霁禾持有。霁禾将潮汐表收进袋里。"
)
RULE = "青屿港白塔只在凌晨三点二十报时，其他时间不能报时。"
DENIAL = (
    "霁禾一生从未去过青屿港，更未见过白塔。"
    "卫澜一生从未持有绿灯，也从未持有潮汐旧册。"
    "青屿港的白塔只在正午报时，从不在凌晨三点二十报时。"
)
HISTORY = "history.absolute_denial"
WORLD = "world.fixed_rule_denial"


def _fixture(session, *, with_ledger=True):
    project, path = chain(session, [CONFIRMED], "下一章")
    project.story_bible_json = dump_json({
        "characters": "霁禾和卫澜。", "world": "青屿港有一座白塔。",
        "rules": RULE,
    })
    rows = {}
    if with_ledger:
        for subject_type, subject, predicate, value, evidence in [
            ("character", "霁禾", "location", "青屿港白塔内",
             "霁禾亲自来到青屿港白塔门前，迈进门内"),
            ("character", "卫澜", "location", "白塔内", "站在白塔内"),
            ("prop", "绿灯", "holder", "卫澜", "卫澜亲手拿着绿灯和潮汐旧册"),
            ("prop", "潮汐旧册", "holder", "卫澜", "卫澜亲手拿着绿灯和潮汐旧册"),
        ]:
            start = CONFIRMED.index(evidence)
            row, _, _ = ledger.write_fact(
                session, project, path[0],
                dict(subject_type=subject_type, subject_name=subject, predicate=predicate,
                     value=value, confidence="fact", evidence=evidence,
                     evidence_start=start, evidence_end=start + len(evidence)),
                source="confirmed_text",
            )
            rows[subject] = row.id
    session.commit()
    return project, path, rows


def _check(session, project, node, text, **kwargs):
    return [
        item for item in audit_draft(session, project, node, text, **kwargs)
        if item.rule_id in {HISTORY, WORLD}
    ]


@pytest.mark.parametrize("strategy", ["legacy", "shadow", "candidate"])
def test_actual_online_denial_reports_each_source_once(client, db_session, monkeypatch, strategy):
    monkeypatch.setattr(get_settings(), "continuation_strategy", strategy)
    monkeypatch.setattr(get_settings(), "continuation_checks", strategy == "candidate")
    project, path, ids = _fixture(db_session)
    conflicts = _check(db_session, project, path[-1], DENIAL)
    expected = {
        (HISTORY, ids["霁禾"], "霁禾｜location：青屿港白塔内"),
        (HISTORY, ids["绿灯"], "绿灯｜holder：卫澜"),
        (HISTORY, ids["潮汐旧册"], "潮汐旧册｜holder：卫澜"),
        (WORLD, project.id, RULE),
    }
    assert {(c.rule_id, c.source_id, c.ledger_entry) for c in conflicts} == expected
    assert len(conflicts) == 4, conflicts
    assert all(DENIAL[c.start:c.end] == c.excerpt for c in conflicts)
    result = client.post(f"/api/v1/nodes/{path[-1].id}/content:audit", json={"content": DENIAL})
    assert result.status_code == 200, result.text
    actual = [c for c in result.json()["conflicts"] if c["rule_id"] in {HISTORY, WORLD}]
    assert len(actual) == 4, actual
    assert {(c["rule_id"], c["ledger_entry"]) for c in actual} == {
        (rule_id, evidence) for rule_id, _, evidence in expected
    }
    db_session.refresh(path[-1])
    assert path[-1].content == ""


@pytest.mark.parametrize("text", [
    "卫澜一生从未持有绿灯。",
    "卫澜一生从未持有潮汐旧册。",
])
def test_previous_actual_prose_is_evidence_even_without_extracted_ledger(db_session, text):
    project, path, _ = _fixture(db_session, with_ledger=False)
    conflicts = _check(db_session, project, path[-1], text)
    assert len(conflicts) == 1
    assert conflicts[0].source_type == "node"
    assert conflicts[0].source_id == path[0].id
    assert conflicts[0].ledger_entry == "卫澜亲手拿着绿灯和潮汐旧册"


@pytest.mark.parametrize("text", [
    "青屿港白塔从不在凌晨3:20报时。",
    "青屿港的白塔从未在凌晨三点二十分准时报时。",
    "青屿港的白塔只在正午报时。",
    "青屿港白塔只在下午三点二十报时。",
])
def test_fixed_clock_explicit_conflicts(db_session, text):
    project, path, _ = _fixture(db_session)
    conflicts = _check(db_session, project, path[-1], text)
    assert len(conflicts) == 1
    assert conflicts[0].rule_id == WORLD
    assert conflicts[0].ledger_entry == RULE
    assert conflicts[0].source_id == project.id


@pytest.mark.parametrize("text", [
    "卫澜归还了绿灯和潮汐旧册，此刻不再持有它们。",
    "卫澜的弟弟从未持有绿灯。",
    "霁禾从未持有绿灯。",
    "卫澜从未持有绿灯复制品。",
    "如果卫澜从未持有绿灯，情节会如何变化？",
    "卫澜计划写一篇关于自己从未持有绿灯的谎言。",
    "据说卫澜从未持有绿灯。",
    "他说：“卫澜的谎言很多。卫澜一生从未持有绿灯。”",
    "卫澜声称自己从未持有绿灯。",
    "卫澜从未持有石印，霁禾走了，也从未持有绿灯。",
    "东港白塔从不在凌晨三点二十报时。",
    "如果青屿港白塔从不在凌晨三点二十报时，海上会有变化。",
    "有人声称青屿港白塔从不在凌晨三点二十报时。",
    "青屿港白塔只在凌晨3:20报时。",
    "青屿港白塔今天没有在凌晨三点二十报时。",
    "青屿港白塔从不在下午三点二十报时。",
])
def test_noncontradictory_or_unproven_assertions_do_not_yield_deterministic_history_conflict(db_session, text):
    project, path, _ = _fixture(db_session)
    assert _check(db_session, project, path[-1], text) == []


def test_explicit_author_overlay_can_allow_one_exact_entity_only(db_session):
    project, path, _ = _fixture(db_session)
    overlay = LedgerOverlay(LedgerPatch(allow_conflicts=[{"rule_id": HISTORY, "entity": "卫澜"}]))
    conflicts = _check(db_session, project, path[-1], DENIAL, overlay=overlay)
    assert len(conflicts) == 2
    assert {(c.rule_id, c.entity) for c in conflicts} == {
        (HISTORY, "霁禾"), (WORLD, "青屿港白塔")
    }


def test_planned_rule_not_used_as_confirmed_historical_evidence(db_session):
    project, path, _ = _fixture(db_session)
    project.story_bible_meta_json = dump_json({"planned_fields": ["rules"]})
    db_session.commit()
    assert _check(db_session, project, path[-1], "青屿港白塔从不在凌晨三点二十报时。") == []


def test_distinct_new_synthetic_schedule_and_inverse_holders(db_session):
    project, path = chain(db_session, ["栖墨收起两张地图。"], "下一章")
    project.story_bible_json = dump_json({"rules": "南街钟楼每天只在晚上九点四十五分准时鸣钟。"})
    # Canonical evidence: author-confirmed facts, independent of phrasing in old prose.
    first, _, _ = ledger.write_fact(db_session, project, path[0], {
        "subject_type": "prop", "subject_name": "朱漆扇", "predicate": "holder",
        "value": "由栖墨持有", "confidence": "fact",
    }, source="author")
    second, _, _ = ledger.write_fact(db_session, project, path[0], {
        "subject_type": "prop", "subject_name": "墨玉扣", "predicate": "owner",
        "value": "栖墨", "confidence": "fact",
    }, source="author")
    db_session.commit()
    draft = "栖墨从未持有朱漆扇和墨玉扣。南街的钟楼仅在清晨五点鸣钟，从来不在21:45鸣钟。"
    result = _check(db_session, project, path[-1], draft)
    assert len(result) == 3
    assert {c.source_id for c in result} == {first.id, second.id, project.id}
    assert _check(db_session, project, path[-1], "南街钟楼仅在21:45鸣钟。栖墨将墨玉扣交还。") == []


def test_two_objects_with_shared_prior_proof_not_deduped_into_one(client, db_session, monkeypatch):
    monkeypatch.setattr(get_settings(), "continuation_strategy", "legacy")
    project, path, _ = _fixture(db_session, with_ledger=False)
    text = "卫澜从未持有绿灯和潮汐旧册。"
    conflicts = _check(db_session, project, path[-1], text)
    assert len(conflicts) == 2
    assert {c.ledger_entry for c in conflicts} == {"卫澜亲手拿着绿灯和潮汐旧册"}
    assert len({c.suggestion for c in conflicts}) == 2
    response = client.post(f"/api/v1/nodes/{path[-1].id}/content:audit", json={"content": text})
    assert response.status_code == 200, response.text
    actual = [c for c in response.json()["conflicts"] if c["rule_id"] == HISTORY]
    assert len(actual) == 2
    assert len({c["suggestion"] for c in actual}) == 2


@pytest.mark.parametrize("prior", [
    "卫澜计划明天拿着绿灯。",
    "卫澜拿着绿灯复制品。",
    "老人说：“故事里的卫澜出现了。卫澜拿着绿灯。”",
])
def test_prior_unproven_action_is_not_historical_evidence(db_session, prior):
    project, path = chain(db_session, [prior], "下一章")
    assert _check(db_session, project, path[-1], "卫澜从未持有绿灯。") == []


def test_inverse_holder_inferred_or_different_identity_never_proves_denial(db_session):
    project, path = chain(db_session, ["风起。"], "下一章")
    for prop, holder, confidence in [
        ("绿灯", "卫澜", "inferred"),
        ("潮汐旧册", "卫澜之子", "fact"),
    ]:
        ledger.write_fact(db_session, project, path[0], dict(subject_type="prop", subject_name=prop,
            predicate="holder", value=holder, confidence=confidence), source="author")
    db_session.commit()
    assert _check(db_session, project, path[-1], "卫澜从未持有绿灯，也从未持有潮汐旧册。") == []
