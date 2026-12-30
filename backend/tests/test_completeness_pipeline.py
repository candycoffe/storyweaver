"""Integration regressions for complete-draft checking and scoped author/Agent review."""
import json
import pytest
from sqlalchemy import select
from app.config import get_settings
from app.errors import AppError
from app.llm.base import LLMResult
from app.llm.providers import FakeProvider
from app.llm.context_manifest import ContextPolicy
from app.models import AgentRun,AgentDraft,LLMCall,Node
from app.services import ledger,continuation_review
from app.agent.runtime import ALLOWED_TOOL_NAMES
from app.agent.tools import (ToolContext, GenerateArgs,CheckArgs,ReviewArgs,ReviseArgs,ProposalArgs,
    generate_content_draft,check_content_draft,review_content_draft,revise_content_draft,create_content_proposal)
from app.path_service import compute_path_to_node
from test_direction_patch_api import _seed
from test_remediation_selection import chain

def set_on(monkeypatch):
    s=get_settings()
    monkeypatch.setattr(s,"continuation_strategy","candidate")
    monkeypatch.setattr(s,"continuation_checks",True)
    assert s.llm_provider=="fake"

def capture(monkeypatch,text="她在站台听雨。",findings=None):
    calls=[]
    outputs=iter(text) if isinstance(text,(tuple,list)) else None
    def writer(self,*,system,user,**kw):
        out=next(outputs) if outputs else text
        calls.append(("W",system,user,out))
        return LLMResult(text=out,model=self.model)
    def stream(self,*,system,user,on_delta,**kw):
        r=writer(self,system=system,user=user,**kw);on_delta(r.text);return r
    def reviewer(self,*,system,user,task,**kw):
        if task!="semantic_audit":
            return LLMResult(text="{}",model=self.model)
        result=findings(len([c for c in calls if c[0]=="V"]),user) if callable(findings) else {"findings":[]}
        calls.append(("V",system,user,result))
        return LLMResult(text=json.dumps(result,ensure_ascii=False),model=self.model)
    monkeypatch.setattr(FakeProvider,"generate_text",writer)
    monkeypatch.setattr(FakeProvider,"generate_text_stream",stream)
    monkeypatch.setattr(FakeProvider,"generate_json",reviewer)
    return calls

@pytest.mark.parametrize("stream",[False,True])
def test_d01_history_found_by_draft_not_written_into_original_prompt(client,db_session,monkeypatch,stream):
    set_on(monkeypatch)
    historical="林默把刻着海燕的银怀表交给姐姐保管。"
    fillers=[("纸灯在雨中摇曳。"*50 + f"门廊第{i}盏灯熄了。") for i in range(7)]
    p,path=chain(db_session,["父亲送给林默一只刻着海燕的银怀表。",historical,*fillers],"在旧站台等车。")
    target=path[-1]
    calls=capture(monkeypatch,"林默从衣袋里掏出刻着海燕的银怀表。")
    if stream:
        from test_continuation_matrix_entry import sse
        out=sse(client,target.id,{"preview":True,"instruction":"在旧站台等待。"})
    else:
        r=client.post(f"/api/v1/nodes/{target.id}/content:generate",json={"preview":True,"instruction":"在旧站台等待。"})
        assert r.status_code==200,r.text;out=r.json()
    assert [c[0] for c in calls]==["W","V"]
    assert historical not in calls[0][2]
    assert historical in calls[1][2]
    assert not out["quality"]["blocked"]
    assert not out["quality"]["rewrite_rounds"]
    assert historical not in json.dumps(out["context_manifest"],ensure_ascii=False)
    assert not db_session.get(Node,target.id).content

@pytest.mark.parametrize("stream",[False,True])
def test_d03_three_complete_drafts_each_inspected_and_report_final(client,session_factory,monkeypatch,stream):
    set_on(monkeypatch)
    with session_factory() as db:
        p,_,n,_,_=_seed(db);target=n.id
    a,b,c="林默推门进来。","老周推门进来。","阿松推门进来。"
    assert len(a)==len(b)==len(c)
    observed=[]
    original=continuation_review.inspect_draft
    def spy(ctx,text):
        observed.append(text);return original(ctx,text)
    monkeypatch.setattr(continuation_review,"inspect_draft",spy)
    def findings(i,user):
        return {"findings":[{"rule_id":"semantic.hollow_assertion","severity":"FAIL","excerpt":a,
                   "reason":"需要具体动作","suggestion":"具体描写动作"}]} if i==0 else {"findings":[]}
    calls=capture(monkeypatch,(a,b,c),findings)
    if stream:
        from test_continuation_matrix_entry import sse
        out=sse(client,target,{"preview":True})
    else:
        r=client.post(f"/api/v1/nodes/{target}/content:generate",json={"preview":True})
        assert r.status_code==200,r.text;out=r.json()
    assert out["content"]==c
    assert out["conflicts"]==[] and not out["quality"]["blocked"]
    assert observed==[a,b,c]
    assert [x[0] for x in calls]==["W","V","W","W","V"]
    assert out["quality"]["lint_rounds"]==1 and out["quality"]["conflict_rounds"]==1

def test_i02_manual_review_empty_sources_does_not_expand_and_default_revalidates(client,db_session,monkeypatch):
    set_on(monkeypatch)
    secret="林默把古铜钥匙交给姐姐保管。"
    p,path=chain(db_session,[secret]+["远处有灯。"]*6,"雨夜候车。")
    calls=capture(monkeypatch)
    text="林默从衣袋取出古铜钥匙。"
    for payload,allowed in (({"included_sources":[]},False),({},True),({"author_excludes":[path[0].id]},False)):
        calls.clear()
        r=client.post(f"/api/v1/nodes/{path[-1].id}/content:audit",json={"content":text,**payload})
        assert r.status_code==200,r.text
        assert [c[0] for c in calls]==["V"]
        assert (secret in calls[0][2])==allowed
    calls.clear()
    invalid=client.post(f"/api/v1/nodes/{path[-1].id}/content:audit",json={"content":text,"excluded_sources":["invented-category"]})
    assert invalid.status_code==422 and not calls

def make_agent(client,factory,db,*,empty=False):
    excluded="铜星灯吐出石青光。"
    p,path=chain(db,["木盒里放着长笛。",excluded]+["角楼下灯影晃动。"]*5,"她听着潮声。")
    pid=p.id;ids=[n.id for n in path];target=ids[-1]
    conv=client.post(f"/api/v1/projects/{pid}/agent/conversations",json={"title":"合成范围"}).json()["id"]
    policy=ContextPolicy(project_id=pid,target_node_id=target,path_ids=ids,author_excludes=[ids[1]],
          **({"included_sources":[]} if empty else {}))
    with factory() as session:
        run=AgentRun(conversation_id=conv,project_id=pid,user_goal="继续下一幕。",
            target_node_id=target,status="running",authorized_tools_json=json.dumps(list(ALLOWED_TOOL_NAMES)),
            write_scope_json=json.dumps({"draft":True,"proposal":"node_content","context_policy":policy.as_dict()}),
            prompt_version="v1",prompt_hash="0"*64,model="fake-test")
        session.add(run);session.commit();return pid,ids,run.id,excluded

def toolctx(session,pid,ids,rid):
    from app.models import Project
    p=session.get(Project,pid);n=session.get(Node,ids[-1]);r=session.get(AgentRun,rid)
    return ToolContext(session,p,r,compute_path_to_node(session,p,n))

@pytest.mark.parametrize("empty",[False,True])
def test_i03_agent_runs_explicit_tools_only_and_keeps_scope(client,db_session,session_factory,monkeypatch,empty):
    set_on(monkeypatch)
    pid,ids,rid,excluded=make_agent(client,session_factory,db_session,empty=empty)
    calls=capture(monkeypatch)
    with session_factory() as session:
        ctx=toolctx(session,pid,ids,rid)
        generated=generate_content_draft(GenerateArgs(),ctx)
        assert generated["status"]=="success" and [x[0] for x in calls]==["W"]
        did=generated["data"]["draft_id"]
        assert ctx.run.provider_calls==1
        checked=check_content_draft(CheckArgs(draft_id=did),ctx)
        assert checked["status"]=="success" and [x[0] for x in calls]==["W"]
        reviewed=review_content_draft(ReviewArgs(draft_id=did),ctx)
        assert [x[0] for x in calls]==["W","V"] and ctx.run.provider_calls==2
        revised=revise_content_draft(ReviseArgs(draft_id=did,instruction="保持短句。"),ctx)
        new=revised["data"]["draft_id"]
        assert new!=did and [x[0] for x in calls]==["W","V","W"]
        check_content_draft(CheckArgs(draft_id=new),ctx)
        proposed=create_content_proposal(ProposalArgs(draft_id=new),ctx)
        assert proposed["status"]=="success" and ctx.run.provider_calls==3
        assert not session.get(Node,ids[-1]).content
    assert all(excluded not in x[1]+x[2] for x in calls)
    if empty:assert all("木盒里放着长笛" not in x[1]+x[2] for x in calls)

@pytest.mark.parametrize("damage",["draft","missing_scope","ancestor_aba"])
def test_i03_agent_stale_or_incomplete_snapshot_never_reauthorizes(client,db_session,session_factory,monkeypatch,damage):
    set_on(monkeypatch)
    pid,ids,rid,excluded=make_agent(client,session_factory,db_session)
    calls=capture(monkeypatch)
    with session_factory() as session:
        ctx=toolctx(session,pid,ids,rid)
        generated=generate_content_draft(GenerateArgs(),ctx)
        did=generated["data"]["draft_id"]
        done=session.get(AgentDraft,did)
        if damage=="draft":done.content="另一版新稿。"
        elif damage=="missing_scope":
            manifest=json.loads(done.manifest_json);manifest["policy"].pop("context_policy")
            done.manifest_json=json.dumps(manifest,ensure_ascii=False)
        else:session.get(Node,ids[0]).content_generation+=2
        session.commit()
    with session_factory() as session:
        ctx=toolctx(session,pid,ids,rid)
        if damage=="missing_scope":
            reviewed=review_content_draft(ReviewArgs(draft_id=did),ctx)
            assert reviewed["data"]["review"]["status"]=="error"
            check_content_draft(CheckArgs(draft_id=did),ctx)
            with pytest.raises(AppError) as ex:create_content_proposal(ProposalArgs(draft_id=did),ctx)
            assert ex.value.status_code==409
        else:
            with pytest.raises(AppError) as ex:review_content_draft(ReviewArgs(draft_id=did),ctx)
            assert ex.value.status_code==409
        assert ctx.run.provider_calls==1
    assert [x[0] for x in calls]==["W"]

@pytest.mark.parametrize("preview",[True,False])
@pytest.mark.parametrize("failure",["timeout","window"])
def test_g02_enabled_cannot_weaken_blocking_recovery(client,session_factory,monkeypatch,preview,failure):
    set_on(monkeypatch)
    from test_completeness_gate import test_g01_hard_conflict_after_rewrite_failure_never_delivered_as_writable
    test_g01_hard_conflict_after_rewrite_failure_never_delivered_as_writable(
        client,session_factory,monkeypatch,preview,failure)

def test_s06_changed_ancestor_after_writer_does_not_mix_reviewer_snapshot(client,db_session,session_factory,monkeypatch):
    set_on(monkeypatch)
    p,path=chain(db_session,["林默把银表交给姐姐保管。","远灯不亮。"],"林默上车。")
    anc,target=path[0].id,path[-1].id
    calls=[]
    def writer(self,*,system,user,**kw):
        calls.append(("W",user))
        with session_factory() as other:
            old=other.get(Node,anc)
            old.content="林默把银表收回衣袋。"
            old.content_generation+=1
            other.commit()
        return LLMResult(text="林默拿出银表。",model=self.model)
    def verifier(self,*,system,user,task,**kw):
        calls.append(("V",user))
        return LLMResult(text='{"findings":[]}',model=self.model)
    monkeypatch.setattr(FakeProvider,"generate_text",writer)
    monkeypatch.setattr(FakeProvider,"generate_json",verifier)
    r=client.post(f"/api/v1/nodes/{target}/content:generate",json={"preview":True})
    assert r.status_code==409,r.text
    assert r.json()["error"]["code"]=="CONTEXT_SOURCE_CHANGED"
    assert [c[0] for c in calls]==["W"]
    with session_factory() as session:assert not session.get(Node,target).content

@pytest.mark.parametrize("status,code",[(502,"LLM_AUTH_ERROR"),(429,"LLM_RATE_LIMITED")])
def test_g04_writer_provider_failure_keeps_code_without_secret_or_fallback(client,session_factory,monkeypatch,status,code):
    set_on(monkeypatch)
    with session_factory() as db:
        p,_,node,_,relation=_seed(db);nid,pid,secret=node.id,p.id,relation.true_relation
    calls=[]
    def writer(self,*,system,user,**kw):
        calls.append(user);raise AppError(status,code,"模拟不安全的供应方诊断："+secret)
    monkeypatch.setattr(FakeProvider,"generate_text",writer)
    r=client.post(f"/api/v1/nodes/{nid}/content:generate",json={"preview":True,"instruction":"不得揭露两人真实关系。"})
    assert r.status_code==status and r.json()["error"]["code"]==code,r.text
    assert len(calls)==1 and secret not in calls[0] and secret not in r.text
    with session_factory() as db:
        rows=db.scalars(select(LLMCall).where(LLMCall.project_id==pid)).all()
        assert len(rows)==1 and secret not in str(rows[0].error_message)

def test_s04_bad_review_provider_detail_not_public_or_stored(client,session_factory,monkeypatch):
    set_on(monkeypatch)
    with session_factory() as db:
        p,_,node,_,relation=_seed(db);nid,pid,secret=node.id,p.id,relation.true_relation
    calls=[]
    def writer(self,*,system,user,**kw):
        calls.append(("W",user));return LLMResult(text="林默注视雨幕。",model=self.model)
    def reviewer(self,*,system,user,task,**kw):
        calls.append(("V",user));raise AppError(502,"LLM_AUTH_ERROR","模拟错误详情："+secret)
    monkeypatch.setattr(FakeProvider,"generate_text",writer)
    monkeypatch.setattr(FakeProvider,"generate_json",reviewer)
    r=client.post(f"/api/v1/nodes/{nid}/content:generate",json={"preview":True,"instruction":"不能透露真实关系。"})
    assert r.status_code==200,r.text
    assert [x[0] for x in calls]==["W","V"]
    assert all(secret not in t for _,t in calls) and secret not in r.text
    assert not r.json()["quality"]["blocked"] and not r.json()["quality"]["passed"]
    assert r.json()["quality"]["review_complete"] is False
    with session_factory() as db:
        rows=db.scalars(select(LLMCall).where(LLMCall.project_id==pid)).all()
        assert len(rows)==2 and all(secret not in str(row.error_message) for row in rows)

@pytest.mark.parametrize("exclude_kind",["fact_id","ledger_block","canon"])
def test_s03_excluded_hard_fact_not_revived_in_rewrite_or_author_feedback(client,session_factory,monkeypatch,exclude_kind):
    set_on(monkeypatch)
    with session_factory() as db:
        p,root,node,_,_=_seed(db)
        # A proper authored update generates the effective temporal fact.
        # Direct ORM edits alone need not replace the confirmed time projection.
        dead,*_=ledger.write_fact(db,p,root,{"subject_type":"character","subject_name":"老周",
            "predicate":"状态","value":"已死亡（静羽碑记）","confidence":"fact"},source="author")
        db.commit();nid,pid,fid=node.id,p.id,dead.id
        facts,_,_=ledger.collect_valid(db,p.id,compute_path_to_node(db,p,node),node.id,phase="before")
        assert any(x.id==fid and "静羽碑记" in x.value for x in facts)
    calls=capture(monkeypatch,("老周推门进来。","老周推门进来。","老周推门进来。"))
    payload={"preview":True}
    if exclude_kind=="fact_id":payload["author_excludes"]=[fid]
    elif exclude_kind=="ledger_block":payload["author_excludes"]=["ledger_facts"]
    else:payload["excluded_sources"]=["canon"]
    r=client.post(f"/api/v1/nodes/{nid}/content:generate",json=payload)
    assert r.status_code==200,r.text
    assert r.json()["quality"]["blocked"] is True
    assert len([c for c in calls if c[0]=="W"])==3
    assert all("静羽碑记" not in c[1]+c[2] for c in calls)
    assert "静羽碑记" not in r.text
    calls.clear()
    audited=client.post(f"/api/v1/nodes/{nid}/content:audit",json={**{k:v for k,v in payload.items() if k!="preview"},"content":"老周推门进来。"})
    assert audited.status_code==200,audited.text
    assert audited.json()["quality"]["blocked"] and "静羽碑记" not in audited.text
    assert all("静羽碑记" not in c[1]+c[2] for c in calls)

@pytest.mark.parametrize("damage",["source_refs","source_refs_and_manifest","source_refs_manifest_and_digest"])
def test_i03_forged_source_cannot_reach_proposal(client,db_session,session_factory,monkeypatch,damage):
    set_on(monkeypatch);pid,ids,rid,excluded=make_agent(client,session_factory,db_session)
    calls=capture(monkeypatch)
    with session_factory() as session:
        ctx=toolctx(session,pid,ids,rid)
        generated=generate_content_draft(GenerateArgs(),ctx);did=generated["data"]["draft_id"]
        check_content_draft(CheckArgs(draft_id=did),ctx)
        draft=session.get(AgentDraft,did)
        other=ids[1] # explicitly excluded source, never an authorized prose ref
        forged={"type":"node","node_id":other,"source_kind":"node","start":0,"end":3,
                "content_hash":"f"*64,"revision":"999"}
        refs=json.loads(draft.source_refs_json);refs.append(forged)
        draft.source_refs_json=json.dumps(refs,ensure_ascii=False)
        if damage!="source_refs":
            m=json.loads(draft.manifest_json)
            next(b for b in m["blocks"] if b["id"]=="adjacent_chapters")["source_refs"].append(forged)
            if damage=="source_refs_manifest_and_digest":
                from app.agent.tools import _ref_digest
                m["policy"]["continuation_checks"]["delivered_refs_hash"]=_ref_digest(refs)
            draft.manifest_json=json.dumps(m,ensure_ascii=False)
        session.commit()
        with pytest.raises(AppError) as ex:create_content_proposal(ProposalArgs(draft_id=did),ctx)
        assert ex.value.status_code in (409,422)
    assert [c[0] for c in calls]==["W"]

@pytest.mark.parametrize("checks",[True,False])
def test_i03_same_second_drafts_are_ordered_by_generation_not_random_id(client,db_session,session_factory,monkeypatch,checks):
    # Restore the live setting with monkeypatch, rather than replacing the
    # shared cached Settings instance and affecting later matrix cases.
    monkeypatch.setattr(get_settings(),"continuation_checks",checks)
    from datetime import datetime,timezone
    from app.agent import tools
    class FixedClock(datetime):
        @classmethod
        def now(cls,tz=None):
            return cls(2026,12,29,10,10,10,tzinfo=timezone.utc)
    monkeypatch.setattr(tools,"datetime",FixedClock)
    pid,ids,rid,_=make_agent(client,session_factory,db_session)
    calls=capture(monkeypatch,("第一版。","第二版。","第三版。"))
    with session_factory() as session:
        ctx=toolctx(session,pid,ids,rid)
        first=generate_content_draft(GenerateArgs(),ctx)["data"]["draft_id"]
        # Simulate a historical row with the old second-only format.
        session.get(AgentDraft,first).created_at="2026-12-29T10:10:10Z"
        session.commit()
        second=revise_content_draft(ReviseArgs(draft_id=first,instruction="保持短句。"),ctx)["data"]["draft_id"]
        assert ctx.draft.id==second
        third=generate_content_draft(GenerateArgs(),ctx)["data"]["draft_id"]
        assert ctx.draft.id==third and third!=second!=first
        dates=[session.get(AgentDraft,item).created_at.rstrip("Z") for item in (first,second,third)]
        assert dates==sorted(set(dates)),dates
    assert [c[0] for c in calls]==["W","W","W"]
