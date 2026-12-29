"""Independent review, synthetic fixtures only. No sealed corpus or services."""
from sqlalchemy import select
import pytest
from app.models import Project, Node, NarrativeEvent, NodeRevision, LedgerSyncJob
from app.config import get_settings
from app.llm.providers import FakeProvider
from app.llm.base import LLMResult

def make_book(db,texts,plan="场中人整理一次交谈。"):
    p=Project(title="独立匿名复核")
    db.add(p);db.flush()
    path=[]
    for i,body in enumerate([*texts,""]):
        n=Node(project_id=p.id,parent_id=path[-1].id if path else None,title=("开场","交接","抵达","重拾","落幕")[i],summary=plan if i==len(texts) else "城郊小站。",content=body,status="selected")
        db.add(n);db.flush()
        if path: path[-1].selected_child_id=n.id
        path.append(n)
    db.commit()
    return p,path

def observe(mp):
    messages=[]
    def model(self,*,system,user,**kw):
        messages.append((system,user))
        return LLMResult(text="稻田里飞起两只灰雀。",model=self.model)
    mp.setattr(FakeProvider,"generate_text",model)
    return messages

def post(client,n,q):
    return client.post(f"/api/v1/nodes/{n.id}/content:generate",json={"instruction":q,"preview":True})

@pytest.mark.parametrize("mode",["legacy","shadow","candidate"])
@pytest.mark.parametrize("q",[
    "必须逐字引用前文原话「等第十章开门。」",
    "必须逐字引用第一章原话「等第十章开门。」",
    "必须逐字引用前文原话「等第十章开门。」以及第二章原话「最后一辆车赶上了。」",
])
def test_quote_chapter_reference_is_literal(q,mode,client,db_session,monkeypatch):
    from app.llm.context_manifest import content_hash
    p,path=make_book(db_session,["盆栽旁有一张纸。等第十章开门。有人这样写道。","最后一辆车赶上了。车身挂着草叶。"])
    monkeypatch.setattr(get_settings(),"continuation_strategy",mode)
    calls=observe(monkeypatch)
    response=post(client,path[-1],q)
    assert response.status_code==200, response.text
    assert calls
    manifest=response.json()["context_manifest"]
    required=next(b for b in manifest if b["id"]=="required_originals" and not b["dropped"])
    srcs=required["source_refs"]
    for node,literal in [(path[0],"等第十章开门。")]+([(path[1],"最后一辆车赶上了。")] if "以及" in q else []):
        refs=[r for r in srcs if r.get("node_id")==node.id and "start" in r and "end" in r]
        assert any(literal in node.content[r["start"]:r["end"]] and node.content[r["start"]:r["end"]] in calls[0][1] for r in refs),refs

@pytest.mark.parametrize("mode",["legacy","shadow","candidate"])
def test_removed_text_is_not_rescued_by_current_instruction(mode,client,db_session,monkeypatch):
    p,path=make_book(db_session,["结清账本后把票根夹进字典。","候车厅空了。"])
    monkeypatch.setattr(get_settings(),"continuation_strategy",mode)
    calls=observe(monkeypatch)
    q="必须逐字引用第一章原话「票根夹进字典」。"
    first=post(client,path[-1],q)
    assert first.status_code==200 and calls,first.text
    before=len(calls)
    r=client.patch(f"/api/v1/nodes/{path[0].id}",json={"content":"她把票根递给站长。","ledger_sync":"background","idempotency_key":"fresh-actual-quote"})
    assert r.status_code==200,r.text
    second=post(client,path[-1],q)
    assert second.status_code==422 and len(calls)==before,(second.status_code,len(calls))

def test_independent_replay_same_local_key_two_ordinary_nodes(client,db_session,session_factory):
    p,path=make_book(db_session,["作者已经确认甲稿。","作者已经确认乙稿。"])
    before={n.id:n.content_generation for n in path[:2]}
    for n,d in [(path[0],"月末归还便笺"),(path[1],"春天归还图册")]:
        payload={"content":n.content,"ledger_sync":"background","idempotency_key":"save-action-001",
            "ledger_patch":{"summary":"加入作者确认的计划","operations":[{"type":"add_event","kind":"foreshadow","state":"planned","description":d,
                    "keywords":["归还"],"related":["记录员"],"evidence":{"direction_quote":"留下约定","ledger_entry":"无已有事件"}}]}}
        a=client.patch(f"/api/v1/nodes/{n.id}",json=payload)
        b=client.patch(f"/api/v1/nodes/{n.id}",json=payload)
        assert a.status_code==b.status_code==200,(a.text,b.text)
        assert a.json()["ledger_sync"]["id"]==b.json()["ledger_sync"]["id"]
    with session_factory() as db:
        assert sorted(db.scalars(select(NarrativeEvent.description)))==sorted(["月末归还便笺","春天归还图册"])
        assert len(list(db.scalars(select(LedgerSyncJob))))==2
        assert list(db.scalars(select(NodeRevision)))==[]
        assert all(db.get(Node,i).content_generation==g for i,g in before.items())

