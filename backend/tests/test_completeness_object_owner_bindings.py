"""Anonymous owner-role regressions: distinct IDs, same-described objects, transfers and warnings."""
from types import SimpleNamespace
import pytest
from app.config import get_settings
from app.llm.continuation_checks import prepare_history
from app.llm.continuation_identity import IdentityNames
from app.llm.continuation_selection import Passage
from app.llm.continuation_visibility import Visibility
from app.models import SettingItem
from app.services.continuation_review import inspect_draft
from test_completeness_history_security import actual_node_refs,make_project,message,preview
from test_completeness_history_remaining import make_chain
from test_completeness_pipeline import capture,set_on

OBJ="星纹铜胎怀表"
NAMES=[("uid-a","黎川",("阿川","旧友")),("uid-b","黎川宁",("小宁","旧友")),
       ("uid-c","顾莲",()),("uid-d","周野",())]
FIRST=f"黎川把{OBJ}交给顾莲保管。"
SECOND=f"黎川宁把{OBJ}交给周野保管。"
SAME_RETURN=f"顾莲把{OBJ}归还给黎川。"
OTHER_RETURN=f"周野把{OBJ}归还给黎川宁。"

def history(rows,records=NAMES):
    p=[Passage(str(i),f"匿名章{i}",row,i,revision="3",content_hash=f"sha-{i}",source_length=len(row)) for i,row in enumerate(rows)]
    return prepare_history(p,(),(),IdentityNames(records))

def objects(h,draft):
    return [g for g in h.select(draft).groups if g.kind=="object"]

@pytest.mark.parametrize("sources,draft,expected,warning",[
    ([FIRST],f"黎川拿出{OBJ}。",[FIRST],True),
    ([FIRST],f"黎川宁拿出自己的{OBJ}。",[],False),
    ([FIRST],f"小宁拿出{OBJ}。",[],False),
    ([FIRST],f"阿川拿出{OBJ}。",[FIRST],True),
    ([FIRST],f"旧友拿出{OBJ}。",[],False),
    ([FIRST,OTHER_RETURN],f"黎川拿出{OBJ}。",[FIRST],True),
    ([FIRST,SAME_RETURN],f"阿川拿出{OBJ}。",[SAME_RETURN,FIRST],False),
    ([FIRST,SECOND],f"黎川宁拿出{OBJ}。",[SECOND],True),
    ([FIRST,SECOND],f"顾莲拿出黎川的{OBJ}。",[FIRST],False),
    ([f"顾莲把黎川的{OBJ}交给周野保管。"],f"黎川拿出{OBJ}。",[f"顾莲把黎川的{OBJ}交给周野保管。"],True),
    ([FIRST,f"顾莲把黎川的{OBJ}交给周野保管。"],f"周野拿出黎川的{OBJ}。",[f"顾莲把黎川的{OBJ}交给周野保管。"],False),
    ([FIRST+"其实黎川宁根本没有交。"],f"黎川拿出{OBJ}。",[FIRST],True),
])
def test_explicit_object_owner_and_receiving_roles(sources,draft,expected,warning):
    result=objects(history(sources),draft)
    assert [f.text for g in result for f in g.fragments]==expected
    assert any(g.needs_review for g in result)==warning

def test_two_equal_display_names_are_only_resolved_by_unique_alias():
    h=history([f"松舟把{OBJ}交给顾莲保管。",f"柳台把{OBJ}交给周野保管。"],
              [("id-1","叶岚",("松舟",)),("id-2","叶岚",("柳台",)),*NAMES[2:]])
    assert not objects(h,f"叶岚拿出{OBJ}。")
    result=objects(h,f"柳台拿出{OBJ}。")
    assert len(result)==1 and result[0].subject=="柳台" and result[0].fragments[0].text.startswith("柳台")

def test_uncarded_explicit_different_actor_and_long_prefix():
    assert not objects(history([FIRST],[]),f"周禾拿出{OBJ}。")
    h=history([FIRST,SECOND],[])
    assert [f.text for g in objects(h,f"黎川宁拿出{OBJ}。") for f in g.fragments]==[SECOND]

def test_multiple_current_uses_keep_both_target_groups():
    h=history([FIRST,SECOND])
    for sep in ("。","，"):
        result=objects(h,f"黎川拿出{OBJ}{sep}黎川宁拿出{OBJ}。")
        assert {(g.subject,g.fragments[0].text) for g in result}=={("黎川",FIRST),("黎川宁",SECOND)}
        assert set(h.select(f"黎川拿出{OBJ}{sep}黎川宁拿出{OBJ}。").unbound).isdisjoint({f for g in result for f in g.fragments})

@pytest.mark.parametrize("same_owner", [False,True])
def test_actual_preview_other_owner_recovery_does_not_remove_warning(client,db_session,monkeypatch,same_owner):
    set_on(monkeypatch);monkeypatch.setattr(get_settings(),"context_budget_chars",700)
    pid=make_project(client,"两位独立钟匠")
    ids,target=make_chain(client,pid,[FIRST,SECOND])
    db_session.add_all([SettingItem(project_id=pid,type="character",name=n,description="独立保管者") for _,n,_ in NAMES]);db_session.commit()
    recovered="黎川" if same_owner else "黎川宁"
    draft=f"{recovered}刚拿回自己的{OBJ}。黎川从衣袋拿出{OBJ}。"
    calls=capture(monkeypatch,draft)
    result=preview(client,target,instruction=f"黎川拿出{OBJ}。")
    assert [c[0] for c in calls]==["W","V"]
    actual_node_refs(result,db_session,calls[0])
    assert FIRST in message(calls[0]) and SECOND not in message(calls[0])
    assert FIRST in message(calls[1]) and SECOND not in message(calls[1])
    notes=result["quality"]["notes"]
    assert any("是否已取回" in v for v in notes) is (not same_owner)
    assert not result["quality"]["blocked"] and not result["quality"]["rewrite_rounds"]


@pytest.mark.parametrize("same_owner",[False,True])
def test_explicit_damage_and_repair_of_other_same_model(same_owner):
    obj="青金纹航海钟"
    damaged=f"黎川的{obj}已经坏了。"
    owner="黎川" if same_owner else "黎川宁"
    repaired=f"{owner}把自己的{obj}修好了。"
    h=history([damaged,repaired])
    g=objects(h,f"黎川的{obj}走时准确。")
    assert len(g)==1
    assert (g[0].status=="changed")==same_owner
    assert g[0].needs_review is (not same_owner)
    assert (repaired in [f.text for f in g[0].fragments])==same_owner

def test_other_explicit_item_cannot_be_returned_to_resolve_own_item():
    wrong=f"顾莲把黎川宁的{OBJ}归还给黎川。"
    h=history([FIRST,wrong])
    g=objects(h,f"黎川拿出自己的{OBJ}。")
    assert len(g)==1 and g[0].needs_review
    assert [f.text for f in g[0].fragments]==[FIRST]
