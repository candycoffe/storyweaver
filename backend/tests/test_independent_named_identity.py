import json, pytest
from app.config import get_settings
from app.models import SettingItem
from test_completeness_pipeline import capture,set_on
from test_completeness_history_security import make_project,preview,message,actual_node_refs
from test_completeness_history_remaining import make_chain

@pytest.mark.parametrize("mode",["positive","prefix_overlap"])
def test_s06_named_cards_prefix_names_are_distinct_stable_identities(client,db_session,monkeypatch,mode):
    set_on(monkeypatch);monkeypatch.setattr(get_settings(),"context_budget_chars",350)
    p=make_project(client,"二旅人")
    short="林安的故乡在青石镇。林安答应祖母，永不再踏进青石镇。"
    long="林安然的故乡在山茶村。林安然答应兄长，永不再踏进山茶村。"
    ids,target=make_chain(client,p,[short,long])
    cards=[SettingItem(project_id=p,type="character",name=name,description="独立的旅人卡片") for name in ("林安","林安然")]
    db_session.add_all(cards);db_session.commit();assert cards[0].id!=cards[1].id
    goal=("林安" if mode=="positive" else "林安然")+"踏上返乡的路。"
    calls=capture(monkeypatch,goal)
    result=preview(client,target,instruction=goal)
    assert [c[0] for c in calls]==["W","V"]
    actual_node_refs(result,db_session,calls[0])
    required=short.split("。")[1]+"。" if mode=="positive" else long.split("。")[1]+"。"
    wrong=long.split("。")[1]+"。" if mode=="positive" else short.split("。")[1]+"。"
    for c in calls:
        print("S06 ID",mode,c[0],"required",required in message(c),"wrong",wrong in message(c))
        assert required in message(c)
        assert wrong not in message(c)

