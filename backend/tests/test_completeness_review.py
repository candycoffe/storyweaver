"""Public, invented control stories. Capture the Fake provider boundary, not just a manifest."""
from dataclasses import replace
from types import SimpleNamespace as N
import json

import pytest
from sqlalchemy import select
from app.config import get_settings
from app.errors import AppError
from app.llm.base import LLMResult
from app.llm.continuation_fit import Part
from app.llm.continuation_checks import prepare_history
from app.llm.continuation_selection import Fragment, Passage, SourceIntegrityError
from app.llm.continuation_visibility import Visibility
from app.llm.context_manifest import estimate_tokens
from app.llm.providers import FakeProvider
from app.models import LLMCall, Project, Node
from app.services import continuation_review as cr, continuation_semantic as sem
from app.services import content_review as svc

REMOTE="穆秋把藤匣里的银壳怀表交给袁禾保管。"
DRAFT="穆秋从衣袋取出银壳怀表，核对车站时间。"
TAIL="百叶窗下垫着量杯和木塞。"
SECRET="匿名暗文萤叶九号"
def fact(subject,value,i=None,pred="材质"):
    return Part("ledger_facts",f"【叙事台账·事实｜当前节点有效】\n- {subject}｜{pred}：{value}（自节点1）",
                [{"type":"narrative_fact","id":i or subject,"node_id":"origin"}])
def context(*,facts=(),hidden=(SECRET,),grant=True,source=REMOTE,selection=None):
    remote=Passage("origin","小站0",source,0,revision="2",content_hash="synthetic-source")
    near=Passage("near","小站3","纸船在河里打转。"*70+TAIL,3,revision="1")
    snapshot=prepare_history([remote,near],facts,{"near"})
    # Mutable proxy only for fault injection / revision reruns. Normal selection is the
    # production index over anonymous source files, never a precomputed answer.
    history=N(passages=snapshot.passages,recent_ids=snapshot.recent_ids,parts=snapshot.parts,select=selection or snapshot.select)
    return N(checks_history=history if grant else None,visibility=Visibility(hidden),source_stamp=("p","n",1),policy=None)
@pytest.fixture
def world(client,db_session):
    p=client.post("/api/v1/projects",json={"title":"无字车站"}).json()["id"]
    n=client.post(f"/api/v1/projects/{p}/nodes",json={"title":"取件","summary":"等车"}).json()["id"]
    return db_session,db_session.get(Project,p),db_session.get(Node,n)
@pytest.fixture
def probe(monkeypatch):
    sent=[]
    state={"result":{"findings":[]},"finish":"stop","error":None}
    def send(self, **kw):
        assert kw["task"]=="semantic_audit"
        sent.append((self.model,kw.copy()))
        if state["error"]:raise state["error"]
        raw=state["result"]; wire=raw if isinstance(raw,str) else json.dumps(raw,ensure_ascii=False)
        return LLMResult(wire,self.model,17,9,state["finish"])
    monkeypatch.setattr(FakeProvider,"generate_json",send)
    return state,sent
def run(world, ctx, text=DRAFT, *, check=None, reuse=False,before=None):
    db,p,n=world
    return svc.review_once(session=db,project=p,node=n,active_path=[n],text=text,checks_enabled=True,
                           checks_context=ctx,draft_check=check,reuse_success=reuse,
                           provider_factory=lambda _:FakeProvider(model="audit-base"),
                           before_provider_call=before).review
def opinion(rule="semantic.fact_loss",excerpt="铜铃的材质是陶。",**kw):
    return dict(rule_id=rule,severity="FAIL",excerpt=excerpt,reason="当前描述相反。",suggestion="请核对。",**kw)
def test_fixed_before_after_watch_and_stress(world,probe):
    state,sent=probe
    unrelated=[fact("小工"+str(i),"完成另一批沙袋收放，表面未见磨损。",pred="记录") for i in range(2050)]
    special=[fact("穆秋","去青砖场等车",pred="约定"),
             Part("ledger_relations","【关系】\n- 穆秋 → 袁禾｜表面：来往",[]),
             Part("open_events","【事件】\n- [setup/planted] 怀表尚待检修｜关键词：怀表",[])]
    for rows in ([],unrelated+special):
        ctx=context(facts=rows)
        calls=[]; check=cr.inspect_draft(ctx,DRAFT)
        assert check.notes and not check.failed
        report=run(world,ctx,check=check,before=lambda:calls.append(1))
        kw=sent[-1][1]; assert REMOTE in kw["user"] and TAIL in kw["user"]
        if rows: assert all(k in kw["user"] for k in ("去青砖场等车","表面：来往","怀表尚待检修"))
        assert calls==[1] and kw["user"].count(DRAFT)==1 and "小工" not in kw["user"]
        assert report["status"]=="pass" and report["review_complete"] and report["comparison_chars"]<=4000
        print("comparison",len(rows),report["comparison_chars"],"total",len(kw["system"])+len(kw["user"]),
              "tokens",estimate_tokens(kw["system"])+estimate_tokens(kw["user"]))
    assert len(sent)==2
@pytest.mark.parametrize("draft",[
    "他想起当年取出银壳怀表的那天。","假如穆秋能取出银壳怀表就不会迟到。",
    "穆秋从衣袋取出另一块怀表。","穆秋撒谎说自己已取出银壳怀表。",
    "穆秋取出借来的银壳怀表。","穆秋刚拿回银壳怀表。穆秋从衣袋取出银壳怀表。",
    "穆秋从衣袋取出银壳怀表复制品。","穆秋点亮新买的桌灯。"])
def test_local_explanation_or_ambiguity_not_obligation(draft):
    assert not cr.inspect_draft(context(),draft).notes
def test_one_draft_no_carryover_or_leak(world,probe):
    ctx=context(); check=cr.inspect_draft(ctx,DRAFT)
    wrong=DRAFT.replace("穆秋","钟玉")
    assert len(wrong)==len(DRAFT) and not check.matches(ctx,wrong)
    assert run(world,ctx,wrong,check=check)["status"]=="error"
    assert not probe[1]
    assert run(world,context(grant=False))["status"]=="error" and not probe[1]
    assert not cr.inspect_draft(context(source=REMOTE+SECRET),DRAFT).notes
@pytest.mark.parametrize("f,valid",[
    (opinion(source_id="E1"),True),
    (opinion(source_quote="铜铃｜材质：铁"),True),
    (dict(opinion(),reason="依据「铜铃｜材质：铁」"),True),
    (opinion(excerpt="银盘的材质是陶。",source_id="E1"),False),
    (opinion(excerpt="铜铃的材质是铁。",source_id="E1"),False),
    (opinion(excerpt="铜铃不是鼓。",source_id="E1"),False),
    (opinion(excerpt="铜铃的材质是陶。",source_id="E912"),False),
    (dict(opinion(source_id="E1"),suggestion=SECRET),False),
    (opinion(excerpt="过去铜铃的材质是陶。",source_id="E1"),False),
    (opinion(excerpt="根本没有的引句。",source_id="E1"),False),
    (opinion(rule="semantic.hollow_assertion",excerpt="一切都很重要。"),True)])
def test_every_claim_grounded_or_language(world,probe,f,valid):
    ctx=context(facts=[fact("铜铃","铁")])
    draft="铜铃的材质是陶。银盘的材质是陶。铜铃不是鼓。一切都很重要。回忆中，过去铜铃的材质是陶。"
    # Keep each tested quote unique. Duplicate occurrences are not valid locations.
    if f["excerpt"]=="铜铃的材质是陶。": draft=draft.partition("回忆中")[0]
    probe[0]["result"]={"findings":[f]}
    result=run(world,ctx,draft,reuse=True)
    assert ("fail"==result["status"])==valid,result
    assert result["review_complete"]==valid
    assert SECRET not in json.dumps(result,ensure_ascii=False)
    assert len(probe[1])==1
def test_draft_cannot_grant_or_make_old_transfer_a_fact(world,probe):
    ctx=context()
    for excerpt in (DRAFT,"主人公决定不履行旧约。","没有再提往事。"):
        probe[0]["result"]={"findings":[opinion(excerpt=excerpt,source_id="E1")]}
        r=run(world,ctx,excerpt)
        assert r["status"]!="fail" and not r["findings"]
def test_no_source_pruning_for_language(world,probe):
    ctx=context(); state,sent=probe
    draft="她很悲伤。她独自站在月台上。"
    state["result"]={"findings":[opinion(rule="semantic.emotion_label",excerpt="她很悲伤。")]}
    assert run(world,ctx,draft)["status"]=="fail"
    state["result"]["findings"][0]["severity"]="WARN"
    r=run(world,ctx,draft)
    assert r["status"]=="pass" and r["findings"][0]["severity"]=="WARN"
@pytest.mark.parametrize("payload,finish",[
    ("","stop"),("17","stop"),({"findings":[7]},"stop"),({"bogus":[]}, "stop"),
    ({"findings":[]},"length"),({"findings":[]},"content_filter"),({"findings":[opinion(source_id="FAKE")]},"stop"),
    ({"findings":[dict(opinion(),rule_id="bogus")]},"stop")])
def test_bad_output_uncached(world,probe,payload,finish):
    state,sent=probe;state.update(result=payload,finish=finish);ctx=context()
    for _ in range(2):
        r=run(world,ctx,reuse=True)
        assert r["status"]=="error" and not r["review_complete"]
    assert len(sent)==2
def test_provider_errors_do_not_fallback_or_log_secret(world,probe):
    state,sent=probe;ctx=context()
    for code in (401,429,504):
        state["error"]=AppError(code,"SYNTHETIC",SECRET,True)
        assert run(world,ctx)["status"]=="error"
    db,p,n=world
    assert len(sent)==3 and all(SECRET not in (row.error_message or "") for row in db.scalars(select(LLMCall).where(LLMCall.project_id==p.id)))
    state["error"]=AppError(499,"AI_CANCELLED",SECRET,False)
    with pytest.raises(AppError): run(world,ctx)
    assert len(sent)==4
def test_material_or_inspection_fault_never_expands_scope(world,probe,monkeypatch):
    ctx=context(); ctx.checks_history.select=lambda _:(_ for _ in ()).throw(RuntimeError(SECRET))
    r=run(world,ctx)
    assert not probe[1] and SECRET not in json.dumps(r,ensure_ascii=False)
    ctx=context()
    monkeypatch.setattr(cr,"build_packet",lambda *a,**k:(_ for _ in ()).throw(ValueError(SECRET)))
    r=run(world,ctx);assert not r["review_complete"] and not probe[1]
    ctx.checks_history.select=lambda _:(_ for _ in ()).throw(SourceIntegrityError("范围失效"))
    with pytest.raises(SourceIntegrityError):run(world,ctx)
def test_zero_threshold_labels_and_draft_cover(world,probe,monkeypatch):
    ctx=context(facts=[fact("铜铃","铁")])
    draft="铜铃的材质是陶。"
    chk=cr.inspect_draft(ctx,draft); p=cr.build_packet(chk); n=len(p.text)
    assert len(cr.build_packet(chk,n).text)==n and len(cr.build_packet(chk,n-1).text)<n
    assert cr.build_packet(chk,0).text=="" and cr.build_packet(chk,0).partial
    settings=get_settings(); monkeypatch.setattr(settings,"content_model_windows",{"route-real":100000});monkeypatch.setattr(settings,"llm_task_models",{"ledger_audit":"route-real"})
    raw="字"*19993+"末尾标志甲乙丙"
    assert len(raw)==20000
    r=run(world,ctx,raw)
    assert probe[1][-1][0]=="route-real" and raw in probe[1][-1][1]["user"] and r["coverage_chars"]==20000 and r["window_verified"]
    r=run(world,ctx,raw+"超",reuse=True);assert r["truncated"] and not r["review_complete"] and r["coverage_chars"]==20000
    assert raw+"超" not in probe[1][-1][1]["user"]
    monkeypatch.setattr(settings,"content_model_windows",{"route-real":500});n=len(probe[1])
    assert run(world,ctx,raw)["status"]=="error" and len(probe[1])==n
    monkeypatch.setattr(settings,"content_model_windows",{})
    assert not run(world,ctx)["window_verified"]
def test_cache_scope_and_callback(world,probe,monkeypatch):
    ctx=context(); calls=[]; settings=get_settings()
    def go(c=ctx,t=DRAFT):return run(world,c,t,reuse=True,before=lambda:calls.append(1))
    assert go()["review_complete"] and go()["review_complete"] and len(probe[1])==len(calls)==1
    change=DRAFT.replace("穆秋","钟玉");go(t=change);assert len(probe[1])==2
    ctx.policy=N(as_dict=lambda:{"included_sources":[]});go();assert len(probe[1])==3
    ctx.source_stamp=("p","n",2);go(); assert len(probe[1])==4
    ctx.checks_history.passages=(replace(ctx.checks_history.passages[0],revision="3"),)+ctx.checks_history.passages[1:]
    go(); assert len(probe[1])==5
    monkeypatch.setattr(cr,"REVIEW_VERSION","audit-new-test");go(); assert len(probe[1])==6
    monkeypatch.setattr(settings,"llm_task_models",{"ledger_audit":"other-audit-model"})
    go();assert len(probe[1])==7
    key=sem._scope_key(cr.inspect_draft(ctx,DRAFT),ctx);ctx.visibility=Visibility(("另一匿名禁词",));assert key!=sem._scope_key(cr.inspect_draft(ctx,DRAFT),ctx)
    assert len(calls)==len(probe[1])

def test_many_relevant_rows_partial_repeated_and_shrink_to_actual_window(world,probe,monkeypatch):
    ctx=context(facts=[fact("穆秋",f"第{i}段荷重结果："+"榫眼未闭合，"*12,i=str(i),pred="记录") for i in range(95)])
    group=cr.inspect_draft(ctx,DRAFT)
    full=cr.build_packet(group)
    assert full.partial and 0<len(full.text)<=4000
    high=run(world,ctx,reuse=True)
    high2=run(world,ctx,reuse=True)
    assert high2==high and len(probe[1])==2 and high["history_partial"] and not high["review_complete"]
    settings=get_settings()
    system=probe[1][-1][1]["system"]; user=probe[1][-1][1]["user"]
    available=estimate_tokens(system)+estimate_tokens(user.replace(full.text,""))+1400+80
    monkeypatch.setattr(settings,"content_model_windows",{"audit-base":available})
    low=run(world,ctx)
    sent=probe[1][-1][1]
    assert DRAFT in sent["user"] and estimate_tokens(sent["system"])+estimate_tokens(sent["user"])+sent["max_tokens"]<=available
    assert low["history_partial"] and low["comparison_chars"]<high["comparison_chars"]
def test_retry_cannot_spend_another_agent_step_or_switch_model(world,probe):
    ctx=context(); blocked=[]
    def denied():
        blocked.append(1)
        raise AppError(403,"BUDGET_REACHED","授权限定一次审核",False)
    with pytest.raises(AppError) as e:run(world,ctx,before=denied)
    assert e.value.code=="BUDGET_REACHED" and blocked==[1] and not probe[1]
def test_assertion_with_actor_time_and_same_object_grounded_in_far_prose(world,probe):
    ctx=context(source="车轴的材质是铁。")
    history=ctx.checks_history
    for pos in (0,720):
        from app.llm.continuation_checks import prepare_history
        far=Passage("far","箱底清单","砂纸落在地上。"*pos+"车轴的材质是铁。",0,revision="4")
        ctx.checks_history=prepare_history([far],(),())
        raw="车轴的材质是陶。"; probe[0]["result"]={"findings":[opinion(excerpt=raw,source_quote="车轴的材质是铁。")]}
        ok=run(world,ctx,raw)
        assert ok["status"]=="fail" and "车轴的材质是铁。" in probe[1][-1][1]["user"]
        for statement in ("我想起，从前车轴的材质是陶。","车轴的材质是金属。","袖扣的材质是陶。","车轴右边的小轮的材质是陶。"):
            excerpt=statement.partition("从前")[2] or statement
            probe[0]["result"]={"findings":[opinion(excerpt=excerpt,source_quote="车轴的材质是铁。")]}
            assert run(world,ctx,statement)["status"]!="fail"
def test_cache_project_user_overlay_rev_and_noncacheable_default(world,probe):
    ctx=context(); db,p,n=world; fake=FakeProvider(model="audit-base")
    class Serv:
        provider=fake;default_model="audit-base";max_output_tokens=1400
        def generate_json(self,**kw):
            kw.pop("endpoint")
            output=fake.generate_json(**kw,max_tokens=1400)
            return json.loads(output.text),output
    check=cr.inspect_draft(ctx,DRAFT)
    def go(project_id,user_id,overlay,reuse=True):
        return sem.audited(Serv(),N(id=project_id,user_id=user_id),n,DRAFT,ctx,check,reuse,overlay)
    go(p.id,"author-1","v1");go(p.id,"author-1","v1");assert len(probe[1])==1
    go(p.id,"author-2","v1");go("another-project","author-2","v1");go(p.id,"author-1","v2")
    assert len(probe[1])==4
    go(p.id,"author-1","v2",False);go(p.id,"author-1","v2",False);assert len(probe[1])==6

@pytest.mark.parametrize("fault",["reverse","crop"])
def test_recoverable_failure_only_scoped_legacy_and_once_with_known_window(world,probe,monkeypatch,fault):
    ctx=context();ctx.target_node_id=world[2].id
    monkeypatch.setattr(get_settings(),"content_model_windows",{"audit-base":8000})
    def fail(*a,**kw):raise ValueError("模拟可恢复故障")
    if fault=="reverse":ctx.checks_history.select=fail
    else:monkeypatch.setattr(cr,"build_packet",fail)
    calls=[]
    for _ in range(2):
        q=run(world,ctx,reuse=True,before=lambda:calls.append(1))
        assert not q["review_complete"] and q["history_partial"] and q["status"]=="error"
        u=probe[1][-1][1]["user"]
        assert DRAFT in u and REMOTE not in u and TAIL in u and "前文原文摘录" in u and SECRET not in u
    assert len(calls)==len(probe[1])==2

@pytest.mark.parametrize("malformed",[
    {"reason":{"nested":SECRET},"suggestion":["改写"]},
    {"suggestion":42},{"source_quote":[SECRET]},{"unexpected":{"secret":SECRET}},
])
def test_enhanced_semantic_bad_field_types_do_not_hard_fail_or_cache(world,probe,malformed):
    state,sent=probe
    draft="她很悲伤。"
    state["result"]={"findings":[{**opinion(rule="semantic.emotion_label",excerpt=draft),**malformed}]}
    ctx=context()
    for _ in range(2):
        report=run(world,ctx,draft,reuse=True)
        assert report["status"]=="error" and not report["review_complete"] and not report["findings"],report
        assert SECRET not in json.dumps(report,ensure_ascii=False)
    assert len(sent)==2
    # The well-formed existing language check still legitimately fails and caches.
    state["result"]={"findings":[opinion(rule="semantic.emotion_label",excerpt=draft)]}
    first=run(world,ctx,draft,reuse=True)
    assert first["status"]=="fail" and first["review_complete"]
    assert run(world,ctx,draft,reuse=True)==first and len(sent)==3

def test_old_historical_attribute_cannot_override_current_authorised_fact(world,probe):
    ctx=context(facts=[fact("灯匣","铁")],source="灯匣的材质是木。")
    text="灯匣的材质是铁。"
    probe[0]["result"]={"findings":[opinion(excerpt=text,source_quote="灯匣的材质是木。")]}
    r=run(world,ctx,text,reuse=True)
    assert "灯匣的材质是木。" in probe[1][-1][1]["user"]
    assert "灯匣｜材质：铁" in probe[1][-1][1]["user"]
    assert r["status"]!="fail" and not r["review_complete"] and not r["findings"],r
    assert run(world,ctx,text,reuse=True)==r and len(probe[1])==2
    # A genuine contradiction against the current effective fact remains valid.
    wrong="灯匣的材质是陶。"
    probe[0]["result"]={"findings":[opinion(excerpt=wrong,source_quote="灯匣｜材质：铁")]}
    r=run(world,ctx,wrong)
    assert r["status"]=="fail" and r["review_complete"],r
