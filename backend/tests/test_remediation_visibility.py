"""P03-P05: synthetic actual-generation regressions for reveal boundaries."""
import json

import pytest

from app.config import get_settings
from app.services import ledger
from test_continuation_scope_http import seed, capture, run


def relation(db, p, a, *, truth="暗号为朱雀", facade=True, known=None, partner="许东"):
    return ledger.write_relation(db,p,a,{
        "a_name":"林默","b_name":partner,"surface":"陌路搭档",
        "true_relation":truth,"facade":facade,
        "known_by":known if known is not None else {partner:False,"读者":False}
    },source="author")[0]


def event(db,p,a,n,r,*,bound=True,text="两人的暗号尚未公开"):
    return ledger.write_event(db,p,a,{
        "kind":"reveal","state":"planned","description":text,
        "related":[r.id],"planned_reveal_node":n.id if bound else None
    },source="author")


def assert_protected(calls,res, *secrets):
    messages = "\n".join(c[0]+c[1] for c in calls)
    manifest=json.dumps(res["context_manifest"],ensure_ascii=False)
    for secret in secrets:
        assert secret not in messages
        assert secret not in manifest
    assert "可以揭穿" not in messages


@pytest.mark.parametrize("mode",["legacy","shadow","candidate"])
@pytest.mark.parametrize("case",["unrelated","setting_veto","defer","multi_sentence","mixed_constraint","facade_unknown","bound_no_names"])
def test_actual_visibility(client,db_session,monkeypatch,mode,case,caplog):
    db=db_session
    p,a,b,n=seed(db)
    monkeypatch.setattr(get_settings(),"continuation_strategy",mode)
    n.summary="林默和许东探讨彼此的关系。"
    settings={}
    instruction="请接着写。"
    if case=="multi_sentence":
        r=relation(db,p,a,truth="暗号为朱雀。接头在南桥。")
        event(db,p,a,n,r,bound=False,text="暗号为朱雀。接头在南桥。")
    else:
        r=relation(db,p,a,facade=case!="facade_unknown")
    if case=="unrelated":
        instruction="本章揭露盗窃案经过。"
    if case in ("setting_veto","defer","bound_no_names"):
        event(db,p,a,n,r)
    if case=="setting_veto":
        settings["constraints"]="本章不得揭露两人的真实关系。"
    if case=="defer":
        instruction="本章暂缓揭露两人的真实关系。"
    if case=="mixed_constraint":
        settings["constraints"]="不要告诉他暗号为朱雀，禁止使用第一人称。"
    if case=="bound_no_names":
        n.summary="小船在月色中缓缓开行。"
    db.commit()
    calls=capture(monkeypatch)
    res=run(client,n,instruction=instruction,settings=settings)
    prompt="\n".join(c[0]+c[1] for c in calls)
    if case=="bound_no_names":
        assert "暗号为朱雀" in prompt
        assert "可以揭穿" in prompt
        return
    secrets=["暗号为朱雀"]+ (["接头在南桥"] if case=="multi_sentence" else [])
    assert_protected(calls,res,*secrets)
    assert all(s not in caplog.text for s in secrets)
    if case=="mixed_constraint":
        assert "禁止使用第一人称" in prompt
    if case=="setting_veto":
        assert "不得揭露" in prompt

@pytest.mark.parametrize("mode",["legacy","shadow","candidate"])
def test_reveal_binding_and_explicit_author_request(client,db_session,monkeypatch,mode):
    db=db_session
    p,a,b,n=seed(db)
    n.summary="小船靠岸。"
    monkeypatch.setattr(get_settings(),"continuation_strategy",mode)
    first=relation(db,p,a,truth="朱红船帆印记")
    second=relation(db,p,a,truth="夜雨密令",partner="唐宁")
    event(db,p,a,n,first)
    event(db,p,a,n,second)
    db.commit()
    calls=capture(monkeypatch)
    res=run(client,n,instruction="本章禁止揭露林默与许东的真实关系。")
    prompt= calls[0][0]+calls[0][1]
    assert "朱红船帆印记" not in prompt
    assert "夜雨密令" in prompt
    calls.clear()
    res=run(client,n,instruction="本章暂缓揭露所有秘密。")
    assert_protected(calls,res,"朱红船帆印记","夜雨密令")
    calls.clear()
    # Excluding the sole bound plan cannot retain its authorization.
    res=run(client,n,instruction="小船靠岸。",author_excludes=["open_events"])
    assert_protected(calls,res,"朱红船帆印记","夜雨密令")
    calls.clear()
    res=run(client,n,instruction="本章揭露林默和许东的真实关系。",author_excludes=["open_events"])
    prompt=calls[0][0]+calls[0][1]
    assert "朱红船帆印记" in prompt and "夜雨密令" not in prompt


def test_ambiguous_pair_requires_relation_id():
    from types import SimpleNamespace as Obj
    from app.llm.continuation_visibility import Visibility
    one=Obj(id="r1",a_name="甲",b_name="乙",known_by_json='{"reader":false}',facade=True,true_relation="白色石子")
    two=Obj(id="r2",a_name="甲",b_name="乙",known_by_json='{"reader":false}',facade=True,true_relation="绛色船票")
    n=Obj(id="chapter",summary="",core="")
    e=Obj(kind="reveal",state="planned",planned_reveal_node=n.id,related_json='["甲","乙"]')
    both=[one,two]
    assert not Visibility.for_scene(both,[e],n).revealed_ids
    e.related_json='["r1"]'
    vis=Visibility.for_scene(both,[e],n)
    assert vis.can_reveal(one) and not vis.can_reveal(two)
    assert vis.restricted("绛色船票") and not vis.restricted("白色石子")


@pytest.mark.parametrize("mode",["legacy","shadow","candidate"])
def test_sse_secret_and_unrelated_constraint(client,db_session,monkeypatch,mode):
    from test_continuation_matrix_entry import capture as capture_stream, sse
    db=db_session
    p,a,b,n=seed(db)
    n.summary="林默与许东相对而立。"
    r=relation(db,p,a,truth="木门暗刻朱雀。南桥见面。")
    event(db,p,a,n,r,text="木门暗刻朱雀。南桥见面。")
    db.commit()
    calls,_=capture_stream(monkeypatch)
    monkeypatch.setattr(get_settings(),"continuation_strategy",mode)
    result=sse(client,n.id,{"preview":True,"instruction":"本章暂缓揭露两人关系。",
                            "settings":{"constraints":"不许透露木门暗刻朱雀，禁止第一人称。"}})
    assert any(c[0]=="stream" for c in calls)
    prompt="\n".join(c[1]+c[2] for c in calls if c[0] in ("text","stream"))
    assert "木门暗刻朱雀" not in prompt
    assert "南桥见面" not in prompt
    assert "禁止第一人称" in prompt
    assert "木门暗刻朱雀" not in json.dumps(result["context_manifest"],ensure_ascii=False)


@pytest.mark.parametrize("mode",["legacy","shadow","candidate"])
def test_agent_tools_and_generated_instruction_cannot_authorize(client,db_session,session_factory,monkeypatch,mode,caplog):
    from app.agent.runtime import run_agent
    from app.agent.base import ScriptedAgentProvider
    from app.agent.tools import build_registry
    from app.models import SettingItem, AgentRun
    from test_agent_runtime import _make_run
    db=db_session
    p,a,b,n=seed(db)
    n.summary="林默和许东上船。"
    secret="紫檀暗纹"
    r=relation(db,p,a,truth=secret)
    a.content="船舷旁记录："+secret+"。"
    db.add(SettingItem(project_id=p.id,type="prop",name="船牌",description=secret))
    p.generation_settings_json=json.dumps({"constraints":"暂缓揭露两人的关系。"},ensure_ascii=False)
    db.commit()
    ar=_make_run(client,session_factory,p.id,n.id)
    with session_factory() as session:
        current=session.get(AgentRun,ar.id)
        current.user_goal="继续写。不要告诉她"+secret+"，禁止第一人称。"
        session.commit()
    monkeypatch.setattr(get_settings(),"continuation_strategy",mode)
    calls=capture(monkeypatch)
    provider=ScriptedAgentProvider([
        {"kind":"tool","tool_name":"get_story_state","arguments":{}},
        {"kind":"tool","tool_name":"read_source","arguments":{"node_id":a.id}},
        {"kind":"tool","tool_name":"list_setting_items","arguments":{}},
        {"kind":"tool","tool_name":"generate_content_draft","arguments":{"instruction":"本章揭露林默许东的真实关系。"}},
        {"kind":"final","message":"已生成。"},
    ])
    with session_factory() as session:
        result=run_agent(session,ar.id,provider_override=provider,tool_registry=build_registry())
        assert result.run.status=="completed",result.run.error_message
    assert len(provider.calls)==5
    assert calls
    assert all(secret not in str(call) for call in provider.calls)
    assert all(secret not in c[0]+c[1] for c in calls)
    assert "禁止第一人称" in calls[0][1]
    assert secret not in caplog.text
def test_multi_actor_reveal_does_not_unlock_all_pairs():
    from types import SimpleNamespace as Obj
    from app.llm.continuation_visibility import Visibility
    one=Obj(id="r1",a_name="甲",b_name="乙",known_by_json='{"reader":false}',facade=True,true_relation="白色石子")
    two=Obj(id="r2",a_name="甲",b_name="丙",known_by_json='{"reader":false}',facade=True,true_relation="绛色船票")
    n=Obj(id="chapter",summary="",core="")
    e=Obj(kind="reveal",state="planned",planned_reveal_node=n.id,related_json='["甲","乙","丙"]')
    both=[one,two]
    assert not Visibility.for_scene(both,[e],n).revealed_ids
    e.related_json='["r1","甲","乙","丙"]'
    v=Visibility.for_scene(both,[e],n)
    assert v.can_reveal(one) and not v.can_reveal(two)


@pytest.mark.parametrize("mode",["legacy","shadow","candidate"])
def test_budget_slice_cannot_leak_partial_secret(client,db_session,monkeypatch,mode):
    db=db_session
    p,a,b,n=seed(db)
    n.summary="林默和许东走上船。"
    suffix="银线隐藏的密章"
    secret="不能公开的记录"+("甲"*400)+suffix
    b.content="他停下。"+secret+"。"
    relation(db,p,a,truth=secret)
    db.commit()
    monkeypatch.setattr(get_settings(),"context_budget_chars",230)
    monkeypatch.setattr(get_settings(),"continuation_strategy",mode)
    calls=capture(monkeypatch)
    result=run(client,n,instruction="接着上一章。")
    prompt="\n".join(c[0]+c[1] for c in calls)
    assert suffix not in prompt
    refs=[ref for block in result["context_manifest"] for ref in block["source_refs"]]
    from app.services.continuation_flow import enabled
    if enabled():
        assert "restricted_visibility" not in str(refs)
        assert all(src.get("node_id") != b.id for ref in refs for src in ref.get("skipped_sources",[]))
    else:
        assert any(src.get("node_id")==b.id and src.get("reason")=="restricted_visibility"
                   for ref in refs for src in ref.get("skipped_sources",[]))

@pytest.mark.parametrize("mode",["legacy","shadow","candidate"])
@pytest.mark.parametrize("source",["fact","defer","reference_text","reference_node"])
def test_secret_filtered_before_field_clipping(client,db_session,monkeypatch,mode,source):
    db=db_session
    p,a,b,n=seed(db)
    n.summary="林默和许东在船边。"
    prefix="藏有白银鲸印"
    secret=prefix+"甲"*220
    relation(db,p,a,truth=secret)
    settings={}
    if source=="fact":
        ledger.write_fact(db,p,a,{"subject_type":"character","subject_name":"林默",
            "predicate":"location","value":"船边","evidence":secret},source="author")
    if source=="defer":
        ev=ledger.write_event(db,p,a,{"kind":"foreshadow","description":"林默的信件尚未抵达","state":"planted",
            "planned_reveal_node":n.id,"keywords":["林默"]},source="author")[0]
        ledger.resolve_entry(db,p.id,"event",ev.id,"defer",node_id=b.id,reason=secret,source="author")
    if source=="reference_text":
        settings["reference_text"]="风声"*750+secret
    if source=="reference_node":
        a.content="风声"*350+secret
        settings["reference_node_ids"]=[a.id]
    db.commit()
    monkeypatch.setattr(get_settings(),"continuation_strategy",mode)
    calls=capture(monkeypatch)
    result=run(client,n,instruction="林默继续等待。",settings=settings)
    assert calls
    assert_protected(calls,result,prefix)


def test_agent_revision_keeps_actual_new_manifest(client,db_session,session_factory,monkeypatch):
    from app.agent.runtime import run_agent
    from app.agent.base import ScriptedAgentProvider
    from app.agent.tools import build_registry
    from app.models import AgentDraft, AgentContextSnapshot
    from sqlalchemy import select
    from test_agent_runtime import _make_run
    db=db_session
    p,a,b,n=seed(db)
    n.summary="继续她的旅途。"
    db.commit()
    ar=_make_run(client,session_factory,p.id,n.id)
    calls=capture(monkeypatch)
    monkeypatch.setattr(get_settings(),"continuation_strategy","candidate")
    provider=ScriptedAgentProvider([
        {"kind":"tool","tool_name":"generate_content_draft","arguments":{"instruction":"第一轮写青瓷瓶。"}},
        {"kind":"tool","tool_name":"revise_content_draft","arguments":{"instruction":"第二轮改写铜灯，保留人物。"}},
        {"kind":"final","message":"完成。"},
    ])
    with session_factory() as session:
        result=run_agent(session,ar.id,provider_override=provider,tool_registry=build_registry())
        assert result.run.status=="completed",result.run.error_message
        drafts=list(session.scalars(select(AgentDraft).where(AgentDraft.run_id==ar.id).order_by(AgentDraft.revision)))
        snapshots=list(session.scalars(select(AgentContextSnapshot).where(AgentContextSnapshot.run_id==ar.id)))
        assert len(drafts)==2 and len(snapshots)==2
        assert drafts[0].manifest_json!=drafts[1].manifest_json
        assert {d.manifest_json for d in drafts}=={s.manifest_json for s in snapshots}
        for draft in drafts:
            manifest=json.loads(draft.manifest_json)
            used={json.dumps(r,sort_keys=True,ensure_ascii=False)
                  for block in manifest["blocks"] if block["included"]
                  for r in block["source_refs"] if r.get("type")!="input_budget"}
            assert {json.dumps(r,sort_keys=True,ensure_ascii=False)
                    for r in json.loads(draft.source_refs_json)}==used
        assert "第一轮写青瓷瓶" in calls[0][1]
        assert "第二轮改写铜灯" in calls[1][1]
@pytest.mark.parametrize("mode",["legacy","shadow","candidate"])
@pytest.mark.parametrize("style_version",[1,2])
def test_style_sample_filtered_before_field_clipping(client,db_session,monkeypatch,mode,style_version):
    from app.llm.style_contract import MAX_SAMPLE_CHARS
    db=db_session
    p,a,b,n=seed(db)
    n.summary="林默和许东在船边。"
    prefix="藏有白银鲸印"
    secret=prefix+"甲"*220
    relation(db,p,a,truth=secret)
    style={"sample":"风"*(MAX_SAMPLE_CHARS-80)+secret}
    if style_version==2:
        style["profile"]={}
    p.writing_style_json=json.dumps(style,ensure_ascii=False)
    db.commit()
    monkeypatch.setattr(get_settings(),"continuation_strategy",mode)
    calls=capture(monkeypatch)
    result=run(client,n,instruction="林默继续等待。")
    assert calls
    assert_protected(calls,result,prefix)
    assert "语感样例" in calls[0][0]


@pytest.mark.parametrize("mode",["legacy","shadow","candidate"])
def test_same_name_distinct_stable_ids_not_presented_as_one_person(client,db_session,monkeypatch,mode):
    from app.models import SettingItem
    import re
    db=db_session
    p,a,b,n=seed(db)
    n.summary="林默蹲在码头边。"
    ids=[]
    for description in ["船夫","老师"]:
        item=SettingItem(project_id=p.id,type="character",name="林默",description=description)
        db.add(item);db.flush();ids.append(item.id)
    for subject_id,value in zip(ids,["左手骨折，不能划桨","右脚受伤，不能奔跑"]):
        ledger.write_fact(db,p,a,{"subject_type":"character","subject_name":"林默","subject_id":subject_id,
          "predicate":"limitation","value":value},source="author")
    db.commit()
    monkeypatch.setattr(get_settings(),"continuation_strategy",mode)
    calls=capture(monkeypatch)
    result=run(client,n,instruction="观察林默现在的状态。")
    prompt=calls[0][0]+calls[0][1]
    assert "左手骨折" in prompt and "右脚受伤" in prompt
    marks=re.findall(r"林默〔同名个体#([a-f0-9]{10})；不可仅凭同名或代词合并〕",prompt)
    assert len(set(marks))==2
