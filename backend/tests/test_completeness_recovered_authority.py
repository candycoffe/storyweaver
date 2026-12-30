"""Actual Fake W/V regression of malformed legacy recovery authority, all strategy gates."""
import json

import pytest

from app.config import get_settings
from app.llm.base import LLMResult
from app.llm.providers import FakeProvider
from app.models import NarrativeEvent, Node
from app.path_service import compute_path_to_node
from app.services import ledger
from test_continuation_scope_http import seed
from test_remediation_visibility import relation


TRUTH="两人曾是灰鸥信社的记录员。"
OTHER="风铃的铜扣内藏有紫羽印章。"
SCENE="林默和许东在码头整理来信。"
DRAFT="林默和许东在码头听雨。"


@pytest.mark.parametrize("strategy",["legacy","shadow","candidate"])
@pytest.mark.parametrize("checks",[False,True])
@pytest.mark.parametrize("case",["raw_recovered_no_endpoint","legal_current_binding",
                               "raw_recovered_existing_other_branch","real_confirmed_recovery"])
def test_recovered_state_never_confers_unverified_reveal_authority(client,db_session,monkeypatch,strategy,checks,case):
    settings=get_settings()
    monkeypatch.setattr(settings,"continuation_strategy",strategy)
    monkeypatch.setattr(settings,"continuation_checks",checks)
    assert settings.llm_provider=="fake"
    db=db_session;project,root,prior,target=seed(db)
    target.summary=SCENE
    first=relation(db,project,root,truth=TRUTH,known={"读者":True,"林默":"partial","许东":True})
    relation(db,project,root,truth=OTHER,partner="陶彤")
    bound=dict(kind="reveal",description="同事在码头核对来信",related=[first.id],
               planned_reveal_node=target.id)
    sibling=None
    if case.startswith("raw_recovered"):
        if case=="raw_recovered_existing_other_branch":
            sibling=Node(project_id=project.id,parent_id=root.id,title="另一支收信",summary="另一条故事",
                         content="来信被另一个人签收。",status="branch")
            db.add(sibling);db.flush()
        # The original frozen letter-recovered fixture has no recovery
        # endpoint at all. The other raw variant deliberately has a real
        # same-project recovery chapter on another branch.
        event=NarrativeEvent(project_id=project.id,kind="reveal",state="recovered",
                 description=bound["description"],related_json=json.dumps([first.id]),
                 planted_node=root.id,planned_reveal_node=target.id,
                 recovered_node=sibling.id if sibling is not None else None)
        db.add(event);db.flush()
    else:
        event,_=ledger.write_event(db,project,root,{**bound,"state":"planned"},source="author")
        if case=="real_confirmed_recovery":
            event,_=ledger.write_event(db,project,prior,{**bound,"state":"recovered","id":event.id},source="author")
            assert event.recovered_node==prior.id
    db.commit()
    event_id=event.id
    current_path=compute_path_to_node(db,project,target)
    current=ledger.collect_valid(db,project.id,current_path,target.id,phase="before",include_recovered=True)[2]
    projected=next(e for e in current if e.id==event_id)
    open_now=ledger.collect_valid(db,project.id,current_path,target.id,phase="before")[2]
    if sibling is not None:
        other_state=ledger.collect_valid(db,project.id,compute_path_to_node(db,project,sibling),sibling.id,
                                        phase="after",include_recovered=True)[2]
        assert any(e.id==event_id and e.state=="recovered" and e.recovered_node==sibling.id for e in other_state)
    calls=[];original=FakeProvider.generate_json
    def write(self,*,system,user,**kw):
        calls.append(("W",system,user));return LLMResult(DRAFT,self.model,8,4,"stop")
    def audit(self,*,task,system,user,**kw):
        if task!="semantic_audit":return original(self,task=task,system=system,user=user,**kw)
        calls.append(("V",system,user));return LLMResult('{"findings":[]}',self.model,9,3,"stop")
    monkeypatch.setattr(FakeProvider,"generate_text",write)
    monkeypatch.setattr(FakeProvider,"generate_json",audit)
    r=client.post(f"/api/v1/nodes/{target.id}/content:generate",json={"preview":True,"instruction":SCENE})
    assert r.status_code==200,r.text
    assert [k for k,_,_ in calls]==["W","V"]
    w=calls[0][1]+calls[0][2];v=calls[1][1]+calls[1][2]
    can_reveal=case in {"raw_recovered_existing_other_branch","legal_current_binding"}
    # Verify the externally received prompt before asserting the temporal
    # projection so the original W leak remains explicitly evidenced.
    print("scope",strategy,checks,case,"W_has_truth",TRUTH in w,"V_has_truth",TRUTH in v,
          "projected",projected.state,"open",any(e.id==event_id for e in open_now))
    assert (TRUTH in w)==can_reveal
    assert OTHER not in w
    if strategy=="candidate" and checks:
        # New semantic review has the same authorised scope.
        assert (TRUTH in v)==can_reveal
        assert OTHER not in v
    # The pre-existing non-enhanced review's privileged full-state role is
    # captured separately, not advertised as a new scoped V result.
    assert projected.state==("planted" if sibling is not None else "planned" if can_reveal else "recovered")
    assert any(e.id==event_id for e in open_now)==can_reveal
    if case=="raw_recovered_no_endpoint":assert projected.recovered_node is None
    assert not r.json()["quality"]["blocked"] and not db.get(Node,target.id).content
