"""Strict authorised-fallback boundary; no send when review scope cannot be verified."""
import json

from app.config import get_settings
from app.models import Node,SettingItem
from app.llm.continuation_identity import IdentityNames
from app.llm import continuation_checks as cc
from test_completeness_pipeline import capture,set_on
from test_completeness_history_security import make_project,preview,message
from test_completeness_history_remaining import make_chain


def test_g03_mapping_protocol_and_unavailable_authorised_review_scope(client,db_session,monkeypatch):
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
    original=preview(client,target,instruction=goal)
    writer=[c for c in calls if c[0]=="W"]
    assert len(writer)==1 and not original["quality"]["blocked"]
    before=message(writer[0])
    calls.clear()
    def fail(*_a,**_kw):raise RuntimeError("匿名模拟可恢复错误")
    monkeypatch.setattr(cc,"prepare_history",fail)
    monkeypatch.setattr(settings,"continuation_checks",True)
    result=preview(client,target,instruction=goal)
    # The authorised candidate writer is recovered byte-for-byte. There is
    # no safe, complete authorised review material after this injected fault.
    # In this condition V MUST NOT be sent, even with locally visible cards.
    assert [c[0] for c in calls]==["W"] and message(calls[0])==before
    budgets=[r for b in result["context_manifest"] for r in b.get("source_refs",[]) if r.get("type")=="input_budget"]
    assert len(budgets)==1 and budgets[0]["strategy"]=="candidate"
    q=result["quality"]
    assert q["history_partial"] and q["review_complete"] is False and q["semantic"]=="error"
    assert q["passed"] is False and q["blocked"] is False
    assert any("授权对照范围未核实" in n and "未发送语义审核" in n for n in q["notes"])
    assert "匿名模拟可恢复错误" not in message(calls[0])+json.dumps(result,ensure_ascii=False)
    db_session.expire_all()
    assert not db_session.get(Node,target).content
    print("G03_SCOPED_MAPPING","candidate W byte-identical; V0; author-visible incomplete; not written")
