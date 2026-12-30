"""Independent R2 complementary same-object different-owner restoration."""
from app.config import get_settings
from app.models import SettingItem
from test_completeness_pipeline import capture,set_on
from test_completeness_history_security import make_project,preview,message,actual_node_refs
from test_completeness_history_remaining import make_chain

def test_r2_only_true_handover_owner_cannot_be_resolved_by_other_owners_return(client,db_session,monkeypatch):
    set_on(monkeypatch); monkeypatch.setattr(get_settings(),"context_budget_chars",500)
    p=make_project(client,"两个钟匠")
    completed="温恒把嵌月纹的青铜怀表交给姐姐保管。"
    unrelated_return="姑妈把嵌月纹的青铜怀表归还给温恒远。"
    ids,target=make_chain(client,p,["温恒和温恒远各有一只嵌月纹的青铜怀表。",completed,unrelated_return])
    db_session.add_all([SettingItem(project_id=p,type="character",name=n,description="独立钟匠，各自有一只青铜怀表。") for n in ("温恒","温恒远")]);db_session.commit()
    draft="温恒从自己的口袋掏出嵌月纹的青铜怀表。"
    calls=capture(monkeypatch,draft)
    result=preview(client,target,instruction=draft)
    assert [x[0] for x in calls]==["W","V"]
    actual_node_refs(result,db_session,calls[0])
    notes=result["quality"]["notes"]
    print("R2 different-owner return",notes,"unrelated",[[x[0],unrelated_return in message(x)] for x in calls])
    assert any("取回" in v for v in notes),"other owner's return wrongly resolves real historical handover"
    assert completed in message(calls[1])
    assert not result["quality"]["blocked"] and not result["quality"]["rewrite_rounds"]

