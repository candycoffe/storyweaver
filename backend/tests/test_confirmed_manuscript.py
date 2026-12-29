from __future__ import annotations

import threading
import pytest
from sqlalchemy import select
from app.errors import AppError
from app.llm.base import LLMResult
from app.llm.ledger_extraction import ExtractionOutcome, validate_confirmed_evidence
from app.models import Node, Project, LedgerSyncJob, NodeSummary
from app.path_service import compute_path_to_node
from app.services import ledger, ledger_sync, summaries, content_save


def make(client, body, parent=None, project=None):
    project = project or client.post("/api/v1/projects", json={"title":"Synthetic"}).json()["id"]
    response = client.post(f"/api/v1/projects/{project}/nodes", json={
        "title":"Chapter","summary":"Synthetic","content":body,"parent_id":parent})
    assert response.status_code == 201, response.text
    return project, response.json()["id"]


def test_explicit_extraction_rejects_unsaved_body(client):
    project, node = make(client, "Confirmed rain.")
    response = client.post(f"/api/v1/projects/{project}/ledger:extract",
        json={"node_id":node,"text":"Unconfirmed manuscript."})
    assert response.status_code in (409,422), response.text


@pytest.mark.parametrize("body,quote,start,end", [
    ("雨停了","钥匙交给姐姐",None,None),
    ("钥匙交给姐姐","钥匙",1,3),
    ("他未死","死",None,None),
    ("我听说他死了","他死了",None,None),
    ("如果他死了","他死了",None,None),
    ("说明天会死","会死",None,None),
    ("他说我是个天才","天才",None,None),
])
def test_untrusted_evidence_rejected(body, quote, start, end):
    entry = {"evidence":quote}
    if start is not None:
        entry.update(evidence_start=start,evidence_end=end)
    with pytest.raises(AppError):
        validate_confirmed_evidence(entry,body)


def test_valid_evidence_original_offset():
    assert validate_confirmed_evidence({"evidence":"钥匙交给姐姐"},"  钥匙交给姐姐。")["evidence_start"] == 2


def outcome(body, name="钥匙"):
    return ExtractionOutcome({"facts":[{"subject_type":"prop","subject_name":name,
        "predicate":"owner","value":"姐姐","confidence":"fact","evidence":body}],
        "relations":[],"events":[]}, attempts=1)


def test_replace_unique_evidence_even_no_changes(client, session_factory, monkeypatch):
    project, node = make(client, "旧稿")
    monkeypatch.setattr(content_save,"run_ledger_extraction",lambda **_: outcome("钥匙交给姐姐"))
    saved = client.patch(f"/api/v1/nodes/{node}",json={"content":"钥匙交给姐姐","ledger_sync":"gate"})
    assert saved.status_code == 200, saved.text
    before = client.get(f"/api/v1/projects/{project}/ledger").json()["facts"]
    assert any(f["subject_name"]=="钥匙" for f in before)
    monkeypatch.setattr(content_save,"run_ledger_extraction",lambda **_:ExtractionOutcome(
        {"facts":[],"relations":[],"events":[],"no_changes":True},attempts=1,no_changes=True))
    saved = client.patch(f"/api/v1/nodes/{node}",json={"content":"雨停了","ledger_sync":"gate"})
    assert saved.status_code == 200, saved.text
    with session_factory() as s:
        p=s.get(Project,project); n=s.get(Node,node)
        facts,_,_=ledger.collect_valid(s,project,compute_path_to_node(s,p,n),node)
        assert not any(f.subject_name=="钥匙" for f in facts)
        assert n.content_generation >= 2


def test_background_aba_old_job_cannot_write(client, session_factory, monkeypatch):
    project,node=make(client,"初稿")
    submitted=[]
    monkeypatch.setattr(ledger_sync,"submit_job",lambda job_id,factory:submitted.append(job_id))
    client.patch(f"/api/v1/nodes/{node}",json={"content":"稿件甲"})
    started=threading.Event(); release=threading.Event()
    def blocked(**kwargs):
        started.set()
        assert release.wait(5)
        return outcome("稿件甲","陈旧标记")
    monkeypatch.setattr(ledger_sync,"run_ledger_extraction",blocked)
    worker=threading.Thread(target=ledger_sync.run_job,args=(submitted[0],session_factory))
    worker.start()
    try:
        assert started.wait(5)
        assert client.patch(f"/api/v1/nodes/{node}",json={"content":"稿件乙"}).status_code==200
        assert client.patch(f"/api/v1/nodes/{node}",json={"content":"稿件甲"}).status_code==200
    finally:
        release.set()
        worker.join(5)
    assert not worker.is_alive()
    monkeypatch.setattr(ledger_sync,"run_ledger_extraction",lambda **_:outcome("稿件甲","最新标记"))
    ledger_sync.run_job(submitted[-1],session_factory)
    with session_factory() as s:
        p=s.get(Project,project); n=s.get(Node,node)
        facts,_,_=ledger.collect_valid(s,project,compute_path_to_node(s,p,n),node)
        assert not any(f.subject_name=="陈旧标记" for f in facts)
        assert any(f.subject_name=="最新标记" for f in facts)
        assert s.get(LedgerSyncJob,submitted[0]).status=="cancelled"
        assert s.get(LedgerSyncJob,submitted[-1]).status=="succeeded"


def test_summary_aba_late_result_rejected(client, session_factory, monkeypatch):
    body="甲稿雨停。" * 80
    project,node=make(client,body)
    monkeypatch.setattr(ledger_sync,"submit_job",lambda *a:None)
    class Provider:
        model="fake";name="fake"
        def generate_json(self,**kwargs):
            assert client.patch(f"/api/v1/nodes/{node}",json={"content":"乙稿。" * 80}).status_code==200
            assert client.patch(f"/api/v1/nodes/{node}",json={"content":body}).status_code==200
            return LLMResult(text='{"summary":"过期甲稿摘要"}',model="fake")
    with session_factory() as s:
        with pytest.raises(AppError,match="正文已变化"):
            summaries.generate_for_node(s,s.get(Project,project),s.get(Node,node),
                                        provider_factory=lambda _:Provider())
        s.rollback()
    with session_factory() as s:
        assert s.scalars(select(NodeSummary)).all()==[]

def test_ancestor_dependency_change_rebuilds_current_job(client, session_factory, monkeypatch):
    project,root=make(client,"根稿甲")
    _,node=make(client,"旧稿",parent=root,project=project)
    submitted=[]
    monkeypatch.setattr(ledger_sync,"submit_job",lambda job_id,factory:submitted.append(job_id))
    assert client.patch(f"/api/v1/nodes/{node}",json={"content":"子稿"}).status_code==200
    child_job=submitted[0]
    calls=[]
    def run(**kwargs):
        calls.append(kwargs["text"])
        if len(calls)==1:
            assert client.patch(f"/api/v1/nodes/{root}",json={"content":"根稿乙"}).status_code==200
            return outcome("子稿","旧依赖")
        return outcome("子稿","新依赖")
    monkeypatch.setattr(ledger_sync,"run_ledger_extraction",run)
    ledger_sync.run_job(child_job,session_factory)
    assert len(calls)==2
    with session_factory() as s:
        p=s.get(Project,project); n=s.get(Node,node)
        facts,_,_=ledger.collect_valid(s,project,compute_path_to_node(s,p,n),node)
        assert not any(f.subject_name=="旧依赖" for f in facts)
        assert any(f.subject_name=="新依赖" for f in facts)
        assert s.get(LedgerSyncJob,child_job).status=="succeeded"


def test_gate_late_failure_rolls_back_every_business_write(client, session_factory, monkeypatch):
    from app.models import NodeRevision
    project,node=make(client,"原稿")
    original=ledger_sync.create_job
    def fail_after_write(*args,**kwargs):
        original(*args,**kwargs)
        raise RuntimeError("synthetic final write failure")
    monkeypatch.setattr(ledger_sync,"create_job",fail_after_write)
    monkeypatch.setattr(content_save,"run_ledger_extraction",lambda **_:outcome("稿件甲"))
    with session_factory() as s:
        with pytest.raises(RuntimeError,match="synthetic final write failure"):
            content_save.save_content(s,content_save.ContentSaveCommand(
                node_id=node,data={"content":"稿件甲"},ledger_sync_mode="gate",
                idempotency_key="atomic"),)
    with session_factory() as s:
        p=s.get(Project,project); n=s.get(Node,node)
        facts,_,_=ledger.collect_valid(s,project,compute_path_to_node(s,p,n),node)
        assert n.content=="原稿"
        assert not facts
        assert s.scalars(select(NodeRevision)).all()==[]
        assert s.scalars(select(LedgerSyncJob)).all()==[]

def test_batch_undo_restore_and_independent_evidence(client,session_factory,monkeypatch):
    from app.models import LedgerStateChange, BatchReplaceItem
    project,root=make(client,"旧稿")
    _,child=make(client,"后章旧稿",parent=root,project=project)
    monkeypatch.setattr(content_save,"run_ledger_extraction",lambda **kwargs:outcome(kwargs["text"]))
    for node,text in ((root,"钥匙交给姐姐"),(child,"姐姐拿着钥匙")):
        r=client.patch(f"/api/v1/nodes/{node}",json={"content":text,"ledger_sync":"gate"})
        assert r.status_code==200,r.text
    # 后续后台只回 no_changes，必须使移除的来源失效，不能让撤销/恢复复用旧代次。
    monkeypatch.setattr(ledger_sync,"run_ledger_extraction",lambda **_:ExtractionOutcome(
        {"facts":[],"relations":[],"events":[]},attempts=1,no_changes=True))
    def snapshot(node):
        with session_factory() as s:
            p=s.get(Project,project);n=s.get(Node,node)
            rows,_,_=ledger.collect_valid(s,project,compute_path_to_node(s,p,n),node)
            return n.content_generation,n.content,[(r.subject_name,r.valid_from_node) for r in rows]
    before=snapshot(root)
    url=f"/api/v1/projects/{project}/search"
    preview=client.post(url+"/preview",json={"find":"钥匙交给姐姐","replace":"雨停了","node_ids":[root]})
    assert preview.status_code==200,preview.text
    hit=preview.json()["items"][0]
    replaced=client.post(url+"/replace",json={"find":"钥匙交给姐姐","replace":"雨停了","items":[
        {"node_id":root,"before_hash":hit["before_hash"],"expected_hits":hit["hits"]}]})
    assert replaced.status_code==200,replaced.text
    assert replaced.json()["items"][0]["status"]=="succeeded"
    after=snapshot(root)
    assert after[:2]==(before[0]+1,"雨停了") and not after[2]
    # 子章独立证据保留；根章改稿不应将其删掉。
    assert ("钥匙",child) in snapshot(child)[2]
    undone=client.post(url+"/batches/"+replaced.json()["batch_id"]+":revert")
    assert undone.status_code==200,undone.text
    assert snapshot(root)==(before[0]+2,"钥匙交给姐姐",[])
    assert ("钥匙",child) in snapshot(child)[2]
    assert client.patch(f"/api/v1/nodes/{root}",json={"content":""}).status_code==200
    assert snapshot(root)==(before[0]+3,"",[])
    revisions=client.get(f"/api/v1/nodes/{root}/revisions").json()["revisions"]
    old=next(row for row in revisions if row["content"]=="钥匙交给姐姐")
    restored=client.post(f"/api/v1/nodes/{root}/revisions/{old['id']}:restore",json={"idempotency_key":"new-confirmed"})
    assert restored.status_code==200,restored.text
    assert snapshot(root)==(before[0]+4,"钥匙交给姐姐",[])
    again=client.post(f"/api/v1/nodes/{root}/revisions/{old['id']}:restore",json={"idempotency_key":"new-confirmed"})
    assert again.status_code==200,again.text
    assert snapshot(root)==(before[0]+4,"钥匙交给姐姐",[])
    with session_factory() as s:
        records=s.scalars(select(LedgerStateChange).where(LedgerStateChange.scope_node==root)).all()
        assert records and all(r.invalidated for r in records)
        assert s.scalars(select(BatchReplaceItem)).one().reverted_at is not None


def test_old_book_open_and_continuation_does_not_first_create_summary(client,db_session,monkeypatch):
    from app.config import get_settings
    from app.llm.providers import FakeProvider
    from tests.test_continuation_scope_http import seed, capture, run
    p,a,b,n=seed(db_session)
    a.content="早先的故事。" * 100
    db_session.commit()
    monkeypatch.setattr(get_settings(),"summary_refresh_enabled",True)
    tasks=[]
    original=FakeProvider.generate_json
    def json_call(self,*,task,**kwargs):
        tasks.append(task)
        return original(self,task=task,**kwargs)
    monkeypatch.setattr(FakeProvider,"generate_json",json_call)
    calls=capture(monkeypatch)
    assert client.get(f"/api/v1/projects/{p.id}/tree").status_code==200
    assert not calls and not tasks
    assert client.get(f"/api/v1/nodes/{a.id}/summary").json() is None
    result=run(client,n,instruction="继续市场一段")
    assert calls and "node_summary" not in tasks
    saved=client.patch(f"/api/v1/nodes/{n.id}",json={"content":result["content"]})
    assert saved.status_code==200,saved.text
    assert "node_summary" not in tasks
    db_session.expire_all()
    assert db_session.scalars(select(NodeSummary)).all()==[]


@pytest.mark.parametrize("mode",["legacy","shadow","candidate"])
def test_v06_rewrite_target_is_not_earlier_canon(client,db_session,monkeypatch,mode):
    from app.config import get_settings
    from app.llm.providers import FakeProvider
    from tests.test_continuation_scope_http import seed, run
    p,a,b,n=seed(db_session)
    monkeypatch.setattr(get_settings(),"continuation_strategy",mode)
    old="陈乔到了紫藤墓园。"
    new="陈乔回到雪松码头。"
    def extract(body):
        place="紫藤墓园" if body==old else "雪松码头"
        return ExtractionOutcome({"facts":[{"subject_type":"character","subject_name":"陈乔",
              "predicate":"location","value":place,"evidence":body,"confidence":"fact"}],
              "relations":[],"events":[]},attempts=1)
    monkeypatch.setattr(content_save,"run_ledger_extraction",lambda **kwargs:extract(kwargs["text"]))
    result=client.patch(f"/api/v1/nodes/{n.id}",json={"content":old,"ledger_sync":"gate"})
    assert result.status_code==200,result.text
    db_session.expire_all()
    # 本章作者预设不属于旧正文生成结果。
    ledger.write_fact(db_session,p,n,{"subject_type":"character","subject_name":"陈乔","predicate":"目标","value":"保管琥珀纸船"},source="author")
    db_session.commit()
    calls=[]
    def fake(self,*,system,user,max_tokens,**kwargs):
        calls.append(system+"\n"+user)
        return LLMResult(text=new,model=self.model)
    monkeypatch.setattr(FakeProvider,"generate_text",fake)
    run(client,n,instruction="继续写陈乔与纸船。")
    assert "紫藤墓园" not in calls[0] and "琥珀纸船" in calls[0]
    calls.clear()
    polished=client.post(f"/api/v1/nodes/{n.id}/content:polish",json={"preview":True,"instruction":"调整语句"})
    assert polished.status_code==200,polished.text
    assert calls[0].count(old)==1
    adopted=client.patch(f"/api/v1/nodes/{n.id}",json={"content":polished.json()["content"],"ledger_sync":"gate"})
    assert adopted.status_code==200,adopted.text
    db_session.expire_all()
    target=Node(project_id=p.id,parent_id=n.id,title="再遇",summary="陈乔继续在码头",content="",status="selected")
    db_session.add(target);db_session.flush();n.selected_child_id=target.id;db_session.commit()
    calls.clear();run(client,target,instruction="接着写陈乔在码头的行动")
    assert "雪松码头" in calls[0] and "紫藤墓园" not in calls[0]

def test_unverified_downstream_inference_quarantined_after_ancestor_change(client,session_factory,monkeypatch):
    from app.models import LedgerStateChange
    project,root=make(client,"钥匙交给姐姐")
    _,child=make(client,"夜深了",parent=root,project=project)
    # 合成历史数据：旧抽取曾没有独立证据坐标，不能猜测这条记录仍成立。
    with session_factory() as s:
        p=s.get(Project,project);n=s.get(Node,child)
        ledger.write_fact(s,p,n,{"subject_type":"character","subject_name":"姐姐","predicate":"goal","value":"保管钥匙","confidence":"inferred"},source="confirmed_text")
        ledger.write_fact(s,p,n,{"subject_type":"world","subject_name":"天气","predicate":"status","value":"夜深","confidence":"fact","evidence":"夜深了"},source="confirmed_text")
        s.commit()
        facts,_,_=ledger.collect_valid(s,project,compute_path_to_node(s,p,n),child)
        assert {f.subject_name for f in facts}=={"姐姐","天气"}
    monkeypatch.setattr(ledger_sync,"run_ledger_extraction",lambda **_:ExtractionOutcome(
        {"facts":[],"relations":[],"events":[]},attempts=1,no_changes=True))
    assert client.patch(f"/api/v1/nodes/{root}",json={"content":"雨停了"}).status_code==200
    with session_factory() as s:
        p=s.get(Project,project);n=s.get(Node,child)
        facts,_,_=ledger.collect_valid(s,project,compute_path_to_node(s,p,n),child)
        assert {f.subject_name for f in facts}=={"天气"}
        changes=s.scalars(select(LedgerStateChange).where(LedgerStateChange.scope_node==child)).all()
        pending=[c for c in changes if c.quarantine_reason=="ancestor_changed_unverified_inference"]
        assert len(pending)==1 and "保管钥匙" in pending[0].snapshot_json
        assert n.content=="夜深了"
