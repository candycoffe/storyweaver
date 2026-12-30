"""Public actual cross-session writes during author generation/review."""
import json
import pytest
from sqlalchemy import select
from app.models import Node,Project,LedgerStateChange,AgentDraft
from app.llm.providers import FakeProvider
from app.llm.base import LLMResult
from app.errors import AppError
from app.services import ledger
from app.routers import tree
from test_completeness_pipeline import set_on,make_agent,toolctx
from test_completeness_history_security import make_project
from test_completeness_history_remaining import make_chain

DRAFT="温岚和程远在柜台整理来信。"
OLD_SECRET="翠檐信社旧联络暗记。"
NEW_SECRET="白鹤门后另有密函。"


def seeded(client,db,kind):
    p=make_project(client,"交错核验")
    ids,n=make_chain(client,p,["温岚在柜台整理来信。","远处汽笛响了一声。"])
    project=db.get(Project,p);root=db.get(Node,ids[0])
    rel=None
    if kind in ("relation","event"):
        rel=ledger.write_relation(db,project,root,{"a_name":"温岚","b_name":"程远","surface":"同事",
              "true_relation":OLD_SECRET,"facade":True,"known_by":{"温岚":"partial","程远":False}},source="author")[0]
        event=ledger.write_event(db,project,root,{"kind":"reveal","state":"planned","description":"两人核对来信",
            "related":[rel.id],"planned_reveal_node":n},source="author")[0]
        item=rel if kind=="relation" else event
    else:
        item=ledger.write_fact(db,project,root,{"subject_type":"character","subject_name":"温岚",
                  "predicate":"状态","value":"正常活动"},source="confirmed_text" if kind=="invalidated" else "author")[0]
    db.commit()
    return p,ids,n,item.id


def actual_change(factory,p,ids,item,kind):
    with factory() as other:
        if kind=="relation":
            ledger.update_entry(other,p,"relation",item,{"true_relation":NEW_SECRET,"known_by":{"温岚":False,"程远":False}},
                                node_id=ids[0],source="author")
        elif kind=="event":
            ledger.update_entry(other,p,"event",item,{"state":"recovered"},node_id=ids[1],source="author")
        elif kind=="invalidated":
            ledger.invalidate_node_state(other,p,ids[0])
        else:
            ledger.update_entry(other,p,"fact",item,{"value":"已死亡"},node_id=ids[0],source="author")
            if kind=="aba":ledger.update_entry(other,p,"fact",item,{"value":"正常活动"},node_id=ids[0],source="author")
        other.commit()


@pytest.mark.parametrize("kind,stage",[("fact","writer"),("relation","writer"),("event","writer"),
                 ("aba","writer"),("invalidated","writer"),("fact","truncation"),("relation","reviewer"),
                 ("event","manual_recheck"),("fact","sse"),("fact","direct"),("fact","plan")])
def test_concurrent_ledger_changes_stop_at_actual_boundary(client,db_session,session_factory,monkeypatch,kind,stage):
    set_on(monkeypatch)
    p,ids,target,item=seeded(client,db_session,kind)
    calls=[];changed=[]
    def change():
        if not changed:
            if stage=="plan":
                from sqlalchemy import update
                with session_factory() as other:
                    n=other.get(Node,target);old_stamp=n.updated_at
                    other.execute(update(Node).where(Node.id==target).values(
                        summary="本章严禁揭示两人的隐藏关系。",updated_at=old_stamp))
                    other.commit()
            else:actual_change(session_factory,p,ids,item,kind)
            changed.append(True)
    def writer(self,*,system,user,**kw):
        calls.append(("W",system,user))
        if stage in {"writer","truncation","sse","direct","plan"}:change()
        if stage=="truncation":raise AppError(502,"LLM_TRUNCATED","模拟输出截断",True)
        return LLMResult(DRAFT,self.model,8,4,"stop")
    def stream(self,*,system,user,on_delta,**kw):
        result=writer(self,system=system,user=user,**kw);on_delta(result.text);return result
    def review(self,*,task,system,user,**kw):
        assert task=="semantic_audit"
        calls.append(("V",system,user))
        if stage=="reviewer":change()
        return LLMResult('{"findings":[]}',self.model,8,2,"stop")
    monkeypatch.setattr(FakeProvider,"generate_text",writer)
    monkeypatch.setattr(FakeProvider,"generate_text_stream",stream)
    monkeypatch.setattr(FakeProvider,"generate_json",review)
    if stage=="manual_recheck":
        original=tree.load_review_state
        def old_then_change(*a,**kw):
            state=original(*a,**kw);change();return state
        monkeypatch.setattr(tree,"load_review_state",old_then_change)
        response=client.post(f"/api/v1/nodes/{target}/content:audit",json={"content":DRAFT})
    elif stage=="sse":
        response=client.post(f"/api/v1/nodes/{target}/content:generate:stream",json={"preview":True,"instruction":DRAFT})
    else:
        response=client.post(f"/api/v1/nodes/{target}/content:generate",json={"preview":stage!="direct","instruction":DRAFT})
    print("S06 actual",kind,stage,response.status_code,[x[0] for x in calls],changed)
    assert changed==[True]
    if stage=="sse":
        assert "CONTEXT_SOURCE_CHANGED" in response.text and "event: final" not in response.text,response.text
    else:
        assert response.status_code==409 and response.json()["error"]["code"]=="CONTEXT_SOURCE_CHANGED",response.text
    assert [x[0] for x in calls]==([] if stage=="manual_recheck" else ["W","V"] if stage=="reviewer" else ["W"])
    assert NEW_SECRET not in response.text and OLD_SECRET not in response.text
    with session_factory() as db:
        assert not db.get(Node,target).content
        if kind=="invalidated":
            assert any(c.invalidated for c in db.scalars(select(LedgerStateChange).where(
                                        LedgerStateChange.project_id==p,LedgerStateChange.entry_id==item)))
        if kind=="aba":
            relevant=db.scalars(select(LedgerStateChange).where(LedgerStateChange.entry_id==item)
                                .order_by(LedgerStateChange.seq)).all()
            assert len(relevant)==3 and json.loads(relevant[-1].snapshot_json)["value"]=="正常活动"


def test_agent_generation_does_not_store_draft_after_real_concurrent_change(client,db_session,session_factory,monkeypatch):
    from app.agent.tools import GenerateArgs,generate_content_draft
    set_on(monkeypatch)
    p,ids,rid,_=make_agent(client,session_factory,db_session)
    row=ledger.write_fact(db_session,db_session.get(Project,p),db_session.get(Node,ids[0]),
            {"subject_type":"character","subject_name":"温岚","predicate":"状态","value":"正常活动"},source="author")[0]
    item=row.id;db_session.commit()
    calls=[]
    def writer(self,*,system,user,**kw):
        calls.append((system,user));actual_change(session_factory,p,ids,item,"fact")
        return LLMResult(DRAFT,self.model,8,4,"stop")
    monkeypatch.setattr(FakeProvider,"generate_text",writer)
    with session_factory() as db:
        ctx=toolctx(db,p,ids,rid)
        with pytest.raises(AppError) as ex:generate_content_draft(GenerateArgs(instruction=DRAFT),ctx)
        assert ex.value.status_code==409 and ex.value.code=="CONTEXT_SOURCE_CHANGED"
        assert len(calls)==1
    with session_factory() as db:
        assert not db.scalars(select(AgentDraft).where(AgentDraft.run_id==rid)).all()

def test_agent_authority_changed_during_writer_cannot_create_draft(client,db_session,session_factory,monkeypatch):
    from app.models import AgentRun
    from app.agent.tools import GenerateArgs,generate_content_draft
    set_on(monkeypatch)
    p,ids,rid,_=make_agent(client,session_factory,db_session)
    calls=[]
    def writer(self,*,system,user,**kw):
        calls.append((system,user))
        with session_factory() as other:
            row=other.get(AgentRun,rid)
            scope=json.loads(row.write_scope_json)
            scope["context_policy"]["included_sources"]=[]
            row.write_scope_json=json.dumps(scope,ensure_ascii=False)
            other.commit()
        return LLMResult(DRAFT,self.model,8,4,"stop")
    monkeypatch.setattr(FakeProvider,"generate_text",writer)
    with session_factory() as db:
        context=toolctx(db,p,ids,rid)
        with pytest.raises(AppError) as ex:generate_content_draft(GenerateArgs(instruction=DRAFT),context)
        assert ex.value.status_code==409 and ex.value.code=="AGENT_CONTEXT_SCOPE_INVALID"
        assert len(calls)==1
    with session_factory() as db:
        assert not db.scalars(select(AgentDraft).where(AgentDraft.run_id==rid)).all()
