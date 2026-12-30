"""Independent I05 toggle with all identical Fake draft replies and actual adoption."""
import pytest
from app.config import get_settings
from app.models import Node
from test_completeness_pipeline import capture
from test_completeness_history_remaining import make_chain
from test_completeness_history_security import make_project

def test_i05_toggle_same_state_both_journey_directions_and_save(client,db_session,monkeypatch):
    cfg=get_settings()
    monkeypatch.setattr(cfg,"continuation_strategy","candidate")
    monkeypatch.setattr(cfg,"continuation_checks",False)
    assert cfg.llm_provider=="fake"
    p=make_project(client,"匿名三次检验")
    _,target=make_chain(client,p,["陶向文的故乡在旧柳湾。","陶向文答应母亲，此生不再踏进旧柳湾。"])
    db_session.expire_all()
    n=db_session.get(Node,target)
    prior=(n.content,n.content_generation)
    goal="陶向文踏上返乡的路。"
    draft="陶向文坐上慢车，把包放到膝上。"
    calls=capture(monkeypatch,(draft,draft,draft))
    url=f"/api/v1/nodes/{target}/content:generate"
    for mode,preview in [(False,True),(True,True),(False,False)]:
        monkeypatch.setattr(cfg,"continuation_checks",mode)
        response=client.post(url,json={"instruction":goal,"preview":preview})
        assert response.status_code==200,response.text
        data=response.json()
        diag=[ref for block in data["context_manifest"] for ref in block.get("source_refs",[]) if ref.get("type")=="input_budget"]
        assert bool(any("history_coverage" in r for r in diag))==mode
        db_session.expire_all()
        n=db_session.get(Node,target)
        assert (n.content,n.content_generation)==(prior if preview else (draft,prior[1]+1))
    assert [c[0] for c in calls]==["W","V","W","V","W","V"]
    assert calls[0][1:3]==calls[4][1:3]
    assert calls[1][1:3]==calls[5][1:3]

