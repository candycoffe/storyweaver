"""Actual-boundary regressions for the enhanced contract; old scripts remain unchanged."""
from __future__ import annotations

import json
import pytest
from sqlalchemy import select

from app.agent.runtime import run_agent
from app.agent.tools import GenerateArgs, build_registry, generate_content_draft
from app.errors import AppError
from app.llm.base import LLMResult
from app.llm.providers import FakeProvider
from app.models import AgentRun, LLMCall, NarrativeEvent, Node, Project
from app.services import ledger
from app.services.ledger_patch import load_committed_patch
from test_completeness_pipeline import capture, make_agent, set_on, toolctx
from test_continuation_matrix_entry import ordinary, sse


def test_i03_real_provider_calls_in_token_budget_not_service_stub(client,session_factory,monkeypatch):
    from test_agent_runtime import _create_project, _create_node, _make_run, _scripted
    set_on(monkeypatch)
    pid=_create_project(client)
    node=_create_node(client,pid)
    run=_make_run(client,session_factory,pid,node["id"])
    with session_factory() as db:
        db.get(AgentRun,run.id).max_tokens=100
        db.commit()
    writer=[]
    def generate(self,*,system,user,**kw):
        writer.append((system,user))
        return LLMResult(text="雨停了。",model=self.model,prompt_tokens=200,completion_tokens=0)
    monkeypatch.setattr(FakeProvider,"generate_text",generate)
    provider=_scripted([
        {"kind":"tool","tool_name":"get_project_snapshot","arguments":{}},
        {"kind":"tool","tool_name":"generate_content_draft","arguments":{}},
        {"kind":"final","message":"预算必须阻止此次决策"},
    ])
    with session_factory() as db:
        result=run_agent(db,run.id,provider_override=provider,tool_registry=build_registry())
        assert result.run.status=="partial" and result.run.error_code=="AGENT_TOKEN_BUDGET"
        assert len(writer)==1 and result.run.provider_calls==3
        rows=db.scalars(select(LLMCall).where(LLMCall.run_id==run.id)).all()
        assert sum("generate:content" in (row.endpoint or "") for row in rows)==1


def test_i03_required_source_rejection_does_not_count_unstarted_provider(client,db_session,session_factory,monkeypatch):
    set_on(monkeypatch)
    pid,ids,rid,_=make_agent(client,session_factory,db_session)
    calls=capture(monkeypatch)
    with session_factory() as db:
        ctx=toolctx(db,pid,ids,rid)
        with pytest.raises(AppError) as error:
            generate_content_draft(GenerateArgs(instruction="必须逐字引用第99章原话「银针到了。」"),ctx)
        assert error.value.status_code==422
        assert ctx.run.provider_calls==0
    assert calls==[]


@pytest.mark.parametrize("entry",[ordinary,sse])
def test_i01_language_fail_rewrites_with_verified_excerpt_not_free_instruction(client,monkeypatch,entry):
    from test_continuation_matrix_entry import seed, capture as original_capture
    from app.services.continuation_semantic import _SAFE_LANGUAGE
    set_on(monkeypatch)
    _,_,excluded,_,target,_,_=seed(client)
    calls,failures=original_capture(monkeypatch)
    failures["left"]=1
    out=entry(client,target,{"preview":True,"author_excludes":[excluded],
                            "instruction":"核对银鸟徽章，再承接门栓动作。"})
    assert len(calls)==2 and failures["left"]==0 and out["quality"]["lint_rounds"]==1
    assert "女孩站定" in calls[-1][2]
    assert _SAFE_LANGUAGE["semantic.hollow_assertion"][1] in calls[-1][2]
    assert "补一个看向远处的动作" not in calls[-1][2]


def test_s04_partial_secret_neither_clipped_nor_named_in_enhanced_public_manifest(client,db_session,monkeypatch,caplog):
    from test_remediation_visibility import seed,relation
    from app.config import get_settings
    p,a,b,n=seed(db_session)
    n.summary="林默和许东走上船。"
    unique="淡金色禁章标记"
    secret="不能公开的记录"+"甲"*400+unique
    b.content="他停下。"+secret+"。"
    relation(db_session,p,a,truth=secret)
    db_session.commit()
    set_on(monkeypatch)
    monkeypatch.setattr(get_settings(),"context_budget_chars",230)
    calls=capture(monkeypatch,"林默慢慢走上船。")
    out=ordinary(client,n.id,{"preview":True,"instruction":"接着上一章。"})
    assert [c[0] for c in calls]==["W","V"]
    assert all(unique not in c[1]+c[2] and "甲"*20 not in c[1]+c[2] for c in calls)
    assert unique not in json.dumps(out,ensure_ascii=False) and unique not in caplog.text
    manifest=json.dumps(out["context_manifest"],ensure_ascii=False)
    # Old public diagnostics identify which protected source was removed.
    # The new contract does not enumerate protected rows, their titles/counts.
    assert "restricted_visibility" not in manifest


@pytest.mark.parametrize("entry",[ordinary,sse])
@pytest.mark.parametrize("add",[False,True])
def test_s05_enhanced_review_never_overrides_explicit_ledger_exclusion(client,session_factory,monkeypatch,entry,add):
    from test_remediation_review_overlay import seed,patch,capture as original_capture,OLD,NEW,KEPT,SIBLING,DIRECTION
    set_on(monkeypatch)
    pid,_,target,_,fid=seed(client,session_factory)
    calls,state=original_capture(monkeypatch)
    state["fail"]=True
    out=entry(client,target,{"preview":True,"direction":DIRECTION,"ledger_patch":patch(fid,add),
        "author_excludes":["ledger_facts"]})
    assert [kind for kind,_ in calls]==["writer","review","writer","review"]
    # Temporary patch was authored; its descriptive overlay may itself carry
    # new value in W. The excluded fact set cannot be added as semantic evidence.
    reviews=[msg for kind,msg in calls if kind=="review"]
    assert all(OLD not in msg and NEW not in msg and KEPT not in msg and SIBLING not in msg for msg in reviews)
    with session_factory() as db:
        from app.services.review_state import load_review_state
        state_read=load_review_state(db,db.get(Project,pid),db.get(Node,target))
        values={row.value for row in state_read.facts}
        assert OLD in values and NEW not in values and not db.get(Node,target).content
    calls.clear()
    # Manual verification of the same returned draft is bound to same authored scope.
    audited=client.post(f"/api/v1/nodes/{target}/content:audit",
        json={"content":out["content"],"direction":DIRECTION,"ledger_patch":patch(fid,add),
              "author_excludes":["ledger_facts"]})
    assert audited.status_code==200
    assert len(calls)<=1
    assert all(OLD not in msg and NEW not in msg and KEPT not in msg and SIBLING not in msg for _,msg in calls)


def test_s05_allow_one_conflict_keeps_other_blocks_preview_and_confirm(client,session_factory,monkeypatch):
    from test_direction_patch_api import _seed,_patch_payload
    set_on(monkeypatch)
    with session_factory() as db:
        p,root,target,dead,relation=_seed(db)
        ledger.write_fact(db,p,root,{"subject_type":"character","subject_name":"青叔","predicate":"状态",
            "value":"已死亡","confidence":"fact"},source="author")
        db.commit()
        nid,pid=target.id,p.id
        patch=_patch_payload(dead,relation,"让老周推门进来")
    calls=capture(monkeypatch,"老周推门进来。青叔走进房间。")
    blocked=ordinary(client,nid,{"preview":True,"direction":"让老周推门进来","ledger_patch":patch})
    assert blocked["quality"]["blocked"] and len([c for c in calls if c[0]=="W"])==3
    assert all(c.get("entity")!="老周" for c in blocked["conflicts"])
    assert blocked["conflicts"]
    with session_factory() as db:
        assert db.get(Node,nid).content=="旧正文：雨还在下。"
        assert load_committed_patch(db,nid) is None
        assert db.scalar(select(NarrativeEvent).where(NarrativeEvent.description=="老周假死伏笔")) is None
    calls=capture(monkeypatch,"老周推门进来，站在柜台后面。")
    good=ordinary(client,nid,{"preview":True,"direction":"让老周推门进来","ledger_patch":patch})
    assert not good["quality"]["blocked"] and not good["conflicts"]
    assert [c[0] for c in calls]==["W","V"]
    denied=client.post(f"/api/v1/nodes/{nid}/content:audit",json={"content":good["content"]})
    assert denied.status_code==200 and denied.json()["quality"]["blocked"]
    accepted=client.post(f"/api/v1/nodes/{nid}/content:audit",
        json={"content":good["content"],"direction":"让老周推门进来","ledger_patch":patch})
    assert accepted.status_code==200 and not accepted.json()["quality"]["blocked"]
    adoption={"content":good["content"],"ledger_patch":patch,
              "ledger_sync":"background","idempotency_key":"same-enhanced-confirmation"}
    saved=client.patch(f"/api/v1/nodes/{nid}",json=adoption)
    assert saved.status_code==200 and saved.json()["content"]==good["content"]
    # Replaying the same adopted request (the explicit receipt key) is idempotent.
    repeated=client.patch(f"/api/v1/nodes/{nid}",json=adoption)
    assert repeated.status_code==200 and repeated.json()["ledger_sync"]["id"]==saved.json()["ledger_sync"]["id"]
    with session_factory() as db:
        events=db.scalars(select(NarrativeEvent).where(NarrativeEvent.project_id==pid,
                     NarrativeEvent.description=="老周假死伏笔")).all()
        assert len(events)==1
        assert db.get(Node,nid).content==good["content"]

def test_s02_real_ancestor_aba_clear_and_restore_rechecks_source_generation(client,session_factory,monkeypatch):
    from test_completeness_review_public import chapter
    from app.llm.context_manifest import content_hash
    from app.models import NodeSummary
    set_on(monkeypatch)
    first="灯匣的材质是木，边沿刻有花纹。"
    changed="灯匣的材质是铁，边沿密布凹点。"
    obsolete="青鸟旧摘要独有纹样"
    pid=client.post("/api/v1/projects",json={"title":"灯匣追溯"}).json()["id"]
    ancestor=chapter(client,pid,None,0,first)
    target=chapter(client,pid,ancestor,1,"")
    assert client.post(f"/api/v1/nodes/{target}/select").status_code==200
    with session_factory() as db:
        n=db.get(Node,ancestor)
        generation=n.content_generation
        summary=NodeSummary(project_id=pid,node_id=ancestor,summary="关于灯匣："+obsolete,
            source_hash=content_hash(first),content_generation=generation,status="active")
        db.add(summary)
        db.commit()
    audit_body={"content":"店员把灯匣搬到柜台上。"}
    generations=[]
    for index,value in enumerate((first,changed,first,"",first)):
        if index:
            save=client.patch(f"/api/v1/nodes/{ancestor}",
                json={"content":value,"ledger_sync":"background","idempotency_key":f"source-edit-{index}"})
            assert save.status_code==200,save.text
        calls=capture(monkeypatch,"店员重新察看灯匣。")
        generated=ordinary(client,target,{"preview":True,"instruction":"继续写灯匣的材质和边沿。"})
        assert [c[0] for c in calls]==["W","V"]
        both="\n".join(c[1]+c[2] for c in calls)
        if value:
            assert value in calls[0][2] and value in calls[1][2]
        else:
            assert first not in both and changed not in both
        if value!=first:assert first not in both
        if value!=changed:assert changed not in both
        if index:assert obsolete not in both
        with session_factory() as db:
            n=db.get(Node,ancestor)
            generations.append(n.content_generation)
            assert n.content==value and not db.get(Node,target).content
        refs=[r for b in generated["context_manifest"] if b.get("included",not b.get("dropped"))
              for r in b.get("source_refs",[]) if r.get("node_id")==ancestor and r.get("source_kind")=="node"]
        if value:
            assert refs and all(str(ref["revision"])==str(generations[-1]) for ref in refs),refs
        calls.clear()
        audit=client.post(f"/api/v1/nodes/{target}/content:audit",json=audit_body)
        assert audit.status_code==200 and [c[0] for c in calls]==["V"],audit.text
        repeated=client.post(f"/api/v1/nodes/{target}/content:audit",json=audit_body)
        assert repeated.status_code==200 and len(calls)==1
    assert generations==sorted(set(generations)),generations

@pytest.mark.parametrize("fault",["reverse","packet"])
def test_g04_http_audit_keeps_full_local_hard_gate_when_optional_review_fails(client,session_factory,monkeypatch,fault):
    from app.config import get_settings
    from app.llm import continuation_checks
    from app.services import continuation_review
    from test_direction_patch_api import _seed
    set_on(monkeypatch)
    with session_factory() as db:
        _,_,target,_,relation=_seed(db)
        nid=target.id
        secret=relation.true_relation
    monkeypatch.setattr(get_settings(),"content_model_windows",{"fake-test":8000})
    original_select=continuation_checks.HistorySnapshot.select
    draft="老周推门进来，站在柜台旁边。"
    def failing_select(self,text,*a,**kw):
        if text==draft:raise ValueError("模拟稿后反查失败")
        return original_select(self,text,*a,**kw)
    def failing_packet(*a,**kw):
        raise ValueError("模拟审核材料裁剪失败")
    if fault=="reverse":
        monkeypatch.setattr(continuation_checks.HistorySnapshot,"select",failing_select)
    else:
        monkeypatch.setattr(continuation_review,"build_packet",failing_packet)
    calls=capture(monkeypatch)
    result=client.post(f"/api/v1/nodes/{nid}/content:audit",json={"content":draft,
               "instruction":"继续场景，但不得揭露两人关系。"})
    assert result.status_code==200,result.text
    q=result.json()["quality"]
    assert q["blocked"] and not q["passed"] and not q["review_complete"]
    assert len(calls)<=1 and all(c[0]=="V" and secret not in c[1]+c[2] for c in calls)
    assert secret not in result.text and "模拟审核材料裁剪失败" not in result.text
    with session_factory() as db:
        assert db.get(Node,nid).content=="旧正文：雨还在下。"

def test_s04_authored_secret_in_draft_is_not_permission_to_add_hidden_sources(client,db_session,monkeypatch):
    from test_remediation_visibility import seed,relation,event
    p,a,b,n=seed(db_session)
    typed="暗号为针羽"
    untouched="另一段真实记录是白藤印"
    one=relation(db_session,p,a,truth=typed,partner="许东")
    relation(db_session,p,a,truth=untouched,partner="许禾")
    event(db_session,p,a,n,one,bound=True,text="本章核对两人的记录")
    db_session.commit()
    set_on(monkeypatch)
    draft="林默看着纸上写的「"+typed+"」，并没有念出来。"
    result_payload={"findings":[{"rule_id":"semantic.emotion_label","severity":"FAIL",
         "excerpt":draft,"reason":"模拟泄密反馈","suggestion":untouched}]}
    calls=capture(monkeypatch,findings=lambda *_:result_payload)
    # The user has already typed the draft; that is not consent to release the
    # original protected records or the unrelated relation.
    r=client.post(f"/api/v1/nodes/{n.id}/content:audit",json={"content":draft,
        "instruction":"继续这段，但本章不得泄露林默和许东的真实关系。"})
    assert r.status_code==200 and [c[0] for c in calls]==["V"],r.text
    user=calls[0][2]
    assert draft in user and "【待审正文】" in user
    prefix,matched,suffix=user.partition(draft)
    assert matched==draft and "【待审正文】" in prefix
    assert typed not in prefix+suffix and untouched not in user
    assert untouched not in r.text and not r.json()["quality"]["review_complete"]

def test_a04_language_fail_with_nonexistent_draft_excerpt_does_not_rewrite(client,db_session,monkeypatch):
    from test_remediation_selection import chain
    set_on(monkeypatch)
    p,path=chain(db_session,["远处有灯。"],"接着写。")
    draft="雨落在窗檐上。"
    fake_excerpt="她觉得很孤独。"
    finding={"findings":[{"rule_id":"semantic.hollow_assertion","severity":"FAIL",
                         "excerpt":fake_excerpt,"reason":"抽象判断","suggestion":"补一个动作"}]}
    calls=capture(monkeypatch,draft,findings=lambda *_:finding)
    out=ordinary(client,path[-1].id,{"preview":True})
    assert out["content"]==draft and [c[0] for c in calls]==["W","V"]
    q=out["quality"]
    assert not q["blocked"] and not q["passed"] and not q["review_complete"]
    assert not q["rewrite_rounds"]


def test_i04_semantic_error_draft_remains_deliverable_but_not_completely_passed(client,db_session,monkeypatch):
    from test_remediation_selection import chain
    set_on(monkeypatch)
    _,path=chain(db_session,["远处有灯。"],"接着写。")
    calls=capture(monkeypatch,"窗边有雨。")
    def failed(self,*,task,system,user,**kw):
        assert task=="semantic_audit"
        calls.append(("V",system,user,None))
        raise AppError(503,"SEMANTIC_DOWN","模拟语义服务不可用",False)
    monkeypatch.setattr(FakeProvider,"generate_json",failed)
    out=ordinary(client,path[-1].id,{"preview":True})
    q=out["quality"]
    assert out["content"]=="窗边有雨。" and [c[0] for c in calls]==["W","V"]
    assert q["semantic"]=="error" and not q["blocked"] and not q["passed"] and not q["review_complete"]
    assert not q["rewrite_rounds"]

def test_s02_pending_background_rewrite_does_not_reuse_old_source_or_review(client,session_factory,monkeypatch):
    from app.models import LedgerSyncJob
    from app.services import ledger_sync
    from test_completeness_review_public import chapter
    set_on(monkeypatch)
    pid=client.post("/api/v1/projects",json={"title":"合成旧灯匣"}).json()["id"]
    old="灯匣的材质是木，边沿刻有花纹。"
    new="灯匣的材质是铁，边沿密布凹点。"
    root=chapter(client,pid,None,0,old)
    target=chapter(client,pid,root,1,"")
    assert client.post(f"/api/v1/nodes/{target}/select").status_code==200
    audit_body={"content":"工匠把灯匣搬起来。"}
    url=f"/api/v1/nodes/{target}/content:audit"
    calls=capture(monkeypatch,"工匠仔细看着灯匣。")
    assert client.post(url,json=audit_body).status_code==200
    assert [c[0] for c in calls]==["V"] and old in calls[0][2]
    assert client.post(url,json=audit_body).status_code==200 and len(calls)==1
    monkeypatch.setattr(ledger_sync,"submit_job",lambda *a,**kw:None)
    update=client.patch(f"/api/v1/nodes/{root}",json={"content":new,"ledger_sync":"background","idempotency_key":"pending-source"})
    assert update.status_code==200,update.text
    with session_factory() as db:
        job=db.scalar(select(LedgerSyncJob).where(LedgerSyncJob.idempotency_key=="pending-source"))
        assert job is not None and job.status=="pending"
        current=db.get(Node,root);assert current.content==new
    calls.clear()
    report=ordinary(client,target,{"preview":True,"instruction":"继续灯匣的外观。"})
    assert [c[0] for c in calls]==["W","V"]
    assert all(new in c[2] and old not in c[2] for c in calls)
    calls.clear()
    assert client.post(url,json=audit_body).status_code==200
    assert [c[0] for c in calls]==["V"] and new in calls[0][2] and old not in calls[0][2]
    assert client.post(url,json=audit_body).status_code==200 and len(calls)==1
    with session_factory() as db:
        assert not db.get(Node,target).content
        assert db.get(LedgerSyncJob,job.id).status=="pending"


def test_s02_deleted_authorised_summary_not_reused_even_if_node_generation_same(client,db_session,session_factory,monkeypatch):
    from app.services import summaries
    from app.models import NodeSummary
    from test_remediation_selection import chain
    set_on(monkeypatch)
    goal="疏通西船闸的原因是什么？"
    old="因为西船闸积雪，继而船队延迟发航。"
    p,path=chain(db_session,["岸上挂有雨披。"]*8,goal)
    summaries.store(db_session,p,path[1],summary=old,revision_id=None)
    db_session.commit()
    nid=path[-1].id
    body={"content":"守门人回想为何需要疏通西船闸。",
          "author_excludes":["adjacent_chapters","related_memory"]}
    url=f"/api/v1/nodes/{nid}/content:audit"
    calls=capture(monkeypatch,"守门人看了看西船闸。")
    first=client.post(url,json=body)
    assert first.status_code==200 and [c[0] for c in calls]==["V"],first.text
    assert old in calls[0][2]
    assert client.post(url,json=body).status_code==200 and len(calls)==1
    sid=path[1].id
    with session_factory() as db:
        node=db.get(Node,sid);generation=node.content_generation
        row=db.scalar(select(NodeSummary).where(NodeSummary.node_id==sid,NodeSummary.status=="active"))
        assert row is not None
        db.delete(row);db.commit()
        assert db.get(Node,sid).content_generation==generation
    calls.clear()
    next_result=client.post(url,json=body)
    assert next_result.status_code==200 and [c[0] for c in calls]==["V"]
    assert old not in calls[0][2]
    calls.clear()
    result=ordinary(client,nid,{"preview":True,"instruction":goal,
         "author_excludes":["adjacent_chapters","related_memory"]})
    assert [c[0] for c in calls]==["W","V"]
    assert all(old not in c[2] for c in calls)
