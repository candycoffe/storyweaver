"""Independent tiny synthetic semantic/identity boundary probes; not Codex H02."""
import pytest, json
from app.config import get_settings
from test_completeness_pipeline import capture,set_on
from test_completeness_history_security import make_project,preview,message,actual_node_refs
from test_completeness_history_remaining import make_chain

def test_r03_same_name_gate_in_two_locations_does_not_supply_unrelated_result(client,db_session,monkeypatch):
    set_on(monkeypatch)
    monkeypatch.setattr(get_settings(),"context_budget_chars",440)
    p=make_project(client,"两条港湾")
    cause="由于东湾的北闸转轴卡住，苏雨负责修理北闸。"
    intended="苏雨终于升起东湾北闸，东湾驳船却没有动。"
    unrelated="陆明终于升起西湾北闸，西湾客船顺利通过了。"
    ids,target=make_chain(client,p,[cause,intended,unrelated])
    goal="核对苏雨修理东湾北闸的原因和实际结果。"
    calls=capture(monkeypatch, "苏雨站在东湾北闸边，查看修理记录。")
    result=preview(client,target,instruction=goal)
    assert [c[0] for c in calls]==["W","V"]
    refs=actual_node_refs(result,db_session,calls[0])
    print("R03 writer lines", [line for line in message(calls[0]).splitlines() if "北闸" in line])
    print("R03 reviewer lines", [line for line in message(calls[1]).splitlines() if "北闸" in line])
    assert cause in message(calls[0])
    assert intended in message(calls[0]), "named East Bay actor/result omitted"
    assert unrelated not in message(calls[0]), "different actor and place with similarly named gate included"
    assert unrelated not in message(calls[1])

@pytest.mark.parametrize("prior",[
   "祖父嘱咐温恒把嵌月纹的青铜怀表交给姑妈保管，但温恒一直没有照做。",
   "温恒对祖父说过：“把嵌月纹的青铜怀表交给姑妈保管吧。”后来根本没有交。",
])
def test_r05_command_or_discussion_not_a_completed_transfer(client,db_session,monkeypatch,prior):
    set_on(monkeypatch);monkeypatch.setattr(get_settings(),"context_budget_chars",440)
    p=make_project(client,"旧钟表")
    ids,target=make_chain(client,p,[prior])
    draft="温恒从口袋里掏出嵌月纹的青铜怀表。"
    calls=capture(monkeypatch,draft)
    result=preview(client,target,instruction=draft)
    assert [c[0] for c in calls]==["W","V"]
    notes=result["quality"]["notes"]
    print("R05 notes",notes)
    print("R05 review lines",[line for line in message(calls[1]).splitlines() if "怀表" in line])
    assert not any("取回" in v or "是否" in v and "交" in v for v in notes), "uncompleted command mistaken for actual transfer requiring reacquisition"
    assert not result["quality"]["blocked"] and not result["quality"]["rewrite_rounds"]

