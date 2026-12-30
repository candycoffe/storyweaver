"""Independent R2 cross-feature anonymous probe, not Codex H02."""
import pytest
from app.config import get_settings
from app.models import SettingItem
from test_completeness_pipeline import capture,set_on
from test_completeness_history_security import make_project,preview,message,actual_node_refs
from test_completeness_history_remaining import make_chain

@pytest.mark.parametrize("mode", ["actual_short_transfer", "long_unperformed"])
def test_r2_distinct_prefix_names_and_shared_object_do_not_reassign_state(client,db_session,monkeypatch,mode):
    set_on(monkeypatch); monkeypatch.setattr(get_settings(),"context_budget_chars",500)
    p=make_project(client,"两个钟匠")
    object_name="嵌月纹的青铜怀表"
    completed="温恒把嵌月纹的青铜怀表交给姐姐保管。"
    unperformed="祖父嘱咐温恒远把嵌月纹的青铜怀表交给姑妈保管，但温恒远没有照做。"
    history=["温恒和温恒远各有一只嵌月纹的青铜怀表。",completed,unperformed]
    ids,target=make_chain(client,p,history)
    cards=[SettingItem(project_id=p,type="character",name=n,description="独立钟匠，各有自己的怀表。") for n in ("温恒","温恒远")]
    db_session.add_all(cards);db_session.commit();assert cards[0].id!=cards[1].id
    who="温恒" if mode=="actual_short_transfer" else "温恒远"
    draft=f"{who}从自己的口袋掏出{object_name}。"
    calls=capture(monkeypatch,draft)
    result=preview(client,target,instruction=draft)
    assert [x[0] for x in calls]==["W","V"]
    actual_node_refs(result,db_session,calls[0])
    notes=result["quality"]["notes"]
    print("R2 shared object",mode,"notes=",notes,"actualShort",[[x[0],completed in message(x)] for x in calls])
    if mode=="actual_short_transfer":
        assert any("取回" in v for v in notes), "same-person confirmed transfer missing caution"
        assert completed in message(calls[1])
    else:
        assert not any("取回" in v or "是否" in v and "交" in v for v in notes),"different person or noncompleted command incorrectly linked to author's draft"
        assert all(completed not in message(x) for x in calls),"other stable identity's prior transfer leaked into relevant history"
    assert not result["quality"]["blocked"] and not result["quality"]["rewrite_rounds"]

