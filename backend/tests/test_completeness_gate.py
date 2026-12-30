"""G01/G02: actual anonymous HTTP/Fake safety and bounded failure recovery."""
import pytest
from sqlalchemy import select
from app.errors import AppError
from app.llm.base import LLMResult
from app.llm.providers import FakeProvider
from app.models import Node, NodeRevision, NarrativeFact, NarrativeEvent, CharacterRelation
from app.routers import tree
from app.config import get_settings
from test_direction_patch_api import _seed

def business(factory,target,project):
    with factory() as db:
        n=db.get(Node,target)
        facts=db.scalars(select(NarrativeFact).where(NarrativeFact.project_id==project)).all()
        events=db.scalars(select(NarrativeEvent).where(NarrativeEvent.project_id==project)).all()
        rel=db.scalars(select(CharacterRelation).where(CharacterRelation.project_id==project)).all()
        rev=db.scalars(select(NodeRevision).where(NodeRevision.node_id==target)).all()
        def snapshot(rows):
            return sorted((r.id,tuple((c.name,str(getattr(r,c.name))) for c in r.__table__.columns)) for r in rows)
        return (n.content,n.content_generation,snapshot(facts),snapshot(events),snapshot(rel),snapshot(rev))

@pytest.mark.parametrize("preview",[True,False])
@pytest.mark.parametrize("failure",["timeout","window"])
def test_g01_hard_conflict_after_rewrite_failure_never_delivered_as_writable(client,session_factory,monkeypatch,preview,failure):
    with session_factory() as db:
        project,_,node,_,_=_seed(db)
        pid,nid=project.id,node.id
    initial=business(session_factory,nid,pid)
    calls=[]
    def writer(self,**kw):
        calls.append((kw["system"],kw["user"]))
        if len(calls)==1:return LLMResult(text="老周推门进来，站在柜台后面。",model=self.model)
        raise AppError(502,"LLM_TIMEOUT","隔离模拟超时",True)
    monkeypatch.setattr(FakeProvider,"generate_text",writer)
    if failure=="window":
        oldfit=tree.fit_context_user
        def fail_window(context,instruction="",**kw):
            if instruction:raise AppError(422,"CONTEXT_HARD_WINDOW","隔离模拟重写必需输入超窗")
            return oldfit(context,instruction,**kw)
        monkeypatch.setattr(tree,"fit_context_user",fail_window)
    response=client.post(f"/api/v1/nodes/{nid}/content:generate",json={"preview":preview})
    print("G01",failure,preview,"HTTP",response.status_code,"calls",len(calls),
          "business_unchanged",business(session_factory,nid,pid)==initial)
    assert len(calls)==(1 if failure=="window" else 3)
    if preview:
        assert response.status_code==200,response.text
        body=response.json()
        assert body["content"]=="老周推门进来，站在柜台后面。"
        assert body["quality"]["degraded"] is True
        assert any(c["severity"]=="error" for c in body["conflicts"])
        assert body["quality"]["blocked"] is True
    else:
        assert response.status_code==409,response.text
        assert response.json()["error"]["code"]=="CONTENT_CONFLICTS_UNRESOLVED"
    assert business(session_factory,nid,pid)==initial


def test_g01_clean_draft_failed_language_rewrite_remains_deliverable(client,session_factory,monkeypatch):
    with session_factory() as db:
        p,_,node,_,_=_seed(db);nid=node.id
    calls=[]
    def writer(self,**kw):
        calls.append(kw)
        if len(calls)==1:return LLMResult(text="雨滴敲在林默伸出的手背。",model=self.model)
        raise AppError(502,"LLM_TIMEOUT","隔离模拟超时",True)
    monkeypatch.setattr(FakeProvider,"generate_text",writer)
    from app.routers import tree
    old=tree.audit_text
    def lint(text,contract,**kw):
        result=old(text,contract,**kw)
        result["issues"]=[{"rule_id":"test","label":"合成语言问题","severity":"error","start":0,"end":2,"excerpt":text[:2],"suggestion":"修改语言"}]
        return result
    monkeypatch.setattr(tree,"audit_text",lint)
    res=client.post(f"/api/v1/nodes/{nid}/content:generate",json={"preview":True})
    assert res.status_code==200,res.text
    assert res.json()["content"]=="雨滴敲在林默伸出的手背。"
    assert res.json()["quality"]["degraded"] and not res.json()["quality"]["blocked"]
