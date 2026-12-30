"""Last same-root cross-clause combination, authored anonymous actual HTTP/Fake."""
import pytest
from app.config import get_settings
from app.models import SettingItem
from test_completeness_pipeline import capture,set_on
from test_completeness_history_security import make_project,preview,message,actual_node_refs
from test_completeness_history_remaining import make_chain
from test_completeness_object_owner_bindings import FIRST,SECOND,OBJ,NAMES,history,objects

@pytest.mark.parametrize("same_owner",[False,True])
def test_cross_clause_acquisition_only_resolves_the_matching_owner(same_owner):
    actor="黎川" if same_owner else "黎川宁"
    draft=f"黎川从衣袋拿出{OBJ}，{actor}刚拿回自己的{OBJ}。"
    g=objects(history([FIRST,SECOND]),draft)
    targeted=[v for v in g if v.subject=="黎川"]
    assert len(targeted)==1
    assert targeted[0].needs_review is (not same_owner)

@pytest.mark.parametrize("same_owner",[False,True])
def test_wv_same_clause_acquisition_cannot_silence_other_owner(client,db_session,monkeypatch,same_owner):
    set_on(monkeypatch);monkeypatch.setattr(get_settings(),"context_budget_chars",700)
    pid=make_project(client,"独立物件局部回收")
    ids,target=make_chain(client,pid,[FIRST,SECOND])
    db_session.add_all([SettingItem(project_id=pid,type="character",name=n,description="独立物件持有人") for _,n,_ in NAMES])
    db_session.commit()
    actor="黎川" if same_owner else "黎川宁"
    instruction=f"黎川从衣袋拿出{OBJ}。"
    draft=f"黎川从衣袋拿出{OBJ}，{actor}刚拿回自己的{OBJ}。"
    calls=capture(monkeypatch,draft)
    result=preview(client,target,instruction=instruction)
    assert [c[0] for c in calls]==["W","V"]
    actual_node_refs(result,db_session,calls[0])
    assert FIRST in message(calls[0]) and SECOND not in message(calls[0])
    assert FIRST in message(calls[1])
    assert any("是否已取回" in note for note in result["quality"]["notes"]) is (not same_owner)
    assert not result["quality"]["blocked"] and not result["quality"]["rewrite_rounds"]

