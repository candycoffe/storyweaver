"""Current state material must distinguish stable identity, not erase ambiguity."""
import json
import pytest

from app.config import get_settings
from app.models import Node,Project,SettingItem
from app.services import ledger
from test_completeness_pipeline import capture,set_on
from test_completeness_history_security import make_project,preview,message
from test_completeness_history_remaining import make_chain


@pytest.mark.parametrize("case",["same_display_unique_alias","distinct_prefix"])
def test_current_author_limitations_follow_exact_named_stable_identity(client,db_session,monkeypatch,case):
    set_on(monkeypatch)
    monkeypatch.setattr(get_settings(),"context_budget_chars",700)
    pid=make_project(client,"码头访客")
    ids,target=make_chain(client,pid,["昨日医师写下需要留意的伤势。"])
    names=["苏启","苏启明"] if case=="distinct_prefix" else ["苏启","苏启"]
    aliases=[[],[]] if case=="distinct_prefix" else [["松声"],["远澜"]]
    cards=[SettingItem(project_id=pid,type="character",name=n,description="独立旅客",
                       traits_json=json.dumps({"aliases":a},ensure_ascii=False)) for n,a in zip(names,aliases)]
    db_session.add_all(cards);db_session.flush()
    values=["左掌骨折，不能提重篮","右踝受伤，不能跑上坡"]
    rows=[]
    for card,value in zip(cards,values):
        row,*_=ledger.write_fact(db_session,db_session.get(Project,pid),db_session.get(Node,ids[0]),
                     {"subject_type":"character","subject_name":card.name,"subject_id":card.id,
                      "predicate":"limitation","value":value},source="author")
        rows.append(row)
    db_session.commit()
    actor="苏启明" if case=="distinct_prefix" else "远澜"
    sentence=actor+"扶着栏杆。"
    calls=capture(monkeypatch,sentence)
    result=preview(client,target,instruction="观察"+actor+"现在的状态。")
    assert [c[0] for c in calls]==["W","V"]
    print("IDENTITY_CURRENT_LIMIT",case,[(c[0],values[0] in message(c),values[1] in message(c)) for c in calls])
    assert values[1] in message(calls[0]) and values[0] not in message(calls[0])
    assert values[0] not in message(calls[1])
    assert values[1] in message(calls[1])
    if case=="same_display_unique_alias":
        assert "同名个体#" in message(calls[0])
    material={r["id"] for b in result["context_manifest"] if b["id"]=="ledger_facts" and not b["dropped"]
              for r in b["source_refs"] if r.get("type")=="narrative_fact"}
    assert rows[1].id in material and rows[0].id not in material
    assert not result["quality"]["blocked"]
