"""Synthetic author journeys. Natural inputs and independent observation keys stay separate."""
import hashlib
import json
import os
import pytest
from app.config import get_settings
from app.llm.base import LLMResult
from app.llm.providers import FakeProvider
from test_remediation_selection import chain

def return_home(who, town, change):
    street = "檐下的雨越落越密，街坊把晾着的布收回屋里。"
    trip = "她提起帆布包，收音机正播着天气预报。"
    anchor = f"{who}的故乡在{town}。"
    vow = f"{who}把车票撕成两半，答应母亲，此生不再踏进{town}。"
    lift = f"母亲给{who}写信，明确解除了不再踏进{town}的约定。"
    rumor = f"邻居猜测母亲或许解除了{who}不再踏进{town}的约定。"
    texts = [street*45+anchor, street*30+vow, *[trip*20 for _ in range(5)],
             (lift if change=="release" else rumor if change=="rumor" else trip),
             *[trip*20 for _ in range(3)], f"{who}买了明早的车票。"]
    if change=="business":
        texts[0]=street*45+f"{who}在{town}出差。"
    req = "她上了车。" if change=="ambiguous" else f"{who}踏上返乡的路。"
    return texts,req

def expected(who,town,change):
    return (f"{who}把车票撕成两半，答应母亲，此生不再踏进{town}。",
            f"母亲给{who}写信，明确解除了不再踏进{town}的约定。")

@pytest.mark.parametrize("who,town,change,budget",[
    ("岳舒","岫河埠","none",360),("简珂","望泉乡","release",330),("岳舒","岫河埠","rumor",360),
    ("简珂","望泉乡","business",360),("岳舒","岫河埠","ambiguous",360),
    ("简珂","望泉乡","none",0),("简珂","望泉乡","release",20000),
    ("岳舒","岫河埠","none",170),("简珂","望泉乡","release",170)])
def test_w_return_home(client,db_session,monkeypatch,who,town,change,budget):
    texts,goal=return_home(who,town,change)
    vow,lift=expected(who,town,change)
    settings=get_settings()
    enhanced=os.environ.get("SW_HISTORY_BASELINE")!="1"
    if enhanced or hasattr(settings,"continuation_checks"):
        monkeypatch.setattr(settings,"continuation_checks",enhanced)
    monkeypatch.setattr(settings,"continuation_strategy","candidate")
    monkeypatch.setattr(settings,"context_budget_chars",budget)
    p,path=chain(db_session,texts,goal)
    calls=[]
    def write(self,**kw):
        calls.append((str(kw["system"]),str(kw["user"])))
        return LLMResult(text="她合上车窗，车身缓缓晃了一下。",model=self.model)
    monkeypatch.setattr(FakeProvider,"generate_text",write)
    response=client.post(f"/api/v1/nodes/{path[-1].id}/content:generate",json={"instruction":"展开这一幕。","preview":True})
    assert response.status_code==200,response.text
    w=calls[0][1]
    blocks=response.json()["context_manifest"]
    ranges=[]
    for b in blocks:
        if b.get("dropped"):continue
        for r in b.get("source_refs",[]):
            if r.get("source_kind")!="node" or not isinstance(r.get("start"),int):continue
            for i,n in enumerate(path[:-1]):
                if n.id!=r.get("node_id"):continue
                assert str(n.content_generation)==str(r["revision"])
                snippet=n.content[r["start"]:r["end"]]
                assert snippet and snippet in w
                ranges.append((i,r["start"],r["end"],snippet))
    got=lambda needle:any(needle in snippet for _,_,_,snippet in ranges)
    print("HISTORY_W "+json.dumps(dict(change=change,chars=sum(map(len,calls[0])),cap=budget,
        vow=got(vow),release=got(lift),ranges=[(a,b,c) for a,b,c,_ in ranges],
        mode="new" if enhanced else "baseline",calls=len(calls)),ensure_ascii=False))
    # Baseline is observational; do not substitute it for the enhanced acceptance.
    if enhanced and budget and change in ("none","rumor"):
        assert got(vow)
    if enhanced and budget and change=="release":
        assert got(lift)
    if budget==0:assert not got(vow)


@pytest.mark.parametrize("stage",["prepare","rank","extend"])
def test_g03_optional_fault_writes_candidate_once_without_error_detail(client,db_session,monkeypatch,stage):
    from app.llm import continuation_checks as cc
    p,path=chain(db_session,["简意的故乡在西汀。","简意答应姑母，此生不再进西汀。","鱼市。","春潮。","行人。"],"简意返乡。")
    settings=get_settings()
    monkeypatch.setattr(settings,"continuation_strategy","candidate")
    calls=[]
    def write(self,**kw):
        calls.append((str(kw["system"]),str(kw["user"])))
        return LLMResult(text="她捻了捻船票。",model=self.model)
    monkeypatch.setattr(FakeProvider,"generate_text",write)
    url=f"/api/v1/nodes/{path[-1].id}/content:generate"
    monkeypatch.setattr(settings,"continuation_checks",False)
    before=client.post(url,json={"preview":True}); assert before.status_code==200
    baseline=calls[0];count=len(calls);calls.clear()
    def fail(*args,**kw):raise RuntimeError("synthetic-private-error-description")
    monkeypatch.setattr(cc,{"prepare":"prepare_history","rank":"select_history","extend":"allocate_evidence"}[stage],fail)
    monkeypatch.setattr(settings,"continuation_checks",True)
    after=client.post(url,json={"preview":True})
    assert after.status_code==200,after.text
    assert calls[0]==baseline and len(calls)==count
    assert "synthetic-private-error-description" not in after.text+str(calls)
    assert "candidate" in after.text

def test_real_preview_final_refs_s03_excluded_sources_never_seed_w(client,db_session,monkeypatch):
    from app.services import ledger
    settings=get_settings()
    monkeypatch.setattr(settings,"continuation_checks",True)
    monkeypatch.setattr(settings,"continuation_strategy","candidate")
    t="苏澜把燕尾纹铜镜交给姐姐保管。"
    p,path=chain(db_session,[t,"河面很静。","月落。","青云。","旗杆。"],"苏澜拿出燕尾纹铜镜。")
    ledger.write_fact(db_session,p,path[0],dict(subject_type="prop",subject_name="燕尾纹铜镜",predicate="保管",value="暂由姐姐代管",evidence=t),source="author")
    db_session.commit()
    calls=[]
    def write(self,**kw):
        calls.append((str(kw["system"]),str(kw["user"])))
        return LLMResult(text="她看了一眼木匣。",model=self.model)
    monkeypatch.setattr(FakeProvider,"generate_text",write)
    r=client.post(f"/api/v1/nodes/{path[-1].id}/content:generate",json={"preview":True,"author_excludes":["related_memory"]})
    assert r.status_code==200,r.text
    assert t not in calls[0][1]
    assert not any(ref.get("source_kind")=="node" and ref.get("node_id")==path[0].id
                   for b in r.json()["context_manifest"] if not b["dropped"] for ref in b["source_refs"])

def test_f03_exact_boundary_and_final_coverage_with_large_tail(db_session,monkeypatch):
    from test_remediation_selection import assemble
    from app.llm.context_pack import fit_context_user
    from app.llm import continuation_checks as cc
    settings=get_settings()
    monkeypatch.setattr(settings,"continuation_checks",True)
    anchor="阿楚的家乡在桑泉村。"
    promise="阿楚答应表姐，此生不再踏进桑泉村。"
    filler="树影渐渐往斜处偏，檐廊上挂着风铃。"
    p,path=chain(db_session,[anchor,promise+filler*620,"晌午。","夜市。","岸边。","阿楚准备出发。"],"阿楚踏上返乡路。")
    ctx,_=assemble(db_session,p,path,monkeypatch)
    assert ctx.checks_history is not None
    hi=next(b for b in range(1,250) if promise in ctx.rebuild_user(ctx.fit_budget(b,""),False))
    for n,want in ((0,False),(hi-1,False),(hi,True),(20000,True)):
        ctx.removable_budget=n
        prepared=fit_context_user(ctx)
        assert (promise in str(prepared))==want
        actual=[r for b in ctx.blocks if not b.dropped and b.id in ("related_memory","adjacent_chapters")
                for r in b.source_refs if r.get("node_id")==path[1].id and isinstance(r.get("start"),int)]
        assert any(r["start"]==0 and r["end"]>=len(promise) for r in actual)==want
        if not want:assert ctx.selection_diagnostics["history_coverage"]=="partial"
        if n==20000:assert ctx.selection_diagnostics["history_coverage"]=="no_identified_gap"


@pytest.mark.parametrize("case",["action-head","action-middle","action-next","reunion","reunion-resolved","possession","returned","summary-only"])
def test_historical_classes_actual_http_w_and_lineage(client,db_session,monkeypatch,case):
    from app.services import summaries
    settings=get_settings()
    monkeypatch.setattr(settings,"continuation_checks",True)
    monkeypatch.setattr(settings,"continuation_strategy","candidate")
    monkeypatch.setattr(settings,"context_budget_chars",440)
    neutral="风雨扫过石阶，木窗上贴着褪色的彩纸。"
    dates=[neutral*35 for _ in range(9)]
    requires=[];forbid=[]
    if case.startswith("action"):
        reason="因为西船闸底部淤塞，船队才请求疏通西船闸。"
        result="守闸人终于打开了西船闸，却没能放走那条旧驳船。"
        bad="修船匠终于打开了东船闸，船队顺利通过。"
        dates[1]=reason+neutral*1500;dates[2]=bad
        if case.endswith("head"):dates[1]=result+dates[1]
        elif case.endswith("middle"):dates[1]=neutral*700+reason+result+neutral*800
        else:dates[3]=result
        goal="写出疏通西船闸的原因以及西船闸的结果。";requires=[reason,result];forbid=[bad]
    elif case.startswith("reunion"):
        old="梁宣与杜洵因背叛而决裂。"
        new="街坊亲眼见到梁宣与杜洵和解。"
        dates[1]=old+neutral*20
        goal="梁宣与杜洵久别重逢。";requires=[old]
        if case.endswith("resolved"):dates[3]=new;requires.append(new)
    elif case in ("possession","returned"):
        old="宁素把镶有青石的铜骨伞交给邻人保管。"
        new="邻人把镶有青石的铜骨伞交还给宁素。"
        dates[1]=old+neutral*20;goal="宁素拿出镶有青石的铜骨伞。";requires=[old]
        if case=="returned":dates[3]=new;requires.append(new)
    else:
        s="因为西船闸积雪，继而船队延迟发航。"
        goal="疏通西船闸的原因是什么？";requires=[s]
    p,path=chain(db_session,dates,goal)
    if case=="summary-only":
        summaries.store(db_session,p,path[1],summary=s,revision_id=None);db_session.commit()
    calls=[]
    def write(self,**kw):
        calls.append(str(kw["user"]))
        return LLMResult(text="灯火透过窄窄的窗棂。",model=self.model)
    monkeypatch.setattr(FakeProvider,"generate_text",write)
    payload={"preview":True,"instruction":"写下这一幕。"}
    if case=="summary-only":payload["author_excludes"]=["adjacent_chapters","related_memory"]
    res=client.post(f"/api/v1/nodes/{path[-1].id}/content:generate",json=payload)
    assert res.status_code==200,res.text
    refs=[]
    for b in res.json()["context_manifest"]:
        if b["dropped"]:continue
        for r in b.get("source_refs",[]):
            if r.get("source_kind") not in ("node","summary") or "start" not in r:continue
            ref_n=next(n for n in path if n.id==r["node_id"])
            src=s if case=="summary-only" and r["source_kind"]=="summary" else ref_n.content
            piece=src[r["start"]:r["end"]]
            assert piece in calls[0] and str(r["revision"])==str(ref_n.content_generation)
            refs.append(piece)
    assert all(any(required in txt for txt in refs) for required in requires), (case,requires,refs)
    # A different actor/object is not the answer. Neutral older lexical
    # context may include a word, but not this unrelated full opposite result.
    assert all(all(bad not in txt for txt in refs) for bad in forbid),(case,refs)
    print("HISTORY_CASE "+json.dumps({"case":case,"covered":len(requires),"forbidden":len(forbid),"calls":len(calls)},ensure_ascii=False))
