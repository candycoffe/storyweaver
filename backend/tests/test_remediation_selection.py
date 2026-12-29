"""Permanent regression for the independent continuation retrieval findings."""
import pytest
from app.config import get_settings
from app.errors import AppError
from app.llm.context_pack import build_content_context, fit_context_user
from app.llm.continuation_selection import Passage, select_continuation
from app.llm.providers import FakeProvider
from app.llm.base import LLMResult
from app.models import Project, Node
from app.routers.tree import _content_policy
from app.schemas import ContentGenerateRequest, GenerationSettings
from app.services import ledger

def chain(session, texts, plan):
    p=Project(title="合成复验")
    session.add(p)
    session.flush()
    path=[]
    for i,t in enumerate([*texts,""],1):
        n=Node(project_id=p.id,parent_id=path[-1].id if path else None,
               title=f"第{i}章",summary=plan if i==len(texts)+1 else "时光流转",content=t)
        session.add(n); session.flush()
        if path: path[-1].selected_child_id=n.id
        path.append(n)
    session.commit()
    return p,path

def assemble(session,p,path,monkeypatch,*,mode="candidate",instruction="续写",pins=(),excludes=(),cap=None):
    monkeypatch.setattr(get_settings(),"continuation_strategy",mode)
    req=ContentGenerateRequest(instruction=instruction,preview=True,author_excludes=list(excludes))
    policy=_content_policy(p,path[-1],path,req)
    policy.author_pins=list(pins)
    ctx=build_content_context(session=session,project=p,node=path[-1],active_path=path,
         mode="generate",instruction=instruction,policy=policy,budget_chars=cap)
    return ctx,ctx.system+str(fit_context_user(ctx))

@pytest.mark.parametrize("pins,cap",[("none",None),("fact",0)])
def test_r04_key_limitation_in_unnamed_continuation(db_session,monkeypatch,pins,cap):
    p,path=chain(db_session,["岸边。","辛禾独自走进车站，伸手去拉门。"],"她拎起地上的包，走向候车室。")
    row=ledger.write_fact(db_session,p,path[0],dict(subject_type="character",subject_name="辛禾",predicate="limitation",value="左腕骨折，不能提重物"),source="author")[0]
    db_session.commit()
    ctx,text=assemble(db_session,p,path,monkeypatch,pins=[row.id] if pins=="fact" else [],cap=cap)
    assert "左腕骨折，不能提重物" in text
    assert any(r.get("id")==row.id for b in ctx.blocks if not b.dropped for r in b.source_refs)

def test_r04_retrieve_separated_action_result():
    text="他接过雁纹漆匣，打算开锁。"+"纸窗映着灰白的天光。"*156+"他终于打开了锁，里面是失踪人的牙印。"+"后来喇叭响了。"*300
    result=select_continuation(passages=[Passage("a","旧事",text,0,source_length=len(text)),Passage("b","最新","丙离开。",1,source_length=4,continuity=True)],
           hints="继续「雁纹漆匣」的后续，须承接开锁结果。",budget=1800)
    assert "打算开锁" in result.adjacent
    assert "失踪人的牙印" in result.adjacent
    assert len([r for r in result.adjacent_refs if r["node_id"]=="a"])>=2

@pytest.mark.parametrize("mode",["legacy","shadow","candidate"])
def test_c05_explicit_missing_quotation_never_calls_writer(client,db_session,monkeypatch,mode):
    p,path=chain(db_session,["薄雾。","灰烬。","深夜。","小路。","水声。"],"她要上船。")
    monkeypatch.setattr(get_settings(),"continuation_strategy",mode)
    calls=[]
    def write(self,**kw):
        calls.append(kw)
        return LLMResult(text="风停了。",model=self.model)
    monkeypatch.setattr(FakeProvider,"generate_text",write)
    response=client.post(f"/api/v1/nodes/{path[-1].id}/content:generate",json={
         "instruction":"必须逐字引用第1章「碧云堂」的原话，找不到就停止。","preview":True})
    assert response.status_code==422,response.text
    assert calls==[]

def test_c04_excluded_adjacent_retains_traceable_distant_source(db_session,monkeypatch):
    p,path=chain(db_session,["海蓝表盘下有一行小字。","甲留在渡口。","乙还在生火。","今夜赤色大风。"],"看向「海蓝表盘」")
    ctx,text=assemble(db_session,p,path,monkeypatch,excludes=["adjacent_chapters"])
    assert "下有一行小字" in text and "赤色大风" not in text
    refs=[r for b in ctx.blocks if not b.dropped for r in b.source_refs if r.get("node_id")==path[0].id and "start" in r]
    assert any(path[0].content[r["start"]:r["end"]] in text for r in refs)
    assert ctx.block("related_memory") is not None and not ctx.block("related_memory").dropped

def test_i02_selection_type_error_uses_safe_fallback(db_session,monkeypatch):
    p,path=chain(db_session,["潮水退去。"],"继续")
    from app.llm import continuation_fit
    def fail(**kwargs): raise TypeError("synthetic selector failure")
    monkeypatch.setattr(continuation_fit,"select_continuation",fail)
    ctx,text=assemble(db_session,p,path,monkeypatch)
    assert ctx.strategy=="legacy" and ctx.selection_diagnostics["fallback"]=="TypeError"


def test_c05_positive_quote_and_exclusion(db_session,monkeypatch):
    p,path=chain(db_session,["灯影照着青铜怀表，背面刻着山雨将至。","船离岸了。","暮色。","城门关闭。"],"回想旧物。")
    for mode in ("legacy","shadow","candidate"):
        ctx,text=assemble(db_session,p,path,monkeypatch,mode=mode,
            instruction="必须逐字引用第一章「青铜怀表」的原话。",cap=0)
        assert path[0].content in text
        refs=ctx.block("required_originals").source_refs
        assert any(r["node_id"]==path[0].id and path[0].content[r["start"]:r["end"]] in text for r in refs)
        with pytest.raises(AppError) as exc:
            assemble(db_session,p,path,monkeypatch,mode=mode,
                instruction="必须逐字引用第一章「青铜怀表」的原话。",excludes=[path[0].id])
        assert exc.value.status_code==422

def test_c05_wrong_chapter_is_not_authorized_source(db_session,monkeypatch):
    p,path=chain(db_session,["风过小巷。","纸鹤翅膀沾着红色颜料。"],"重逢。")
    with pytest.raises(AppError):
        assemble(db_session,p,path,monkeypatch,instruction="务必引用第一章「纸鹤」的原文。")

def test_action_intent_without_verified_result_is_not_falsely_complete():
    text="她抱起玉壶，打算揭盖。"+"门外传来雨声。"*200+"她还没有揭开盖。"
    result=select_continuation(passages=[Passage("a","旧事",text,0,source_length=len(text))],
      hints="继续「玉壶」的情节，承接揭盖结果。",budget=1800)
    assert "action_result" in result.missing
    assert "打算揭盖" in result.adjacent

def test_invalid_source_range_not_hidden_by_fallback(db_session,monkeypatch):
    p,path=chain(db_session,["潮水退去。"],"继续")
    from app.llm import continuation_fit
    from app.llm.continuation_selection import SourceIntegrityError
    def fail(**kwargs): raise SourceIntegrityError("invalid source")
    monkeypatch.setattr(continuation_fit,"select_continuation",fail)
    with pytest.raises(AppError):
        assemble(db_session,p,path,monkeypatch)

def test_incremental_cost_exact_for_mixed_sources():
    rows=[]
    for i in range(1,32):
        body=f"第{i}章佩戴琥珀挂件。"+"夜色安静。"*100
        rows.append(Passage(str(i),f"前文{i}",body,i,source_length=len(body),continuity=i==31))
        summary=f"此处记录琥珀挂件与别人的承诺{i}。"
        rows.append(Passage(str(i),f"摘要{i}",summary,i,kind="summary",source_length=len(summary)))
    from app.llm.continuation_selection import _cost
    for budget in (0,100,340,1200,3500,12000):
        selection=select_continuation(passages=rows,hints="想起琥珀挂件与别人的承诺。",budget=budget)
        assert selection.used_chars==_cost(selection.fragments)
        assert selection.used_chars<=budget
        assert not selection.over_budget

@pytest.mark.parametrize("summaries",[False,True])
@pytest.mark.parametrize("with_ledger",[False,True])
@pytest.mark.parametrize("core",[False,True])
def test_r03_new_analogous_factorial_actual_fake(client,db_session,monkeypatch,summaries,with_ledger,core):
    # Independent synthetic book: this does not stand in for the sealed
    # original R03 corpus; it cross-checks factual/plan and retrieval semantics.
    from app.services import summaries as summary_service
    texts=["潮汐拍着船舷。"*110 for _ in range(14)]
    anchors={7:"阿玥拼完纸灯后轻声说，我也想和姐姐一起做盏灯。",
             9:"她听着风铃响，第一次觉得自己也能创造一点音乐。",
             13:"她在信上写，明日黄昏我也许会离开这里。"}
    for i,sentence in anchors.items():
        texts[i]=sentence+texts[i]
    p,path=chain(db_session,texts,"阿玥想起纸灯、姐姐与风铃，也想起明日黄昏的离开预告。")
    if core:
        path[-1].core="她珍惜创造的音乐与纸灯；离开仍是她的预告，不是已发生事实。"
    if summaries:
        for i,sentence in anchors.items():
            summary_service.store(db_session,p,path[i],summary=sentence,revision_id=None)
    if with_ledger:
        ledger.write_fact(db_session,p,path[7],dict(subject_type="character",subject_name="阿玥",predicate="愿望",value="想和姐姐做灯"),source="author")
    db_session.commit()
    monkeypatch.setattr(get_settings(),"continuation_strategy","candidate")
    calls=[]
    def write(self,**kw):
        calls.append(kw)
        return LLMResult(text="她站在灯前，望着远处的风铃。",model=self.model)
    monkeypatch.setattr(FakeProvider,"generate_text",write)
    response=client.post(f"/api/v1/nodes/{path[-1].id}/content:generate",json={
      "instruction":"核对纸灯、姐姐、风铃、创造音乐和黄昏离开的前情，再写下一场。","preview":True})
    assert response.status_code==200,response.text
    prompt=calls[0]["system"]+calls[0]["user"]
    for i,sentence in anchors.items():
        assert sentence in prompt
        assert any(r.get("node_id")==path[i].id and "start" in r and "end" in r
            for b in response.json()["context_manifest"] if not b["dropped"] for r in b["source_refs"])
    assert "明日黄昏我也许会离开" in prompt
    assert "她已经离开" not in prompt


@pytest.mark.parametrize("mode",["legacy","shadow","candidate"])
def test_required_originals_not_duplicate_or_self_authenticated(db_session,monkeypatch,mode):
    body="窗边有青瓷瓶。瓶底嵌两枚紫铜花钿。"
    p,path=chain(db_session,[body],"叙事")
    instruction="必须逐字引用第一章「窗边有青瓷瓶。」的原话。"
    # The exact quoted anchor also occurs in the author's instruction; count
    # it in source blocks, not in the full message which includes the request.
    ctx,text=assemble(db_session,p,path,monkeypatch,mode=mode,instruction=instruction)
    relevant=[b for b in ctx.blocks if not b.dropped and b.kind=="chapter_text"]
    assert sum(b.text.count("窗边有青瓷瓶。") for b in relevant)==1
    ctx,text=assemble(db_session,p,path,monkeypatch,mode=mode,instruction=instruction,pins=[path[0].id],cap=0)
    relevant=[b for b in ctx.blocks if not b.dropped and b.kind=="chapter_text"]
    assert sum(b.text.count(body) for b in relevant)==1
    assert sum(b.text.count("窗边有青瓷瓶。") for b in relevant)==1
    with pytest.raises(AppError):
        assemble(db_session,p,path,monkeypatch,mode=mode,instruction=instruction,excludes=["required_originals"],cap=0)

def test_required_source_grammar_negation_multi_sentence_and_chapters(db_session,monkeypatch):
    from app.llm.continuation_required import parse_required_sources,RequiredSource
    assert parse_required_sources("不用逐字引用第1章『不存在』原话")==()
    assert parse_required_sources("必须逐字引用前文原话「等第十章开门。」")== (RequiredSource(None,"等第十章开门。"),)
    assert parse_required_sources("必须逐字引用第一章原话「等第十章开门。」")== (RequiredSource(1,"等第十章开门。"),)
    assert parse_required_sources("必须逐字引用第1章『第一句。第二句。』原话")== (RequiredSource(1,"第一句。第二句。"),)
    assert parse_required_sources("请引用第1章『不存在』原文。找不到就停止。")== (RequiredSource(1,"不存在"),)
    assert parse_required_sources("必须引用第1章『甲』原话和第2章『乙』原话")== (RequiredSource(1,"甲"),RequiredSource(2,"乙"))
    assert parse_required_sources("必需逐字引用第一章「青瓷瓶」原话，禁止使用第一人称。")== (RequiredSource(1,"青瓷瓶"),)
    p,path=chain(db_session,["第一句。第二句。","她打开窗。"],"继续")
    ctx,text=assemble(db_session,p,path,monkeypatch,instruction="必须逐字引用第1章『第一句。第二句。』原话。")
    assert path[0].content in ctx.block("required_originals").text

def test_source_integrity_rejects_conflicting_contained_overlap_and_versions():
    from app.llm.continuation_selection import SourceIntegrityError
    full=Passage("n","源","甲甲甲甲乙乙乙乙",0,source_length=8,content_hash="x",revision="1",pinned=True)
    conflict=Passage("n","源","不同",0,start=2,source_length=8,content_hash="x",revision="1",pinned=True)
    with pytest.raises(SourceIntegrityError):
        select_continuation(passages=[full,conflict],hints="",budget=100)
    version=Passage("n","源","不同",0,start=2,source_length=8,content_hash="y",revision="1",pinned=True)
    with pytest.raises(SourceIntegrityError):
        select_continuation(passages=[full,version],hints="",budget=100)

def test_action_completion_in_same_window_and_ambiguous_next_scene():
    beginning="她抱起蓝纹壶，打算揭盖。"
    ending="她终于揭开了盖，青铜镜融化成银水。"
    hint="继续「蓝纹壶」，承接揭盖结果。"
    same=Passage("a","场",beginning+ending,0,source_length=len(beginning+ending))
    result=select_continuation(passages=[same],hints=hint,budget=1200)
    assert ending in result.adjacent and "action_result" not in result.missing
    one=Passage("a","场",beginning,0,source_length=len(beginning))
    two=Passage("b","场",ending,1,source_length=len(ending))
    result=select_continuation(passages=[one,two],hints=hint,budget=1200)
    assert ending in result.adjacent and "action_result" in result.missing
    # The source is supplied as a plausible result, not a resolved identity.
    absent=select_continuation(passages=[Passage("x","场","夜深了。",0)],hints=hint,budget=1200)
    assert "action_result" in absent.missing


def test_required_named_chapter_excluded_does_not_fall_back_to_other_ordinal(db_session,monkeypatch):
    p,path=chain(db_session,["甲留下白色印章。","路上。","车站。","晴天。","乙留下白色印章。"],"重逢")
    path[0].title="第5章"
    path[4].title="第9章"
    db_session.commit()
    with pytest.raises(AppError):
        assemble(db_session,p,path,monkeypatch,instruction="必须引用第5章「白色印章」原话。",excludes=[path[0].id])
