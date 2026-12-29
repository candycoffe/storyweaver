"""Independent S03/S04/S05/V02 variations using new synthetic evidence."""

import pytest
from sqlalchemy import select

from app.errors import AppError
from app.llm.ledger_extraction import validate_confirmed_extraction
from app.models import LedgerStateChange, Node, Project
from app.services import ledger


def make_branch(db):
    project = Project(title="分支复核")
    db.add(project)
    db.flush()
    path = []
    for index in range(5):
        node = Node(project_id=project.id, title=str(index), summary="车站",
                    parent_id=path[-1].id if path else None)
        db.add(node)
        db.flush()
        path.append(node)
    sibling = Node(project_id=project.id, title="另一站", summary="旅途", parent_id=path[1].id)
    db.add(sibling)
    db.flush()
    return project, path, sibling


PLACE = {"subject_name": "许橙", "predicate": "location", "value": "车站"}


@pytest.mark.parametrize("kind", ["fact", "relation"])
def test_edit_earlier_cutoff_from_later_chapter_and_clear(session_factory, kind):
    with session_factory() as db:
        p, path, sibling = make_branch(db)
        pid, ids = p.id, [node.id for node in path] + [sibling.id]
        fields = PLACE if kind == "fact" else {"a_name": "许橙", "b_name": "长风"}
        row = ledger.create_entry(db, p, kind, fields, node=path[1])
        rid = row.id
        db.commit()

    def check(cutoff, expected):
        with session_factory() as db:
            ledger.update_entry(db, pid, kind, rid,
                                {"valid_from_node": ids[1], "valid_to_node": cutoff}, node_id=ids[4])
            db.commit()
        with session_factory() as db:
            for phase in ("before", "after"):
                slot = 0 if kind == "fact" else 1
                actual = [len(ledger.collect_valid(db, pid, [], node_id, phase=phase)[slot])
                          for node_id in ids]
                assert actual == expected

    check(ids[2], [0, 1, 0, 0, 0, 1])
    check(ids[3], [0, 1, 1, 0, 0, 1])
    check(None, [0, 1, 1, 1, 1, 1])


@pytest.mark.parametrize("editing", [False, True])
def test_shared_start_cannot_hide_cross_branch_cutoff(db_session, editing):
    p, path, sibling = make_branch(db_session)
    payload = {"valid_from_node": path[1].id, "valid_to_node": sibling.id}
    if editing:
        entry = ledger.create_entry(db_session, p, "fact", PLACE, node=path[0])
    with pytest.raises(AppError) as caught:
        if editing:
            ledger.update_entry(db_session, p.id, "fact", entry.id, payload, node_id=path[-1].id)
        else:
            ledger.create_entry(db_session, p, "fact", {**PLACE, **payload}, node=path[-1])
    assert caught.value.code == "LEDGER_INVALID_SCOPE"
    assert len(db_session.scalars(select(LedgerStateChange)).all()) == int(editing)


def test_model_owns_keeps_both_objects_without_private_flags(db_session):
    p, path, _ = make_branch(db_session)
    items = ["铜铃", "车票"]
    for node, value in zip(path, items):
        ledger.apply_extraction(db_session, p, node, {
            "facts": [{"subject_name": "许橙", "predicate": "owns", "value": value}]
        })
    rows = ledger.collect_valid(db_session, p.id, [], path[-1].id)[0]
    assert {row.value for row in rows} == set(items)


def test_author_reaffirms_same_inferred_value_before_revision(db_session):
    p, path, _ = make_branch(db_session)
    ledger.write_fact(db_session, p, path[0], {**PLACE, "confidence": "inferred"})
    ledger.write_fact(db_session, p, path[0], PLACE, source="author")
    ledger.invalidate_node_state(db_session, p.id, path[0].id)
    rows = ledger.collect_valid(db_session, p.id, [], path[-1].id)[0]
    assert [(row.value, row.confidence, row.source) for row in rows] == [("车站", "fact", "author")]


@pytest.mark.parametrize("body", [
    "许橙未在车站。", "许橙没有站在车站。", "许橙没在车站。",
    "许橙明天在车站。", "明天，许橙会在车站等候。", "许橙将会在车站。",
    "若是许橙在车站，他们便能碰面。", "许橙不曾到车站。",
    "司机说：“许橙在车站。”", "许橙似乎还在车站。",
])
def test_weak_place_claim_not_recorded_as_present(body):
    data = {"facts": [{**PLACE, "evidence": "车站"}]}
    with pytest.raises(AppError) as caught:
        validate_confirmed_extraction(data, body, strict=True)
    assert caught.value.code == "LEDGER_EVIDENCE_UNCERTAIN"
    assert validate_confirmed_extraction(data, body, strict=False)["facts"] == [None]


@pytest.mark.parametrize("body", [
    "许橙在车站，等候明天的首班车。", "许橙在车站望着‘未来’的招牌。",
    "许橙在车站，司机说：“明天再来。”",
])
def test_present_place_before_other_modifier(body):
    data = {"facts": [{**PLACE, "evidence": "车站"}]}
    assert validate_confirmed_extraction(data, body, strict=True)["facts"][0]["value"] == "车站"


@pytest.mark.parametrize("reason,code", [
    (None, None), ("stop", None), ("cancelled", "AI_CANCELLED"),
    ("length", "LLM_TRUNCATED"), ("content_filter", "LLM_INCOMPLETE"),
])
def test_extraction_checks_finish_reason_even_for_valid_json(session_factory, monkeypatch, reason, code):
    from app.llm.base import LLMResult
    from app.llm.ledger_extraction import run_ledger_extraction
    from app.llm.service import LLMService

    def fake_result(self, **kwargs):
        return {"no_changes": True}, LLMResult(text='{"no_changes":true}', model="fake-test",
                                                finish_reason=reason)

    monkeypatch.setattr(LLMService, "generate_json", fake_result)
    args = dict(project_id="synthetic", project_title="复核", node_title="车站", node_summary="旅途",
                text="许橙到了车站。", existing_summary="", strict=True, allow_empty=False,
                session_factory=session_factory, max_attempts=1)
    if code is None:
        assert run_ledger_extraction(**args).no_changes
    else:
        with pytest.raises(AppError) as caught:
            run_ledger_extraction(**args)
        assert caught.value.code == code


@pytest.mark.parametrize("strict", [True, False])
@pytest.mark.parametrize("facts", [[{**PLACE, "evidence": "许橙到了车站。"}], "无法判断"])
def test_no_changes_cannot_hide_malformed_or_nonempty_entries(session_factory, monkeypatch, strict, facts):
    from app.llm.base import LLMResult
    from app.llm.ledger_extraction import run_ledger_extraction
    from app.llm.service import LLMService

    def fake_result(self, **kwargs):
        return {"no_changes": True, "facts": facts}, LLMResult(text="{}", model="fake-test")

    monkeypatch.setattr(LLMService, "generate_json", fake_result)
    with pytest.raises(AppError) as caught:
        run_ledger_extraction(project_id="synthetic", project_title="复核", node_title="车站",
                              node_summary="旅途", text="许橙到了车站。", existing_summary="",
                              strict=strict, allow_empty=True, session_factory=session_factory, max_attempts=1)
    assert caught.value.code == "LLM_INVALID_SCHEMA"
