import json
from sqlalchemy import select
from app.models import Node,Project,NarrativeFact
from app.services import ledger
from app.routers import tree
from app.llm.providers import FakeProvider
from app.llm.base import LLMResult
from app.config import get_settings
from test_completeness_pipeline import capture,set_on
from test_completeness_history_security import make_project
from test_completeness_history_remaining import make_chain

def test_s06_ledger_edit_between_writer_preparation_and_local_review_must_not_mix(client,db_session,session_factory,monkeypatch):
    set_on(monkeypatch)
    p=make_project(client,"两次作者校正")
    ids,target=make_chain(client,p,["温岚与售票员聊了几句。"])
    ancestor=ids[0]
    item=ledger.write_fact(db_session,db_session.get(Project,p),db_session.get(Node,ancestor),
        {"subject_type":"character","subject_name":"温岚","predicate":"状态","value":"正常活动"},source="author")[0]
    fid=item.id
    db_session.commit()
    original=tree.load_review_state
    edits=[]
    def concurrent_edit(*a,**kw):
        if not edits:
            with session_factory() as other:
                ledger.update_entry(other,p,"fact",fid,{"value":"已死亡"},node_id=ancestor,source="author")
                other.commit()
                edits.append(True)
        return original(*a,**kw)
    monkeypatch.setattr(tree,"load_review_state",concurrent_edit)
    draft="温岚推门进来，站到柜台旁。"
    calls=capture(monkeypatch,draft)
    response=client.post(f"/api/v1/nodes/{target}/content:generate",json={"preview":True,"instruction":"温岚推门进来。"})
    print("S06_LEDGER_INTERLEAVE",response.status_code,[x[0] for x in calls],edits)
    assert edits==[True]
    if response.status_code==409:
        assert response.json()["error"]["code"] in {"CONTEXT_SOURCE_CHANGED","AGENT_CONTEXT_STALE"};return
    assert response.status_code==200,response.text
    result=response.json()
    text="\n".join(x[1]+x[2] for x in calls)
    first=calls[0][1]+calls[0][2] if calls else ""
    print("S06_LEDGER_INTERLEAVE payload status", "正常活动" in first,"已死亡" in first, "已死亡" in text, result["quality"]["conflict_count"],result["quality"]["blocked"])
    # Coherent frozen before-state or coherent refreshed after-state, or a
    # clear stale failure. An old W followed by new local hard-conflict
    # judgment/rewrite is forbidden mixed generation.
    assert ("正常活动" in first and "已死亡" not in text and not result["quality"]["conflict_count"]) or ("已死亡" in first and "正常活动" not in first)

