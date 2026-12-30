"""Real writer messages across candidate entry points; synthetic, isolated Fake."""
from __future__ import annotations
import json
from sqlalchemy import select, func
from app.config import get_settings
from app.llm.base import LLMResult
from app.errors import AppError
from app.llm.providers import FakeProvider
from app.llm.context_manifest import ContextPolicy
from app.agent.runtime import ALLOWED_TOOL_NAMES, run_agent
from app.agent.base import ScriptedAgentProvider
from app.agent.tools import build_registry
from app.models import AgentRun, AgentDraft, Node, NarrativeEvent
from app.services.ledger_patch import patch_hash, LedgerPatch

PROJECTS="/api/v1/projects"
NODES="/api/v1/nodes"
KEEP="银鸟徽章背后刻着河流"
TAIL="门栓还没有完全拉开"
EXCLUDED="赤绒抽屉藏着备用品"
SIBLING="旁支蓝灰石柱"
FUTURE="明日才会出现的黑金车"
TEMP="仅本次参考烟青色笔记"
PATCH_NOTE="仅这次写纸鹤传递"


def seed(client):
    project=client.post(PROJECTS,json={"title":"合成入口演练"}).json()["id"]
    def node(title,text,parent=None):
        r=client.post(f"{PROJECTS}/{project}/nodes",json={
           "title":title,"summary":"场面推进。","parent_id":parent,"writing_mode":"ai","content":text})
        assert r.status_code==201,r.text
        return r.json()["id"]
    root=node("序场",KEEP+"。")
    excluded=node("旧场",EXCLUDED+"。",root)
    near=node("未完场面",TAIL+"。",excluded)
    target=node("继续","",near)
    sibling=node("另一走向",SIBLING+"。",root)
    future=node("后续",FUTURE+"。",target)
    select_target(client,target)
    return project,root,excluded,near,target,sibling,future


def select_target(client,target):
    r=client.post(f"{NODES}/{target}/select")
    assert r.status_code==200,r.text


def capture(monkeypatch):
    settings=get_settings()
    assert settings.llm_provider=="fake"
    monkeypatch.setattr(settings,"continuation_strategy","candidate")
    calls=[]
    failures={"left":0}
    original_text=FakeProvider.generate_text
    original_json=FakeProvider.generate_json
    def text(self, *, system,user,max_tokens,**kw):
        calls.append(("text",system,user))
        if failures.get("writer"):
            raise AppError(502,"SYNTHETIC_WRITER_FAILURE","测试生成失败",False)
        if "【本段正文】\n" in user:
            chunk=user.split("【本段正文】\n",1)[1].split("\n\n【",1)[0]
            return LLMResult(text=chunk,model=self.model)
        if "选区" in system or "选中文本" in user:
            return original_text(self,system=system,user=user,max_tokens=max_tokens,**kw)
        return LLMResult(text="女孩站定，把纸鹤递过去。",model=self.model)
    def stream(self, *, system,user,max_tokens,on_delta,**kw):
        calls.append(("stream",system,user))
        on_delta("女孩站定，")
        on_delta("把纸鹤递过去。")
        return LLMResult(text="女孩站定，把纸鹤递过去。",model=self.model)
    def genjson(self, *, system,user,max_tokens,task,**kw):
        if task=="semantic_audit" and failures["left"]:
            failures["left"]-=1
            return LLMResult(text=json.dumps({"findings":[{
                 "rule_id":"semantic.hollow_assertion","severity":"FAIL","excerpt":"女孩站定",
                 "reason":"动作需更明确","suggestion":"补一个看向远处的动作"}]},ensure_ascii=False),model=self.model)
        if task=="shot_narration":
            calls.append(("shot",system,user))
        return original_json(self,system=system,user=user,max_tokens=max_tokens,task=task,**kw)
    monkeypatch.setattr(FakeProvider,"generate_text",text)
    monkeypatch.setattr(FakeProvider,"generate_text_stream",stream)
    monkeypatch.setattr(FakeProvider,"generate_json",genjson)
    return calls,failures


def ordinary(client,target,payload):
    r=client.post(f"{NODES}/{target}/content:generate",json=payload)
    assert r.status_code==200,r.text
    return r.json()


def sse(client,target,payload):
    with client.stream("POST",f"{NODES}/{target}/content:generate:stream",json=payload) as r:
        assert r.status_code==200,r.read()
        events=[json.loads(line[5:].strip()) for line in r.iter_lines() if line.startswith("data:")]
    done=[e["result"] for e in events if e.get("type")=="done"]
    assert len(done)==1,events
    return done[0]


def assert_scope(calls, *, temporary=False):
    assert calls
    for _,system,user in calls:
        prompt=system+"\n"+user
        assert KEEP in prompt and TAIL in prompt
        assert EXCLUDED not in prompt and SIBLING not in prompt and FUTURE not in prompt
        assert (TEMP in prompt)==temporary
        assert (PATCH_NOTE in prompt)==temporary


def agent(client,session_factory,project,path,excluded,target,instruction):
    conv=client.post(f"{PROJECTS}/{project}/agent/conversations",json={"title":"入口"}).json()["id"]
    policy=ContextPolicy(project_id=project,target_node_id=target,path_ids=path,author_excludes=[excluded])
    with session_factory() as session:
        run=AgentRun(conversation_id=conv,project_id=project,user_goal=instruction,target_node_id=target,
            status="queued",authorized_tools_json=json.dumps(list(ALLOWED_TOOL_NAMES)),
            write_scope_json=json.dumps({"draft":True,"proposal":"node_content","context_policy":policy.as_dict()}),
            prompt_version="v1",prompt_hash="0"*64,model="fake-test")
        session.add(run);session.commit();rid=run.id
    provider=ScriptedAgentProvider([
        {"kind":"tool","tool_name":"generate_content_draft","arguments":{"instruction":instruction}},
        {"kind":"final","message":"草稿好了"}])
    with session_factory() as session:
        run_agent(session,rid,provider_override=provider,tool_registry=build_registry())
        drafts=session.scalars(select(AgentDraft).where(AgentDraft.run_id==rid)).all()
        assert len(drafts)==1
    return json.loads(drafts[0].manifest_json)["blocks"]


def material_ranges(blocks,root,near,excluded,sibling,future):
    ranges={(r["node_id"],r["start"],r["end"]) for b in blocks if not b.get("dropped")
            for r in b.get("source_refs",[]) if r.get("type")=="node" and "start" in r and "end" in r}
    assert {root,near} <= {r[0] for r in ranges}
    assert not {excluded,sibling,future} & {r[0] for r in ranges}
    return ranges


def test_i01_ordinary_sse_agent_and_gate_rewrite(client,db_session,session_factory,monkeypatch):
    project,root,excluded,near,target,sibling,future=seed(client)
    calls,failures=capture(monkeypatch)
    instruction="核对银鸟徽章，再承接门栓动作。"
    payload={"preview":True,"instruction":instruction,"author_excludes":[excluded]}
    ordinary_result=ordinary(client,target,payload)
    assert_scope(calls); assert len(calls)==1
    expected=material_ranges(ordinary_result["context_manifest"],root,near,excluded,sibling,future)
    calls.clear()
    sse_result=sse(client,target,payload)
    assert_scope(calls); assert any(c[0]=="stream" for c in calls)
    assert material_ranges(sse_result["context_manifest"],root,near,excluded,sibling,future)==expected
    calls.clear()
    agent_blocks=agent(client,session_factory,project,[root,excluded,near,target],excluded,target,instruction)
    assert_scope(calls); assert len(calls)==1
    assert material_ranges(agent_blocks,root,near,excluded,sibling,future)==expected
    calls.clear()
    failures["left"]=1
    result=ordinary(client,target,payload)
    assert len(calls)==2 and failures["left"]==0
    assert_scope(calls)
    from app.services.continuation_flow import enabled
    if enabled():
        assert "补一个看向远处的动作" not in calls[1][2]
        assert "女孩站定" in calls[1][2]
        assert result["quality"]["lint_rounds"] == 1
    else:
        assert "补一个看向远处的动作" in calls[1][2]
    assert material_ranges(result["context_manifest"],root,near,excluded,sibling,future)==expected
    assert result["node"]["content"] in ("",None)
    assert db_session.get(Node,target,populate_existing=True).content in ("",None)


def test_p06_preview_scope_patch_reference_and_confirm_once(client,session_factory,monkeypatch):
    project,root,excluded,near,target,sibling,future=seed(client)
    calls,failures=capture(monkeypatch)
    direction="女孩把纸鹤递过去"
    patch={"operations":[{"type":"add_event","description":"纸鹤传递伏笔","kind":"foreshadow",
         "state":"planned","related":["女孩","纸鹤"],"keywords":["纸鹤"],
         "evidence":{"direction_quote":direction,"ledger_entry":"银鸟徽章"}}],
         "prompt_note":PATCH_NOTE,"summary":"增加纸鹤传递伏笔","allow_conflicts":[]}
    payload={"preview":True,"instruction":"核对银鸟徽章再续写","direction":direction,
        "ledger_patch":patch,"author_excludes":[excluded],
        "settings":{"reference_text":TEMP,"reference_node_ids":[excluded,sibling]}}
    def count():
        with session_factory() as session:
            return session.scalar(select(func.count()).select_from(NarrativeEvent).where(
                NarrativeEvent.project_id==project,NarrativeEvent.description=="纸鹤传递伏笔"))
    failures["left"]=1
    ordinary(client,target,payload)
    assert len(calls)==2
    assert_scope(calls,temporary=True)
    assert count()==0
    calls.clear()
    failures["left"]=1
    sse(client,target,payload)
    assert len(calls)==2 and failures["left"]==0
    assert_scope(calls,temporary=True)
    assert count()==0
    calls.clear()
    request_id="synthetic-p06-cancel"
    assert client.post(f"/api/v1/ai-cancel/{request_id}").status_code==204
    with client.stream("POST",f"{NODES}/{target}/content:generate:stream",json={**payload,"request_id":request_id}) as cancelled:
        events=[json.loads(line[5:].strip()) for line in cancelled.iter_lines() if line.startswith("data:")]
    assert any(e["type"]=="error" and e["error"]["code"]=="AI_CANCELLED" for e in events)
    assert count()==0
    failures["writer"]=True
    failed=client.post(f"{NODES}/{target}/content:generate",json=payload)
    assert failed.status_code>=400 and count()==0
    failures["writer"]=False
    calls.clear()
    plain={"preview":True,"instruction":payload["instruction"],"author_excludes":[excluded]}
    ordinary(client,target,plain)
    assert_scope(calls)
    assert count()==0
    parsed=LedgerPatch.model_validate(patch)
    base={"content":"女孩把纸鹤递过去。","ledger_patch":patch,"patch_hash":patch_hash(parsed),
        "idempotency_key":"single-confirm","patch_not_applied_action":"register"}
    bad=client.patch(f"{NODES}/{target}",json={**base,"patch_hash":"0"*64})
    assert bad.status_code>=400 and count()==0
    for _ in range(2):
        saved=client.patch(f"{NODES}/{target}",json=base)
        assert saved.status_code==200,saved.text
    assert count()==1


def test_i01_local_edit_and_shot_dont_use_future_or_sibling(client,monkeypatch):
    project,root,excluded,near,target,sibling,future=seed(client)
    calls,_=capture(monkeypatch)
    content="女孩伸手摸到银鸟徽章。她听见门外的风。"
    saved=client.patch(f"{NODES}/{target}",json={"content":content})
    assert saved.status_code==200,saved.text
    calls.clear()
    r=client.post(f"{NODES}/{target}/content:local-edit",json={
       "selection_start":0,"selection_end":len("女孩伸手摸到银鸟徽章。"),"preview":True})
    assert r.status_code==200,r.text
    assert calls
    for _,system,user in calls:
        assert SIBLING not in system+user and FUTURE not in system+user
    calls.clear()
    shot=client.post(f"{PROJECTS}/{project}/shots",json={"node_id":target,"visual_description":"女孩的手摸徽章","narration":"她伸手。"})
    assert shot.status_code==201,shot.text
    r=client.post(f"/api/v1/shots/{shot.json()['id']}/narration:rewrite",json={"preview":True})
    assert r.status_code==200,r.text
    assert any(c[0]=="shot" for c in calls)
    for _,system,user in calls:
        assert SIBLING not in system+user and FUTURE not in system+user





def test_i01_polish_and_long_polish_stay_in_own_source(client,monkeypatch):
    project,root,excluded,near,target,sibling,future=seed(client)
    calls,_=capture(monkeypatch)
    short="女孩拿起银鸟徽章，又把手收回来。"
    assert client.patch(f"{NODES}/{target}",json={"content":short}).status_code==200
    calls.clear()
    r=client.post(f"{NODES}/{target}/content:polish",json={"preview":True})
    assert r.status_code==200,r.text
    assert calls and short in calls[0][2]
    assert all(SIBLING not in s+u and FUTURE not in s+u for _,s,u in calls)
    source="\n\n".join(f"第{i}段。女孩推开门，伸手接住衣角，望着窗外。" for i in range(350))
    assert client.patch(f"{NODES}/{target}",json={"content":source}).status_code==200
    calls.clear()
    r=client.post(f"{NODES}/{target}/content:polish",json={"preview":True})
    assert r.status_code==200,r.text
    chunks=[u.split("【本段正文】\n",1)[1].split("\n\n【",1)[0] for _,s,u in calls if "【本段正文】\n" in u]
    assert len(chunks)>1
    assert "".join(chunks)==source
    assert all(SIBLING not in s+u and FUTURE not in s+u for _,s,u in calls)
    assert r.json()["node"]["content"]==source

