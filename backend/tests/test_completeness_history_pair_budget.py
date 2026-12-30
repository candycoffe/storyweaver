"""Permanent causal pair regression at real tiny W budgets, anonymous fixtures only."""
import pytest

from app.config import get_settings
from test_completeness_pipeline import capture, set_on
from test_completeness_review_public import chapter
from test_completeness_history_security import make_project, preview, message, actual_node_refs


@pytest.mark.parametrize("position", ["head_tail", "centre", "next_chapter", "tail_head"])
@pytest.mark.parametrize("budget", [170, 100])
def test_f03_complete_cause_and_result_reserve_before_surplus_tail(client, db_session, monkeypatch, position, budget):
    set_on(monkeypatch)
    monkeypatch.setattr(get_settings(), "context_budget_chars", budget)
    pid = make_project(client, "雨桥纪事")
    cause = "碎瓦卡住了西桥的转轴，载货的车停在浅滩边。"
    result_sentence = "工役终于打开了西桥，载货的小车却没有动。"
    filler = "石板被晚雨打湿，芦苇边挂着晾过的白布。"
    recent = filler * 38 + "栈桥脚下沾了一层泥。"
    bodies = [filler * 36 for _ in range(8)]
    if position == "head_tail":
        bodies[1] = cause + filler * 1390 + result_sentence
        cause_order, result_order = 1, 1
    elif position == "centre":
        bodies[1] = filler * 450 + cause + filler * 65 + result_sentence + filler * 800
        cause_order, result_order = 1, 1
    elif position == "next_chapter":
        bodies[1] = cause + filler * 1400
        bodies[2] = filler * 40 + result_sentence + filler * 30
        cause_order, result_order = 1, 2
    else:
        bodies[1] = result_sentence + filler * 600 + cause + filler * 700
        cause_order, result_order = 1, 1
    bodies[-1] = recent
    ids=[]
    for i,body in enumerate(bodies):
        ids.append(chapter(client,pid,ids[-1] if ids else None,i,body))
    target=chapter(client,pid,ids[-1],len(ids),"")
    assert client.post(f"/api/v1/nodes/{target}/select").status_code == 200
    goal="承接西桥的后续，交代修西桥的原因和实际结果。"
    calls=capture(monkeypatch,goal)
    response=preview(client,target,instruction=goal)
    assert [c[0] for c in calls]==["W","V"]
    refs=actual_node_refs(response,db_session,calls[0])
    # Prove the exact rendered source intervals, not author intent alone.
    def covered(order, phrase):
        at=bodies[order].index(phrase)
        return any(ref[0]==ids[order] and ref[1]<=at and ref[2]>=at+len(phrase) for ref in refs)
    got_cause, got_result=covered(cause_order,cause),covered(result_order,result_sentence)
    assert got_cause==(cause in calls[0][2]) and got_result==(result_sentence in calls[0][2])
    budgets=[r for block in response["context_manifest"] for r in block.get("source_refs",[]) if r.get("type")=="input_budget"]
    assert len(budgets)==1 and budgets[0]["optional_chars"]<=budget
    assert budgets[0]["input_chars"]==len(calls[0][1])+len(calls[0][2])
    assert 1<=budgets[0]["material_rounds"]<=2
    if budget==170:
        assert got_cause and got_result
        assert any(ref[0]==ids[-1] and ref[2]==len(recent) and ref[1]<ref[2] for ref in refs)
        assert budgets[0]["history_coverage"]=="no_identified_gap"
    else:
        assert not (got_cause and got_result)
        assert budgets[0]["history_coverage"]=="partial"
        assert response["quality"]["history_partial"]
    # Review uses its own authorized comparison and may cover both facts
    # even when the writer's small optional budget cannot.
    assert cause in calls[1][2] and result_sentence in calls[1][2]
    print("F03_PAIR",position,budget,got_cause,got_result,budgets[0]["optional_chars"],budgets[0]["history_coverage"])

@pytest.mark.parametrize("intent",["reason_only","result_only","unfinished_scene"])
def test_r03_independent_actual_reason_result_and_unfinished_continuation(client,db_session,monkeypatch,intent):
    set_on(monkeypatch)
    monkeypatch.setattr(get_settings(),"context_budget_chars",440)
    pid=make_project(client,"河道值守")
    cause="因为北闸的铁轴卡住，旧船搁浅在岸边。"
    outcome="守闸人终于升起北闸，旧船却没有动。"
    other="南闸开足之后，另一艘船顺利通过了。"
    unfinished="守闸人拉住北闸的绳索，正准备升起闸门。"
    fill="院中晾过的渔网泛出一点淡淡的水光。"
    bodies=[fill*35 for _ in range(8)]
    bodies[1]=cause+fill*1390+("" if intent=="unfinished_scene" else outcome)
    bodies[2]=other
    if intent=="unfinished_scene":bodies[-1]=fill*20+unfinished
    ids=[]
    for i,body in enumerate(bodies):
        ids.append(chapter(client,pid,ids[-1] if ids else None,i,body))
    target=chapter(client,pid,ids[-1],len(ids),"")
    assert client.post(f"/api/v1/nodes/{target}/select").status_code==200
    request={
        "reason_only":"为什么需要升起北闸？交代开闸的原因。",
        "result_only":"升起北闸之后实际发生了什么？记录它的结果。",
        "unfinished_scene":"接着上一章结尾还没完成的动作。"
    }[intent]
    calls=capture(monkeypatch,"雨沿旧木柱慢慢滴了下来。")
    got=preview(client,target,instruction=request)
    assert [c[0] for c in calls]==["W","V"]
    refs=actual_node_refs(got,db_session,calls[0])
    if intent=="reason_only":required,order=cause,1
    elif intent=="result_only":required,order=outcome,1
    else:required,order=unfinished,len(ids)-1
    at=bodies[order].index(required)
    assert required in calls[0][2]
    assert any(r[0]==ids[order] and r[1]<=at and r[2]>=at+len(required) for r in refs)
    if intent!="unfinished_scene":assert other not in calls[0][2]
    else:
        assert outcome not in calls[0][2]
        assert not any(r[0]==ids[2] and other in bodies[2][r[1]:r[2]] for r in refs)
    assert not got["quality"]["blocked"] and not got["quality"]["rewrite_rounds"]
