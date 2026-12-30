"""Boundary regressions for the one authorised identity resolver (public HTTP/Fake)."""
import json
import pytest

from app.config import get_settings
from app.models import SettingItem
from test_completeness_pipeline import capture,set_on
from test_completeness_history_security import make_project,preview,message,actual_node_refs
from test_completeness_history_remaining import make_chain


@pytest.mark.parametrize("case",[
    "both_explicit","alias_prefix","shared_long_alias","renamed_to_new_name",
    "same_display_unique_alias","same_display_ambiguous","no_cards_long_name",
])
def test_longest_explicit_identity_across_cards_aliases_and_history(client,db_session,monkeypatch,case):
    set_on(monkeypatch)
    monkeypatch.setattr(get_settings(),"context_budget_chars",700)
    pid=make_project(client,"旧港归路")
    historical=["顾云","顾云舒"]
    card_names=list(historical)
    aliases=[[],[]]
    query="顾云舒踏上返乡的路。"; wanted={1}
    if case=="both_explicit":query="顾云和顾云舒各自踏上返乡的路。";wanted={0,1}
    elif case=="alias_prefix":aliases=[["阿云"],["阿云舒"]];query="阿云舒踏上返乡的路。"
    elif case=="shared_long_alias":
        aliases=[["阿云","阿云舒"],["阿云舒"]];query="阿云舒踏上返乡的路。";wanted=set()
    elif case=="renamed_to_new_name":
        card_names[1]="柳雯"; aliases[1]=["顾云舒"];query="柳雯踏上返乡的路。"
    elif case in ("same_display_unique_alias","same_display_ambiguous"):
        card_names=["何青","何青"];aliases=[["松舟"],["柳台"]];historical=["松舟","柳台"]
        query="柳台踏上返乡的路。" if case=="same_display_unique_alias" else "何青踏上返乡的路。"
        if case=="same_display_ambiguous":wanted=set()
    vows=[f"{name}答应兄长，此生不再踏进{town}。" for name,town in zip(historical,["凤栖镇","梅雨村"])]
    texts=[f"{name}的故乡在{town}。"+vow for name,town,vow in zip(historical,["凤栖镇","梅雨村"],vows)]
    ids,target=make_chain(client,pid,texts)
    card_ids=[]
    if case!="no_cards_long_name":
        rows=[SettingItem(project_id=pid,type="character",name=name,description=f"独立旅人资料{i}",
                          traits_json=json.dumps({"aliases":alias},ensure_ascii=False))
              for i,(name,alias) in enumerate(zip(card_names,aliases))]
        db_session.add_all(rows);db_session.commit();card_ids=[r.id for r in rows]
        assert len(set(card_ids))==2
    calls=capture(monkeypatch,query)
    result=preview(client,target,instruction=query)
    assert [c[0] for c in calls]==["W","V"]
    refs=actual_node_refs(result,db_session,calls[0])
    for call in calls:
        print("IDENTITY_BOUNDARY",case,call[0],[(i,v in message(call)) for i,v in enumerate(vows)])
        assert {i for i,v in enumerate(vows) if v in message(call)}==wanted
    assert {i for i,n in enumerate(ids) if n in {r[0] for r in refs}}==wanted
    if card_ids:
        card_refs={r["id"] for b in result["context_manifest"] if b["id"]=="character_cards" and not b["dropped"]
                   for r in b["source_refs"] if r.get("type")=="setting_item"}
        assert card_refs=={card_ids[i] for i in wanted}
    assert result["quality"]["blocked"] is False and not result["quality"]["rewrite_rounds"]


def test_prefix_named_objects_do_not_borrow_other_owners_constraint(client,db_session,monkeypatch):
    set_on(monkeypatch)
    monkeypatch.setattr(get_settings(),"context_budget_chars",500)
    pid=make_project(client,"两只木匣")
    texts=["顾云把朱漆木匣交给长姐保管。","顾云舒把朱漆木匣交给兄长保管。"]
    ids,target=make_chain(client,pid,texts)
    db_session.add_all([SettingItem(project_id=pid,type="character",name=n,description="独立保管者")
                        for n in ("顾云","顾云舒")]);db_session.commit()
    goal="顾云舒拿起朱漆木匣。"
    calls=capture(monkeypatch,goal)
    result=preview(client,target,instruction=goal)
    assert [c[0] for c in calls]==["W","V"]
    actual_node_refs(result,db_session,calls[0])
    assert all(texts[1] in message(c) and texts[0] not in message(c) for c in calls)


def test_g03_identity_mapping_protocol_retains_old_candidate_fallback(client,db_session,monkeypatch):
    from app.llm.continuation_identity import IdentityNames
    from app.llm import continuation_checks as cc
    resolver=IdentityNames([("id1","顾舟",("阿舟",)),("id2","程林",("阿林",))])
    assert dict(resolver.items())=={"顾舟":("阿舟",),"程林":("阿林",)}
    assert list(resolver.values())==[("阿舟",),("阿林",)]
    set_on(monkeypatch)
    pid=make_project(client,"唯一笔名")
    _,target=make_chain(client,pid,["顾舟在旧港买了一张车票。"])
    db_session.add(SettingItem(project_id=pid,type="character",name="顾舟",description="候车旅人",
                              traits_json=json.dumps({"aliases":["阿舟"]},ensure_ascii=False)))
    db_session.commit()
    goal="阿舟在窗边候车。"
    calls=capture(monkeypatch,goal)
    settings=get_settings();monkeypatch.setattr(settings,"continuation_checks",False)
    original_result=preview(client,target,instruction=goal)
    print("G03_MAPPING_ORIGINAL",[(c[0],len(c[1])+len(c[2])) for c in calls],original_result["quality"])
    assert [c[0] for c in calls]==["W","V"];before=message(calls[0])
    calls.clear()
    def fail(*_a,**_kw):raise RuntimeError("匿名模拟可恢复错误")
    monkeypatch.setattr(cc,"prepare_history",fail)
    monkeypatch.setattr(settings,"continuation_checks",True)
    result=preview(client,target,instruction=goal)
    print("G03_MAPPING_FALLBACK",[(c[0],len(c[1])+len(c[2])) for c in calls], result["quality"],
          "writer_equal", bool(calls and message(calls[0])==before))
    assert [c[0] for c in calls]==["W","V"] and message(calls[0])==before
    budgets=[r for b in result["context_manifest"] for r in b.get("source_refs",[]) if r.get("type")=="input_budget"]
    assert len(budgets)==1 and budgets[0]["strategy"]=="candidate"
    assert "匿名模拟可恢复错误" not in message(calls[0])+json.dumps(result,ensure_ascii=False)
