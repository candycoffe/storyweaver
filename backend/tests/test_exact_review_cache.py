"""Exact duplicate reuse through the real HTTP routes with Fake only."""
import json
from sqlalchemy import select,func
from app.models import LLMCall
from app.llm.base import LLMResult
from app.llm.providers import FakeProvider
from app.errors import AppError


def create(client, parent=None, project=None):
    if project is None:
        project=client.post("/api/v1/projects",json={"title":"anonymous"}).json()["id"]
    response=client.post(f"/api/v1/projects/{project}/nodes",json={
        "title":"Synthetic chapter","summary":"Fixed summary","content":"Synthetic text.", "parent_id":parent})
    assert response.status_code==201,response.text
    return project,response.json()["id"]


def count(db,project,endpoint):
    return db.scalar(select(func.count()).select_from(LLMCall).where(LLMCall.project_id==project,LLMCall.endpoint==endpoint))


def provider(monkeypatch):
    original=FakeProvider.generate_json
    state={"ledger":0,"semantic":0,"fail":False}
    def run(self, *, task, **kwargs):
        if task=="ledger_extraction":
            state["ledger"]+=1
            if state["fail"]:
                raise AppError(502,"LLM_INVALID_JSON","synthetic error",False)
            value={"facts":[],"relations":[],"events":[],"no_changes":True,"reason":"No new facts."}
        elif task=="semantic_audit":
            state["semantic"]+=1
            if state["fail"]:
                raise AppError(502,"LLM_INVALID_JSON","synthetic error",False)
            value={"findings":[]}
        else:
            return original(self,task=task,**kwargs)
        return LLMResult(json.dumps(value),self.model,prompt_tokens=20,completion_tokens=10)
    monkeypatch.setattr(FakeProvider,"generate_json",run)
    return state


def test_exact_semantic_duplicate_changed_text_and_context(client,db_session,monkeypatch):
    state=provider(monkeypatch)
    p,n=create(client)
    url=f"/api/v1/nodes/{n}/content:audit"
    body={"content":"Draft A."}
    first=client.post(url,json=body)
    second=client.post(url,json=body)
    assert first.status_code==second.status_code==200
    assert first.json()==second.json()
    assert state["semantic"]==1 and count(db_session,p,"content:semantic")==1
    assert client.post(url,json={"content":"Draft B."}).status_code==200
    assert state["semantic"]==2
    # Change chapter summary without touching the draft.
    assert client.patch(f"/api/v1/nodes/{n}",json={"summary":"Changed context"}).status_code==200
    assert client.post(url,json=body).status_code==200
    assert state["semantic"]==3
    p2,n2=create(client)
    assert client.post(f"/api/v1/nodes/{n2}/content:audit",json=body).status_code==200
    assert state["semantic"]==4
    state["fail"]=True
    for _ in range(2):
        assert client.post(url,json={"content":"Uncached error"}).status_code==200
    assert state["semantic"]==6


def test_exact_explicit_ledger_no_change_reuse_and_branch_isolation(client,db_session,monkeypatch):
    state=provider(monkeypatch)
    p,n=create(client)
    url=f"/api/v1/projects/{p}/ledger:extract"
    # 正式提取只允许当前确认稿；禁用后台调度，仅测显式入口调用数。
    monkeypatch.setattr("app.services.ledger_sync.submit_job", lambda *args: None)
    payload={"node_id":n,"text":"Synthetic text."}
    a=client.post(url,json=payload)
    b=client.post(url,json=payload)
    assert a.status_code==b.status_code==200,(a.text,b.text)
    assert a.json()==b.json()
    assert state["ledger"]==1 and count(db_session,p,"ledger:extract")==1
    assert client.patch(f"/api/v1/nodes/{n}",json={"content":"Changed extraction."}).status_code==200
    assert client.post(url,json={**payload,"text":"Changed extraction."}).status_code==200
    assert state["ledger"]==2
    _,child=create(client,n,p)
    _,branch=create(client,n,p)
    assert client.post(url,json={**payload,"node_id":child}).status_code==200
    assert client.post(url,json={**payload,"node_id":branch}).status_code==200
    assert state["ledger"]==4
    p2,n2=create(client)
    assert client.post(f"/api/v1/projects/{p2}/ledger:extract",json={**payload,"node_id":n2}).status_code==200
    assert state["ledger"]==5
    assert client.patch(f"/api/v1/nodes/{n}",json={"content":"After path change."}).status_code==200
    assert client.post(url,json={**payload,"text":"After path change."}).status_code==200
    baseline=state["ledger"]
    assert client.patch(f"/api/v1/nodes/{n}",json={"content":"Never store failure."}).status_code==200
    state["fail"]=True
    for _ in range(2):
        assert client.post(url,json={**payload,"text":"Never store failure."}).status_code>=400
    assert state["ledger"]>=baseline+2