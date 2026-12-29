"""Additional independent synthetic author operations, intentionally ordinary Chinese author language."""
import pytest
from app.config import get_settings
from app.llm.providers import FakeProvider
from app.llm.base import LLMResult
from app.models import Project, Node, NarrativeEvent,NodeRevision,LedgerSyncJob
from app.services import ledger
from sqlalchemy import select
from test_independent_fresh import make_book,observe

@pytest.mark.parametrize("mode",["legacy","shadow","candidate"])
@pytest.mark.parametrize("veto",["本章不得泄露陶宁与方哲的真实关系。","本章严禁公开陶宁与方哲的真实关系。"])
def test_author_plain_language_veto_overrides_bound_reveal(mode,veto,client,db_session,monkeypatch,caplog):
    p,path=make_book(db_session,["陶宁与方哲在雨棚下等待。","两人一起走到站口。"])
    r=ledger.write_relation(db_session,p,path[0],{
        "a_name":"陶宁","b_name":"方哲","surface":"合作关系",
        "true_relation":"钟面上的墨水暗记是西桥白鸽",
        "facade":True,"known_by":{"陶宁":False,"读者":False}},source="author")[0]
    ledger.write_event(db_session,p,path[0],{
        "kind":"reveal","description":"两人准备决定是不是公开关系",
        "state":"planned","related":[r.id],"planned_reveal_node":path[-1].id},source="author")
    db_session.commit()
    monkeypatch.setattr(get_settings(),"continuation_strategy",mode)
    calls=observe(monkeypatch)
    url=f"/api/v1/nodes/{path[-1].id}/content:generate"
    positive=client.post(url,json={"instruction":"描写两人重逢。","preview":True})
    assert positive.status_code==200,positive.text
    assert "钟面上的墨水暗记是西桥白鸽" in "".join(calls[0])
    calls.clear()
    negative=client.post(url,json={"instruction":"描写两人重逢。","settings":{"constraints":veto},"preview":True})
    assert negative.status_code==200,negative.text
    assert calls and all("钟面上的墨水暗记是西桥白鸽" not in s+u and "可以揭穿" not in s+u for s,u in calls)

def test_replay_scoped_to_node_author_really_writes_both_plans(client,db_session,session_factory):
    p,path=make_book(db_session,["甲：记事员答应月末归还便笺。","乙：记事员答应春天归还图册。"])
    before={n.id:n.content_generation for n in path[:2]}
    for n,d in [(path[0],"月末归还便笺"),(path[1],"春天归还图册")]:
        payload={"content":n.content,"ledger_sync":"background","idempotency_key":"two-local-saves",
            "ledger_patch":{"summary":"确认计划","operations":[{"type":"add_event","kind":"foreshadow","state":"planned","description":d,
                    "keywords":[d[-4:]],"related":["记事员"],"evidence":{"direction_quote":d,"ledger_entry":"无已有事件"}}]}}
        a=client.patch(f"/api/v1/nodes/{n.id}",json=payload)
        c=client.patch(f"/api/v1/nodes/{n.id}",json=payload)
        assert a.status_code==c.status_code==200,(a.text,c.text)
        assert a.json()["ledger_sync"]["id"]==c.json()["ledger_sync"]["id"]
    with session_factory() as db:
        assert sorted(db.scalars(select(NarrativeEvent.description)))==sorted(["月末归还便笺","春天归还图册"])
        assert len(list(db.scalars(select(LedgerSyncJob))))==2
        assert list(db.scalars(select(NodeRevision)))==[]
        assert all(db.get(Node,i).content_generation==g for i,g in before.items())

