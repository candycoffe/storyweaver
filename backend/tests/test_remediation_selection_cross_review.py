"""Independent synthetic cross-review of required-source and source-range fixes."""
import pytest

from app.config import get_settings
from app.errors import AppError
from app.llm.base import LLMResult
from app.llm.providers import FakeProvider
from app.llm.continuation_required import RequiredSource,parse_required_sources
from app.llm.context_pack import fit_context_user
from test_remediation_selection import chain, assemble


@pytest.mark.parametrize("mode",["legacy","shadow","candidate"])
@pytest.mark.parametrize("instruction,expected",[
    ("不用逐字引用第1章「虚构锚点」的原话。",200),
    ("必须逐字引用第1章「风停了。虚构锚点。」的原话。",422),
    ("请引用第1章「虚构锚点」原文。找不到就停止。",422),
    ("必须引用原文。",422),
    ("必须引用第1章「铜印」原话和第2章「银锁」原话。",200),
])
def test_required_literal_command_real_http(client,db_session,monkeypatch,mode,instruction,expected):
    p,path=chain(db_session,["风停了。铜印落在窗边。","银锁变冷。"],"她再次回想前情。")
    monkeypatch.setattr(get_settings(),"continuation_strategy",mode)
    calls=[]
    def writer(self,**kw):
        calls.append(kw)
        return LLMResult(text="她走向窗边。",model=self.model)
    monkeypatch.setattr(FakeProvider,"generate_text",writer)
    res=client.post(f"/api/v1/nodes/{path[-1].id}/content:generate",json={"preview":True,"instruction":instruction})
    assert res.status_code==expected,res.text
    if expected==422:
        assert not calls
    else:
        assert calls
        if "银锁" in instruction:
            prompt=calls[0]["user"]
            assert "铜印落在窗边。" in prompt and "银锁变冷。" in prompt
            blocks=res.json()["context_manifest"]
            required=next(b for b in blocks if b["id"]=="required_originals")
            assert {r["node_id"] for r in required["source_refs"]}=={path[0].id,path[1].id}


@pytest.mark.parametrize("mode",["legacy","shadow","candidate"])
def test_required_originals_exclusion_cannot_use_instruction_as_evidence(db_session,monkeypatch,mode):
    p,path=chain(db_session,["唯独白磁石印"],"回想旧事。")
    with pytest.raises(AppError) as ex:
        assemble(db_session,p,path,monkeypatch,mode=mode,cap=0,
                 instruction="必须逐字引用第一章「唯独白磁石印」的原话",excludes=["required_originals"])
    assert ex.value.status_code==422


@pytest.mark.parametrize("mode",["legacy","shadow","candidate"])
@pytest.mark.parametrize("pin,cap",[(False,20000),(True,0),(True,20000)])
def test_fixed_and_optional_same_source_never_overlap(db_session,monkeypatch,mode,pin,cap):
    source="窗边有青瓷瓶。瓶底嵌两枚紫铜花钿。"
    p,path=chain(db_session,[source,"黄昏时大雨。","她转身进城。"],"想起青瓷瓶。")
    ctx,text=assemble(db_session,p,path,monkeypatch,mode=mode,cap=cap,
        pins=[path[0].id] if pin else [],instruction="必须逐字引用第一章「青瓷瓶」的原话。")
    assert text.count("窗边有青瓷瓶。")==1
    refs=[r for b in ctx.blocks if not b.dropped for r in b.source_refs if r.get("node_id")==path[0].id and "start" in r and r.get("source_kind")!="summary"]
    ranges=sorted((r["start"],r["end"]) for r in refs)
    assert ranges and all(left[1]<=right[0] for left,right in zip(ranges,ranges[1:]))
    assert all(source[start:end] in text for start,end in ranges)
    if pin:
        assert source in text and ranges==[(0,len(source))]


@pytest.mark.parametrize("mode",["legacy","shadow","candidate"])
def test_required_literal_survives_truncated_retry(client,db_session,monkeypatch,mode):
    sentence="铜印落在窗边，字面写着明日归还。"
    p,path=chain(db_session,[sentence,"海水涨潮。"*2000],"续写。")
    monkeypatch.setattr(get_settings(),"continuation_strategy",mode)
    monkeypatch.setattr(get_settings(),"max_output_tokens",100)
    calls=[]
    def writer(self,**kw):
        calls.append(kw)
        if len(calls)==1:
            raise AppError(502,"LLM_TRUNCATED","合成截断",True)
        return LLMResult(text="她走向窗边。",model=self.model)
    monkeypatch.setattr(FakeProvider,"generate_text",writer)
    res=client.post(f"/api/v1/nodes/{path[-1].id}/content:generate",json={"preview":True,
                 "instruction":"必须逐字引用第一章「铜印」的原话。"})
    assert res.status_code==200,res.text
    assert len(calls)==2
    assert all(sentence in c["user"] for c in calls)
    assert "下次" not in calls[0]["user"]
    assert "上次输出被截断" in calls[1]["user"]
    assert calls[1]["max_tokens"]>calls[0]["max_tokens"]
    required=next(b for b in res.json()["context_manifest"] if b["id"]=="required_originals")
    assert not required["dropped"]
    ref=required["source_refs"][0]
    assert ref["node_id"]==path[0].id and sentence[ref["start"]:ref["end"]]==sentence

@pytest.mark.parametrize("mode",["legacy","shadow","candidate"])
def test_excluded_explicit_heading_does_not_fallback_to_other_ordinal(db_session,monkeypatch,mode):
    p,path=chain(db_session,["唯一印章。","灯火。","月光。","风吹。","唯一印章。"],"继续。")
    names=["第5章","第6章","第7章","第8章","第9章"]
    for node,title in zip(path,names):
        node.title=title
    db_session.commit()
    with pytest.raises(AppError) as ex:
        assemble(db_session,p,path,monkeypatch,mode=mode,excludes=[path[0].id],
                 instruction="必须逐字引用第5章「唯一印章」原话。")
    assert ex.value.status_code==422


def test_chapter_number_inside_quotation_is_not_a_bind_command():
    assert parse_required_sources("必须引用第一章「这是第九章的碑文」以及「另一句」的原文。")==(
        RequiredSource(1,"这是第九章的碑文"),RequiredSource(1,"另一句")
    )