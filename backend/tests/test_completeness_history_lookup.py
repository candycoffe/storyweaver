"""In-memory authorised-scope tests supplement, never replace, actual W and V."""
from dataclasses import replace
import pytest
from app.llm.continuation_checks import prepare_history
from app.llm.continuation_selection import Passage,select_continuation
from app.llm.continuation_fit import pack,Part

def past(texts,*,aliases=None,parts=()):
    ps=[Passage(str(i),f"篇{i}",s,i,revision="3",content_hash=f"validated-{i}",source_length=len(s)) for i,s in enumerate(texts)]
    return prepare_history(ps,parts,[],aliases)

def material(result):
    return [f.text for g in result.groups for f in g.fragments]

def test_first_pass_zero_still_gets_history_and_does_not_promote_a_business_visit():
    base=["周遥的家乡在丰津港。","周遥答应姐姐，不再踏进丰津港。","无声。"]
    for intent,goes in [("周遥踏上归途",True),("她上了车",False)]:
        h=past(base)
        choice=h.select(intent)
        out=select_continuation(passages=h.passages,hints="",budget=310,checks=choice)
        assert (base[1] in out.adjacent)==goes
    broken=past(["周遥在丰津港出差。",*base[1:]])
    assert not broken.select("周遥返乡").groups

def test_alias_unique_not_shared_and_distinct_hometowns_are_ambiguous():
    b=["周遥的老家在丰津港。","周遥答应姐姐，此生不再踏进丰津港。"]
    assert b[1] in material(past(b,aliases={"周遥":["阿遥"]}).select("阿遥踏上返乡路"))
    assert not material(past(b,aliases={"周遥":["阿遥"],"段遥":["阿遥"]}).select("阿遥踏上返乡路"))
    assert not material(past([*b,"周遥的老家在大响村。"]).select("周遥回老家"))

@pytest.mark.parametrize("change,expected",[
 ("姐姐给周遥写信，解除了不再踏进丰津港的约定。","changed"),
 ("听说姐姐取消了周遥不再踏进丰津港的约定。","historical"),
 ("如果姐姐解除了周遥不再踏进丰津港的约定，他才敢回家。","historical"),
 ("姐姐并未解除周遥不再踏进丰津港的约定。","historical")])
def test_vow_vs_confirmed_change_and_intent(change,expected):
    b=["周遥的家乡在丰津港。","周遥答应姐姐，此生不再踏进丰津港。",change]
    h=past(b)
    result=h.select("周遥决定违背誓言，踏上返乡的路")
    vow=next(g for g in result.groups if g.kind=="return")
    assert vow.status==expected
    assert not vow.needs_review
    assert (change in [f.text for f in vow.fragments])==(expected=="changed")

@pytest.mark.parametrize("query,latest,want,warning",[
 ("司宁从衣袋掏出刻着银杏的青铜怀表。","",True,True),
 ("司宁从衣袋掏出刻着银杏的青铜怀表。","姐姐把刻着银杏的青铜怀表交还给司宁。",True,False),
 ("司宁回忆起当年从衣袋掏出刻着银杏的青铜怀表。","",False,False),
 ("假如司宁从衣袋掏出刻着银杏的青铜怀表。","",False,False),
 ("司宁从衣袋掏出另一只铜表。","",False,False),
 ("司宁从朋友那借来一眼，再拿起刻着银杏的青铜怀表。","",True,False),
 ("司宁掏出一枚木哨。","",False,False)])
def test_possession_current_vs_historical(query,latest,want,warning):
    old="司宁把刻着银杏的青铜怀表交给姐姐保管。"
    h=past([old,latest])
    ans=h.select(query)
    assert (old in material(ans))==want
    assert any(g.needs_review for g in ans.groups)==warning
    if latest: assert latest in material(ans)

def test_reunion_requires_both_and_accepts_latest_reconciliation():
    old="程宁与杨岚因背叛而决裂。"
    latest="在场的人都看到程宁与杨岚和解了。"
    h=past([old,latest])
    assert {old,latest}==set(material(h.select("程宁与杨岚久别重逢。")))
    assert not material(h.select("程宁与张华久别重逢。"))

@pytest.mark.parametrize("position",[0,1,2])
def test_named_cause_and_outcome_long_position(position):
    cause="因为北闸底部淤塞，渔队才请求清除北闸的泥沙。"
    result="守闸人终于升起了北闸，搁浅的船却没有动。"
    fake="邻船终于打开了南闸，所有船都通过了。"
    padding="门前晴雨更迭，远客留下新刻的木牌。"*1376
    texts=[cause+padding,fake,"原打算升起北闸。"]
    if position==0:texts[0]=result+texts[0]
    elif position==1:texts[0]=padding[:11000]+cause+result+padding[11000:]
    else:texts.append(result)
    h=past(texts)
    g=h.select("为什么要修北闸，随后北闸的结果是什么？")
    got=material(g)
    assert cause in got and result in got
    assert fake not in got
    for group in g.groups:
        for f in group.fragments: assert texts[f.passage.order][f.start:f.end]==f.text

def test_unknown_action_or_different_object_never_establishes_outcome():
    h=past(["原打算升起北闸。","守闸人终于升起了南闸，船开走了。"])
    assert not material(h.select("北闸的结果如何？"))

def test_broken_does_not_prevent_touching():
    h=past(["铜蓝色航海钟已经坏了。"])
    assert not any(g.needs_review for g in h.select("他摸到铜蓝色航海钟。").groups)
    assert any(g.needs_review for g in h.select("铜蓝色航海钟走时准确。").groups)

def test_only_safe_summary_can_supply_past_cause_as_summary_not_body():
    s="由于北闸淤塞，守闸人终于清除了泥沙，旧船再次通过。"
    p=Passage("n","甲",s,0,kind="summary",revision="8",content_hash="x",summary_id="active",source_length=len(s))
    h=prepare_history([p],(),(),{})
    out=select_continuation(passages=[p],hints="",budget=190,checks=h.select("修北闸的原因？"))
    assert s in out.summaries and not out.adjacent
    assert out.summary_refs[0]["summary_id"]=="active"

def test_limits_do_not_apply_to_pins_and_clipped_tail_not_coverage():
    texts=[f"{name}的家乡在{town}。{name}答应姑妈，从此不再走进{town}。" for name,town in
           [("林匀","荻港"),("罗嘉","桑村"),("卢亦","栗港"),("郁朗","原村"),("沈珠","泰港"),("尤昊","新村"),("江默","芦村")]]
    h=past(texts)
    q=h.select("林匀、罗嘉、卢亦、郁朗、沈珠、尤昊、江默各自踏上返乡路。")
    assert len(q.groups)==6 and q.soft_limit_reached
    p=replace(h.passages[-1],pinned=True)
    res=select_continuation(passages=[*h.passages[:-1],p],hints="",budget=0,checks=q)
    assert p.text in res.adjacent
    assert "history_group_limit" in res.missing and "history_budget" in res.missing

def test_recut_is_not_a_second_full_book_scan(monkeypatch):
    h=past(["赵瑜的家乡在竹汀。","赵瑜承诺此生不进竹汀。","船正靠岸。"])
    plan=h.select("赵瑜返乡")
    from app.llm import continuation_selection as cs
    original=cs._weights
    calls=[]
    def record(*a,**kw):calls.append(1);return original(*a,**kw)
    monkeypatch.setattr(cs,"_weights",record)
    cache={}
    for b in (145,90,10,0,146):
        pack(passages=h.passages,hints="赵瑜返乡",parts=(),available=b,pinned=(),aliases={},checks=plan,prepared_search=cache)
    assert len(calls)==2


def test_same_named_objects_and_explicit_different_modifier_do_not_bind():
    old="季青把金怀表交给姐姐保管。"
    assert not material(past([old]).select("周悦拿出青铜怀表。"))
    a="顾舟把铜怀表交给兄长保管。";b="严诺把铜怀表交给邻居保管。"
    h=past([a,b])
    assert not material(h.select("她拿出了铜怀表。"))
    assert material(h.select("顾舟拿出铜怀表。"))==[a]

def test_source_rows_alone_and_knowledge_requires_both():
    fact=Part("ledger_facts","【当前有效】\n- 岑桥｜物件状态：鱼纹灯已经损坏",[{"id":"f","version":"2"}])
    rel=Part("ledger_relations","【关系】\n- 岑桥 → 余南｜表面：同事｜知情：岑桥仅部分知情",[{"id":"r"}])
    h=past([],parts=[fact,rel]); a=h.select("岑桥取出鱼纹灯。")
    assert {p.refs[0]["id"] for g in a.groups for p in g.parts}=={"f"}
    assert not h.select("岑桥看向新来的旅客。").groups
    r=h.select("岑桥告诉余南消息。")
    assert [p.refs[0]["id"] for g in r.groups for p in g.parts]==["r"]
    assert not h.select("余南告诉旅客消息。").groups

@pytest.mark.parametrize("draft",[
    "陈嘉回忆起当年从衣袋掏出白瓷小瓶。顾舟拿出铜怀表。",
    "有人取来另一只木制航海钟。顾舟拿出铜怀表。",
    "如果严诺拿回木哨就好了。顾舟拿出铜怀表。"
])
def test_actually_held_object_survives_unrelated_recall_and_clone(draft):
    a="顾舟把铜怀表交给兄长保管。"
    h=past([a,"严诺把木哨交给邻居保管。"])
    answer=h.select(draft)
    assert material(answer)==[a]
    assert any(g.needs_review for g in answer.groups)

def test_unrelated_recovery_does_not_silence_other_possession_question():
    a="顾舟把铜怀表交给兄长保管。"
    b="严诺把木哨交给邻居保管。"
    h=past([a,b])
    answer=h.select("严诺借来木哨再拿起木哨。顾舟拿出铜怀表。")
    objects={g.subject:g for g in answer.groups}
    assert not objects["严诺"].needs_review
    assert objects["顾舟"].needs_review

def test_object_state_row_does_not_send_unrelated_object_for_same_character():
    p=Part("ledger_facts","【当前有效】\n- 岑桥｜物件状态：鱼纹灯已经损坏",[{"id":"f","version":"2"}])
    h=past([],parts=[p])
    assert h.select("岑桥拿出镂花笔。").groups==()
    assert h.select("岑桥拿出鱼纹灯。").groups
