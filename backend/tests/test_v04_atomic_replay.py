"""V04: real HTTP confirm-save, synthetic DB, failure points and row-level reconciliation."""
import pytest
from sqlalchemy import select, event
from sqlalchemy.orm import Session
from app.errors import AppError
from app.llm.ledger_extraction import ExtractionOutcome
from app.models import (Project, Node, NodeRevision, RevisionPin, NodeSummary, LedgerStateChange,
    LedgerSyncJob, NarrativeFact, NarrativeEvent, CharacterRelation, AppConfig)
from app.services import content_save, ledger, ledger_sync, summaries
from app.services.ledger_patch import LedgerPatch, save_committed_patch, patch_hash, load_committed_patch

OLD="林默拿着旧钥匙。"
NEW="林默把断剑收进抽屉。"
KEY="v04-confirm-once"
PATCH={"operations":[{"type":"add_event","kind":"foreshadow",
       "description":"断剑来历的伏笔","keywords":["断剑","来历"],
       "related":["林默"],"state":"planned",
       "evidence":{"direction_quote":"写一个断剑伏笔","ledger_entry":"暂无台账"}}],
       "summary":"把断剑收进抽屉写成伏笔"}
PREVIOUS_PATCH={"operations":[{"type":"add_event","kind":"foreshadow",
       "description":"钥匙去向的伏笔","keywords":["钥匙"],"related":["林默"],
       "state":"planned","evidence":{"direction_quote":"钥匙","ledger_entry":"暂无台账"}}],
       "summary":"登记旧钥匙"}
MODELS=(Project,Node,NodeRevision,RevisionPin,NodeSummary,LedgerStateChange,LedgerSyncJob,
        NarrativeFact,NarrativeEvent,CharacterRelation,AppConfig)

def snapshot(factory):
    """Independent session full row values, not just counts; LLM audit logs deliberately separate."""
    with factory() as s:
        result={}
        for model in MODELS:
            rows=s.scalars(select(model)).all()
            result[model.__tablename__]=sorted(
                [tuple(getattr(r,c.key) for c in model.__table__.columns) for r in rows],key=repr)
        return result

def success(**kwargs):
    assert kwargs["text"]==NEW  # test trigger independent of expected source facts
    return ExtractionOutcome({"facts":[{"subject_type":"character","subject_name":"林默",
        "predicate":"owns","value":"断剑","confidence":"fact","evidence":NEW}],
        "relations":[],"events":[]},attempts=1)

def failure():
    return AppError(502,"V04_INJECTED","Synthetic transaction failure",True)

@pytest.mark.parametrize("point",["extraction","patch_after_flush","commit_after_flush"])
def test_v04_atomic_confirmation_replay_rows(point,client,session_factory,monkeypatch):
    project=client.post("/api/v1/projects",json={"title":"Synthetic V04"}).json()["id"]
    response=client.post(f"/api/v1/projects/{project}/nodes",json={
        "title":"第一章","summary":"保管兵器","content":OLD})
    assert response.status_code==201,response.text
    node_id=response.json()["id"]

    with session_factory() as s:
        p=s.get(Project,project);n=s.get(Node,node_id)
        ledger.write_fact(s,p,n,{"subject_type":"character","subject_name":"林默",
            "predicate":"owns","value":"旧钥匙","confidence":"fact","evidence":OLD},source="confirmed_text")
        summaries.store(s,p,n,summary="旧钥匙的摘要",revision_id=None)
        previous=LedgerPatch.model_validate(PREVIOUS_PATCH)
        save_committed_patch(s,node_id,previous,patch_hash(previous))
        # Seed a genuinely pending prior business task; failed gate must not cancel it.
        pending=ledger_sync.create_job(s,project_id=project,node_id=node_id,
            content_hash_value=ledger_sync.content_hash(OLD),mode="background",
            idempotency_key="prior-save",patch_hash_value=patch_hash(previous))
        pending_id=pending.id;s.commit()

    before=snapshot(session_factory)
    payload={"content":NEW,"ledger_sync":"gate","ledger_patch":PATCH,"idempotency_key":KEY}
    url=f"/api/v1/nodes/{node_id}"
    called=[]
    with monkeypatch.context() as m:
        m.setattr(content_save,"run_ledger_extraction",success)
        listener=None
        if point=="extraction":
            def reject(**kwargs):
                called.append("extraction")
                raise failure()
            m.setattr(content_save,"run_ledger_extraction",reject)
        elif point=="patch_after_flush":
            original=content_save.commit_overlay
            def reject(s,*args,**kwargs):
                result=original(s,*args,**kwargs)
                s.flush()
                assert s.scalar(select(NarrativeEvent.id).where(NarrativeEvent.description=="断剑来历的伏笔"))
                called.append("patch_after_flush")
                raise failure()
            m.setattr(content_save,"commit_overlay",reject)
        else:
            original=ledger_sync.create_job
            def mark(s,*args,**kwargs):
                result=original(s,*args,**kwargs)
                if kwargs.get("idempotency_key")==KEY:
                    s.info["v04_commit_failure"]=True
                return result
            m.setattr(ledger_sync,"create_job",mark)
            def listener(s):
                if s.info.get("v04_commit_failure"):
                    s.flush()
                    assert s.scalar(select(LedgerSyncJob.id).where(LedgerSyncJob.idempotency_key==KEY))
                    assert s.get(Node,node_id).content==NEW
                    called.append("commit_after_flush")
                    raise failure()
            event.listen(Session,"before_commit",listener)
        try:
            response=client.patch(url,json=payload)
        finally:
            if listener is not None:
                event.remove(Session,"before_commit",listener)
        assert response.status_code>=400,response.text
        assert called==[point]
    assert snapshot(session_factory)==before

    # Run the same intended save normally then replay exact key: one receipt / job,
    # one new history row, one patch effect; no duplicate data or timestamp mutation.
    monkeypatch.setattr(content_save,"run_ledger_extraction",success)
    saved=client.patch(url,json=payload)
    assert saved.status_code==200,saved.text
    assert saved.json()["ledger_sync"]["status"]=="succeeded"
    assert saved.json()["content"]==NEW
    after=snapshot(session_factory)
    assert len(after["node_revisions"])==len(before["node_revisions"])+1
    assert len(after["ledger_sync_jobs"])==len(before["ledger_sync_jobs"])+1
    assert len(after["narrative_events"])==len(before["narrative_events"])+1
    with session_factory() as s:
        assert s.get(LedgerSyncJob,pending_id).status=="cancelled"
        assert len(s.scalars(select(LedgerSyncJob).where(LedgerSyncJob.idempotency_key==KEY)).all())==1
        assert s.scalar(select(NodeSummary).where(NodeSummary.node_id==node_id)).status=="stale"
        assert load_committed_patch(s,node_id) is None
        assert any(r.invalidated for r in s.scalars(select(LedgerStateChange).where(LedgerStateChange.scope_node==node_id)))
    replay=client.patch(url,json=payload)
    assert replay.status_code==200,replay.text
    assert replay.json()["ledger_sync"]["id"]==saved.json()["ledger_sync"]["id"]
    assert snapshot(session_factory)==after
