"""Independent synthetic grammar cases for scoped mandatory originals.
All quotations and fixtures are invented, with no held-out data.
"""
import hashlib
import pytest

from app.config import get_settings
from app.errors import AppError
from app.llm.base import LLMResult
from app.llm.continuation_required import RequiredSource, parse_required_sources
from app.llm.providers import FakeProvider
from test_remediation_selection import chain


@pytest.mark.parametrize("instruction,expected",[
    ("必须逐字引用前文原话「等第十章开门。」以及第二章原话「最后一辆车赶上了。」",
     [(None,"等第十章开门。"),(2,"最后一辆车赶上了。")]),
    ("必须引用「甲」原话以及第二章「乙」原话和第三章「丙」原话",[(None,"甲"),(2,"乙"),(3,"丙")]),
    ("必须逐字引用第二章的原文「甲」以及「乙」原话",[(2,"甲"),(2,"乙")]),
    ("必须逐字引用第二章的原文「甲」，以及「乙」",[(2,"甲"),(2,"乙")]),
    ("必须引用第二章的原话「甲」以及前文中的原话「乙」",[(2,"甲"),(None,"乙")]),
    ("必须引用第一章「甲」以及不限章节的原文「乙」",[(1,"甲"),(None,"乙")]),
    ("必须引用第一章「甲」原文，和第二章原文",[(1,"甲"),(2,None)]),
    ("必须逐字引用前文原话「甲」，以及第二章「乙」原话，和「丙」",[(None,"甲"),(2,"乙"),(2,"丙")]),
    ("必须逐字引用「甲」的第二章原话",[(2,"甲")]),
    ("不用逐字引用第一章「甲」原话。必须引用第二章「乙」原话",[(2,"乙")]),
    ("必须逐字引用第一章原话「甲」以及第二章原文",[(1,"甲"),(2,None)]),
    ("必须逐字引用第一章原文以及第二章原话「乙」",[(1,None),(2,"乙")]),
    ("必须引用第一章「甲」原话但不要引用第二章原话「乙」",[(1,"甲")]),
    ("不必引用第一章「甲」原话但必须引用第二章原话「乙」",[(2,"乙")]),
    ("请引用前文原话「甲」以及第二章原话「乙」。找不到就停止。",[(None,"甲"),(2,"乙")]),

    ("必须逐字引用前文原话「他说『第十章再见』，就走了。」以及第二章原话「乙」",
     [(None,"他说『第十章再见』，就走了。"),(2,"乙")]),
])
def test_required_literal_scope_is_directional(instruction,expected):
    assert parse_required_sources(instruction)==tuple(RequiredSource(*x) for x in expected)


@pytest.mark.parametrize("instruction",[
    "必须引用第一章和第二章原话「甲」",
    "必须引用前文原话「甲」以及「乙」的第二章原话",
    "必须引用第一章的原话「甲」的第二章原文",
])
def test_ambiguous_chapter_scope_requires_clarification(instruction):
    with pytest.raises(AppError) as exc:
        parse_required_sources(instruction)
    assert exc.value.status_code==422
    assert exc.value.code=="CONTEXT_REQUIRED_SOURCE_UNRESOLVED"


@pytest.mark.parametrize("mode",["legacy","shadow","candidate"])
@pytest.mark.parametrize("variant",["mixed","reset","inherited","wrong_scope","absent","exclude"])
def test_multiple_required_quotes_use_authorized_actual_sources(client,db_session,monkeypatch,mode,variant):
    # The first quoted sentence mentions a chapter number within the story.
    # The latter is explicitly from another chapter. Marker suffixes allow
    # source checks to distinguish actual original text from the author prompt.
    bodies=["阿岸说：等第十章开门。","守车人说：最后一辆车赶上了。余票还有两张。","值班人独自等候。"]
    p,path=chain(db_session,bodies,"接着写下去。")
    first,second="等第十章开门。","最后一辆车赶上了。"
    query={
        "mixed":f"必须逐字引用前文原话「{first}」以及第二章原话「{second}」",
        "reset":f"必须逐字引用第二章原话「{second}」以及前文中的原话「{first}」",
        "inherited":f"必须逐字引用第二章原话「{second}」，以及「余票还有两张。」",
        "wrong_scope":f"必须逐字引用第二章原话「{first}」以及前文原话「{second}」",
        "absent":f"必须逐字引用前文原话「无此标记的原句」以及第二章原话「{second}」",
        "exclude":f"必须逐字引用前文原话「{first}」以及第二章原话「{second}」",
    }[variant]
    monkeypatch.setattr(get_settings(),"continuation_strategy",mode)
    calls=[]
    def writer(self,**kw):
        calls.append(kw)
        return LLMResult(text="故事继续。",model=self.model)
    monkeypatch.setattr(FakeProvider,"generate_text",writer)
    payload={"preview":True,"instruction":query}
    if variant=="exclude":payload["author_excludes"]=[path[0].id]
    res=client.post(f"/api/v1/nodes/{path[-1].id}/content:generate",json=payload)
    if variant in {"wrong_scope","absent","exclude"}:
        assert res.status_code==422 and not calls,res.text
        assert "CONTEXT_REQUIRED_SOURCE_MISSING" in res.text
        return
    assert res.status_code==200,res.text
    assert len(calls)==1
    text=calls[0]["system"]+calls[0]["user"]
    required=next(b for b in res.json()["context_manifest"] if b["id"]=="required_originals")
    assert not required["dropped"]
    refs=required["source_refs"]
    expected={path[1].id} if variant=="inherited" else {path[0].id,path[1].id}
    assert {r["node_id"] for r in refs}==expected
    required_sources=[(r["node_id"],byid_content) for r,byid_content in
                      ((r,next(n.content for n in path if n.id==r["node_id"])[r["start"]:r["end"]]) for r in refs)]
    assert any(path[1].id==node_id and second in source for node_id,source in required_sources)
    if variant=="inherited":
        assert any(path[1].id==node_id and "余票还有两张。" in source for node_id,source in required_sources)
    else:
        assert any(path[0].id==node_id and first in source for node_id,source in required_sources)

    byid={n.id:n for n in path}
    for ref in refs:
        n=byid[ref["node_id"]]
        assert ref["revision"]==str(n.content_generation)
        assert ref["content_hash"]==hashlib.sha256(n.content.encode()).hexdigest()
        source=n.content[ref["start"]:ref["end"]]
        assert source
        # Exact range from original, not just presence of quotation in request.
        assert source in text
        if variant=="inherited":
            assert second in text
            assert "余票还有两张。" in text
        else:
            assert bodies[0] in text and bodies[1].split("余票")[0] in text
