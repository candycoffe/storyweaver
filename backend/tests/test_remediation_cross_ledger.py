"""Cross-review probes: synthetic requests, Fake extraction, isolated DB."""
from sqlalchemy import select
from app.models import Project, Node, LedgerSyncJob, NarrativeFact
from app.services import ledger, content_save, ledger_sync
from app.llm.ledger_extraction import ExtractionOutcome


def make_tree(client):
    project=client.post("/api/v1/projects",json={"title":"原子性探针"}).json()["id"]
    first=client.post(f"/api/v1/projects/{project}/nodes",json={"title":"根","summary":"根章摘要","content":"旧码头。"}).json()["id"]
    second=client.post(f"/api/v1/projects/{project}/nodes",json={"title":"第二章","summary":"续章摘要","content":"旧稿。","parent_id":first}).json()["id"]
    return project,first,second


def test_pending_patch_does_not_get_erased_by_gate_resync(client,session_factory,monkeypatch):
    project,root,node=make_tree(client)
    with session_factory() as db:
        fact=ledger.write_fact(db,db.get(Project,project),db.get(Node,root),{
            "subject_name":"老周","predicate":"location","value":"旧码头"},source="author")[0]
        fid=fact.id;db.commit()
    monkeypatch.setattr(ledger_sync,"submit_job",lambda *a,**kw:None)
    patch={"operations":[{"type":"supersede_fact","target_fact_id":fid,
        "evidence":{"direction_quote":"老周换去别处","ledger_entry":"旧位置"}}],"summary":"撤销旧址"}
    txt="老周在旧码头收拾好行李，随后离去。"
    r=client.patch(f"/api/v1/nodes/{node}",json={"content":txt,"ledger_sync":"background",
                   "ledger_patch":patch,"idempotency_key":"bg-pending"})
    assert r.status_code==200,r.text
    with session_factory() as db:
        job=ledger_sync.latest_job_for_node(db,node)
        assert job.status=="pending"
        assert not ledger.collect_valid(db,project,[],node)[0]
    calls=[]
    def model(**kw):
        calls.append(kw["existing_summary"])
        return ExtractionOutcome({"facts":[{"subject_name":"老周","predicate":"location","value":"旧码头",
            "confidence":"fact","evidence":txt}],"relations":[],"events":[]},attempts=1)
    monkeypatch.setattr(content_save,"run_ledger_extraction",model)
    result=client.patch(f"/api/v1/nodes/{node}",json={"content":txt,"ledger_sync":"gate","idempotency_key":"gate-resync"})
    with session_factory() as db:
        values=[x.value for x in ledger.collect_valid(db,project,[],node)[0]]
        jobs=[(j.mode,j.status,j.patch_hash) for j in db.scalars(select(LedgerSyncJob))]
    print("pending background + gate same body:",result.status_code,"calls:",len(calls),"values:",values,"jobs:",jobs)
    assert "旧码头" not in values


def test_same_key_different_metadata_rejects_not_false_success(client,session_factory):
    _,_,node=make_tree(client)
    r=client.patch(f"/api/v1/nodes/{node}",json={"content":"同一确认稿。","title":"标题甲","ledger_sync":"background","idempotency_key":"metadata-key"})
    assert r.status_code==200,r.text
    response=client.patch(f"/api/v1/nodes/{node}",json={"content":"同一确认稿。","title":"标题乙","ledger_sync":"background","idempotency_key":"metadata-key"})
    with session_factory() as db:
        title=db.get(Node,node).title
    print("metadata replay:",response.status_code,"persisted title:",title)
    assert response.status_code==409 and title=="标题甲"


def test_completed_patch_remains_authoritative_on_same_manuscript_extract(client,session_factory,monkeypatch):
    project,root,node=make_tree(client)
    with session_factory() as db:
        fact=ledger.write_fact(db,db.get(Project,project),db.get(Node,root),{
            "subject_name":"老周","predicate":"location","value":"旧码头"},source="author")[0]
        fid=fact.id;db.commit()
    patch={"operations":[{"type":"supersede_fact","target_fact_id":fid,
        "evidence":{"direction_quote":"老周换去别处","ledger_entry":"旧位置"}}],"summary":"撤销旧址"}
    txt="老周在旧码头收拾好行李，随后离去。"
    def model(**kw):
        return ExtractionOutcome({"facts":[{"subject_name":"老周","predicate":"location","value":"旧码头",
            "confidence":"fact","evidence":txt}],"relations":[],"events":[]},attempts=1)
    monkeypatch.setattr(ledger_sync,"run_ledger_extraction",model)
    r=client.patch(f"/api/v1/nodes/{node}",json={"content":txt,"ledger_sync":"background",
                   "ledger_patch":patch,"idempotency_key":"bg-complete"})
    assert r.status_code==200,r.text
    with session_factory() as db:
        job=ledger_sync.latest_job_for_node(db,node)
        assert job.status=="succeeded"
        assert not ledger.collect_valid(db,project,[],node)[0]
    result=client.post(f"/api/v1/projects/{project}/ledger:extract",json={"node_id":node})
    with session_factory() as db:
        values=[x.value for x in ledger.collect_valid(db,project,[],node)[0]]
    print("same-manuscript explicit extraction after complete patch:",result.status_code,"values:",values)
    assert "旧码头" not in values
