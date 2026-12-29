"""Initial malformed-author-plan case independently reclassified from positive to a negative author confirmation gate."""
from sqlalchemy import select
from app.models import Node, NarrativeEvent, LedgerSyncJob, NodeRevision
from test_independent_fresh import make_book
def test_missing_plan_body_rejected_without_partial_save(client,db_session,session_factory):
    p,path=make_book(db_session,["作者已经确认甲稿。","作者已经确认乙稿。"])
    n=path[0]
    payload={"content":n.content,"ledger_sync":"background","idempotency_key":"malformed-replay",
             "ledger_patch":{"summary":"加入尚未写入正文的计划","operations":[
                  {"type":"add_event","kind":"foreshadow","state":"planned","description":"月末归还便笺","keywords":["归还"],"related":["记录员"],
                   "evidence":{"direction_quote":"留下约定","ledger_entry":"无已有事件"}}]}}
    for _ in range(2):
        response=client.patch(f"/api/v1/nodes/{n.id}",json=payload)
        assert response.status_code==409 and response.json()["error"]["code"]=="LEDGER_PATCH_NOT_APPLIED"
    with session_factory() as db:
        assert db.get(Node,n.id).content==n.content
        for table in (NarrativeEvent,LedgerSyncJob,NodeRevision): assert not list(db.scalars(select(table)))

