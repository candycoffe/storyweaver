import json
from pathlib import Path
import pytest
from app.llm.continuation_selection import Passage, select_continuation
ROOT = Path(__file__).resolve().parents[2]
DATA = json.loads((ROOT / "docs/续写上下文/验收样本.json").read_text(encoding="utf-8"))
L, W = DATA["suitcase"], DATA["window"]

def p(i,title,text,order,**kw):
    return Passage(str(i),title,text,order,source_length=len(text),content_hash=f"hash-{i}",**kw)

def check(r,budget):
    assert r.used_chars <= budget
    for f in r.fragments:
        assert f.text == f.passage.text[f.start-f.passage.start:f.end-f.passage.start]
        assert f.text in (r.summaries if f.passage.kind=="summary" else r.adjacent)

@pytest.mark.parametrize("case", L["cases"], ids=lambda c:c["id"])
def test_suitcase(case):
    rows=[]
    for i,(length,mark) in enumerate(zip(case["length"],L["marks"]),1):
        text=(L["body_start"].format(mark=mark)+L["pad"]*length)[:length]
        rows.append(p(i,f"章回{i}",text,i,continuity=i==4))
        template=L["summary_forms"][case["summary"]]
        if template: rows.append(p(i,f"章回{i}",template.format(mark=mark),i,kind="summary"))
    budget=case["optional_chars"]-case["retry_chars"]
    r=select_continuation(passages=rows,hints=L["instruction"],budget=budget)
    check(r,budget)
    for i,mark in enumerate(L["marks"],1):
        assert any(f.passage.node_id==str(i) and mark in f.text for f in r.fragments)
    assert any(f.passage.node_id=="4" and f.passage.kind=="node" and f.end==case["length"][-1] for f in r.fragments)

@pytest.mark.parametrize("case",W["cases"],ids=lambda c:c["id"])
def test_window(case):
    rows=[]
    for i in range(1,101):
        anchor=W["anchor"] if i==W["anchor_i"] else ""
        body=(anchor+W["pad"]*case["length"])[:case["length"]]
        summary=(anchor+W["summary_base"].format(i=i)+W["summary_pad"]*220)[:220]
        rows += [p(i,f"第{i}节",body,i,continuity=i==100),p(i,f"第{i}节",summary,i,kind="summary")]
    r=select_continuation(passages=rows,hints=W["instruction"],budget=20000)
    check(r,20000)
    assert any(W["anchor"].strip() in f.text for f in r.fragments)
    assert any(f.passage.node_id=="100" and f.end==case["length"] for f in r.fragments)
    assert all(f.passage.node_id in ("7","100") for f in r.fragments)
    assert sum(W["anchor"].strip() in f.text for f in r.fragments)==1

def test_r03_holdout():
    nodes=json.loads((ROOT/"backend/tests/eval/story_fixture_holdout.json").read_text(encoding="utf-8"))["nodes"]
    target=nodes[-1]
    rows=[p(n["id"],n["title"],n["content"],i,continuity=i==len(nodes)-2,navigation=" ".join(n[k] or "" for k in ("summary","event","core"))) for i,n in enumerate(nodes[:-1])]
    r=select_continuation(passages=rows,hints=" ".join(target[k] or "" for k in ("title","summary","event","core")),budget=20000)
    check(r,20000)
    assert any(f.passage.node_id=="xy-08" and "我也能够像他一样的玩积木就好了" in f.text for f in r.fragments)
    assert any(f.passage.node_id=="xy-10" and "风都能够通过摇动风铃来创造音乐" in f.text for f in r.fragments)
    assert any(f.passage.node_id=="xy-14" and "我明天正午就会死了" in f.text for f in r.fragments)

def test_r04_scattered():
    rows=[p("a","交接","他打开黄铜罗盘，找到刻着的北字。"+"草叶轻响。"*500+"黄铜罗盘交给阿朗，阿朗收好。",0),p("b","赶路","她终于跑到桥头。",1,continuity=True)]
    r=select_continuation(passages=rows,hints="回想「黄铜罗盘」如何交接",budget=1200)
    check(r,1200)
    assert "找到刻着的北字" in r.adjacent and "阿朗收好" in r.adjacent and "跑到桥头" in r.adjacent
    assert r==select_continuation(passages=rows[::-1],hints="回想「黄铜罗盘」如何交接",budget=1200)
    assert r.rounds<=2

def test_r04_weak():
    rows=[p("a","房间","她藏在阁楼里。",0),p("b","临别","她在港口挥手。",1,continuity=True)]
    r=select_continuation(passages=rows,hints="她走进那间房。",budget=10000)
    assert all(f.passage.node_id=="b" for f in r.fragments)

def test_r06_summary():
    rows=[p("a","车站","她撕掉回家的车票，留在病床前照顾弟弟。"+"天色渐暗。"*2000,0),p("a","车站","她为了照顾弟弟放弃返程。",0,kind="summary",summary_id="s"),p("b","现在","她放下书。",1,continuity=True)]
    r=select_continuation(passages=rows,hints="她想起当年放弃返程的决定",budget=400)
    check(r,400)
    assert "照顾弟弟" in r.summaries
    revised=[p("a","车站","她已经离开。",0),rows[-1]]
    r=select_continuation(passages=revised,hints="她想起当年放弃返程的决定",budget=400)
    assert "照顾弟弟" not in r.adjacent+r.summaries

def test_duplicate_and_pinned():
    rows=[p("a","车站","她为了照顾弟弟放弃返程。",0,continuity=True),p("a","车站","她为了照顾弟弟放弃返程。",0,kind="summary")]
    r=select_continuation(passages=rows,hints="放弃返程",budget=500)
    assert r.adjacent and not r.summaries
    assert not select_continuation(passages=rows,hints="放弃返程",budget=0).fragments
    assert select_continuation(passages=rows[:1],hints="",budget=0,pins=frozenset({"a"})).over_budget

def test_partial():
    row=Passage("a","title","金色钥匙已交给主人。",1,start=82,source_length=190,content_hash="v")
    r=select_continuation(passages=[row],hints="金色钥匙",budget=200)
    assert r.adjacent_refs[0]["start"]==82 and r.adjacent_refs[0]["end"]==82+len(row.text)


def test_r05_authorized_chain_plan_only_and_removed_text():
    nodes=json.loads((ROOT/"backend/tests/eval/story_fixture.json").read_text(encoding="utf-8"))["nodes"]
    by_id={n["id"]:n for n in nodes}
    chain=[]
    parent=by_id["node-29"]["parent_id"]
    while parent:
        n=by_id[parent]
        chain.append(n)
        parent=n["parent_id"]
    chain.reverse()
    rows=[p(n["id"],n["title"],n["content"],i,continuity=i==len(chain)-1,
             navigation=n["summary"] or "") for i,n in enumerate(chain)]
    r=select_continuation(passages=rows,hints="核对「钥匙」与「雨夜」",budget=5000)
    check(r,5000)
    assert any("钥匙" in f.text and f.passage.node_id in ("node-05","node-07") for f in r.fragments)
    assert any("雨夜" in f.text and f.passage.node_id in ("node-01","node-03") for f in r.fragments)
    assert all(f.passage.node_id in {n["id"] for n in chain} for f in r.fragments)
    # A plan hint cannot fabricate a factual body or recover an absent source.
    replaced=[p("a","独特铂牌","小屋里一片寂静。",0,navigation="计划交出独特铂牌"),
              p("b","下一场","黎明来临。",1,continuity=True)]
    new=select_continuation(passages=replaced,hints="查找独特铂牌",budget=500,required=("独特铂牌",))
    assert "独特铂牌" not in new.adjacent+new.summaries
    assert new.missing==("独特铂牌",)

def test_partial_overlapping_ranges():
    a=Passage("a","标题","铜灯亮了，孩子走过去。",1,start=10,source_length=100,content_hash="v",pinned=True)
    b=Passage("a","标题","孩子走过去。他拿起铜灯。",1,start=10+a.text.index("孩子"),source_length=100,content_hash="v",pinned=True)
    r=select_continuation(passages=[a,b],hints="铜灯",budget=500)
    assert r.adjacent.count("孩子走过去。")==1
    assert r.adjacent_refs[0]["end"]<=r.adjacent_refs[1]["start"]

def test_r04_reunion_alias_and_ongoing_action():
    rows=[
      p("a","旧车站","许弦（阿栩）与岚分别。岚把银色钥匙交给许弦，约好春天回来。",0),
      p("b","城里","路旁长着蓝色花。",1),
      p("c","重逢之前","她沿着旧站台跑来，手伸向车门，但门仍打不开。",2,continuity=True)]
    r=select_continuation(passages=rows,hints="阿栩在旧车站重逢",budget=700,aliases={"许弦":["阿栩"]})
    assert "约好春天回来" in r.adjacent and "门仍打不开" in r.adjacent
    assert r.rounds<=2
    check(r,700)

def test_shared_alias_is_not_unique_entity():
    rows=[p("a","北岸","两人称许弦为阿栩，许弦留下北岸地址。",0),
          p("b","南岸","两人称林栩为阿栩，林栩留下南岸地址。",1),
          p("c","过桥","风渐渐停了。",2,continuity=True)]
    r=select_continuation(passages=rows,hints="阿栩",budget=500,
                          aliases={"许弦":["阿栩"],"林栩":["阿栩"]})
    assert not {"a","b"}.intersection(f.passage.node_id for f in r.fragments) or (
        {"a","b"} <= {f.passage.node_id for f in r.fragments})
    check(r,500)

def test_unquoted_recurring_entity_is_not_global_stopword():
    facts=("藏有曲折铁丝","沾着草汁","有一张旧票","铃舌被拆下")
    rows=[p(i,"旧事"+str(i),"银杏风铃"+fact+"。"+"月色如水。"*1300,i,continuity=i==4)
          for i,fact in enumerate(facts,1)]
    r=select_continuation(passages=rows,hints="回想银杏风铃旧时留下的细节",budget=2500)
    check(r,2500)
    assert all(any(fact in f.text and f.passage.node_id==str(i) for f in r.fragments)
               for i,fact in enumerate(facts,1))

def test_pack_does_not_add_ref_free_part_twice():
    from app.llm.continuation_fit import pack, Part
    from app.llm.context_manifest import ContextBlock
    part1=Part("ledger","【台账】\n甲的承诺。",[],priority=3)
    part2=Part("ledger","【台账】\n"+"乙的承诺。"*30,[{"type":"canon","id":"b"}],priority=2)
    result=pack(passages=[],parts=[part1,part2,part1],hints="",aliases={},available=220,pinned=frozenset())
    assert result.sections["ledger"].count("甲的承诺。")==1
    assert result.sections["ledger"].count("【台账】")==1
    assert result.refs["ledger"]==[{"type":"canon","id":"b"}]
    assert result.omitted["ledger"]==0
    assert result.used_chars<=220
    block=ContextBlock(id="ledger",priority=2,label="Ledger",text="",source="canon")
    result.update_manifest([block],{})
    assert block.text==result.sections["ledger"]
    assert block.source_refs==result.refs["ledger"]

def test_pack_partial_and_low_relevance_manifest():
    from app.llm.continuation_fit import pack, Part
    from app.llm.context_manifest import ContextBlock
    rows=[p("a","远章","远处有一片空地。",0),p("b","近章","晚风吹过。"*900,1,continuity=True)]
    result=pack(passages=rows,parts=[Part("background","不相关资料",[],priority=0)],hints="",aliases={},available=800,pinned=frozenset())
    blocks=[ContextBlock(id="adjacent_chapters",priority=2,label="前文",text="",source="node"),
            ContextBlock(id="background",priority=2,label="资料",text="",source="canon")]
    result.update_manifest(blocks,{})
    assert blocks[0].truncated and blocks[0].source_refs[0]["partial"]
    assert blocks[1].dropped and blocks[1].reason=="low_relevance"
    assert result.used_chars<=800

def test_tiny_budget_reports_continuity_gap():
    r=select_continuation(passages=[p("a","最新","他把灯熄灭。",0,continuity=True)],hints="",budget=0)
    assert r.missing==("recent_continuity",) and not r.fragments
