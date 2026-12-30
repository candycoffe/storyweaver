"""Additional anonymous public coverage for D02/D04, A01/A03/A06."""
import json
import pytest
from sqlalchemy import select
from app.config import get_settings
from app.llm.base import LLMResult
from app.llm.providers import FakeProvider
from app.models import Node, NarrativeFact, NarrativeEvent, CharacterRelation, NodeRevision
from app.services import ledger
from test_completeness_review_public import chapter
from test_completeness_review import context, fact, run, world, probe, opinion
from app.llm.continuation_checks import prepare_history

OLD="苏岚把刻着芒草的黄铜秒表交给姐姐保管。"
RETURN="姐姐把刻着芒草的黄铜秒表交还给苏岚。"
USE="苏岚从衣袋里掏出刻着芒草的黄铜秒表。"
WAIT="在旧站台等车。"


def on(monkeypatch):
    settings=get_settings()
    monkeypatch.setattr(settings,"continuation_checks",True)
    monkeypatch.setattr(settings,"continuation_strategy","candidate")
    assert settings.llm_provider=="fake"


def make_book(client,history):
    p=client.post("/api/v1/projects",json={"title":"无名旧站"}).json()["id"]
    parent=None; ancestors=[]
    for i,body in enumerate((*history,*("雨滴落在青砖上。",)*5)):
        parent=chapter(client,p,parent,i,body)
        ancestors.append(parent)
    target=chapter(client,p,parent,len(ancestors),"")
    assert client.post(f"/api/v1/nodes/{target}/select").status_code==200
    return p,ancestors,target


def capture(monkeypatch,drafts,findings=None):
    drafts=iter(drafts); calls=[]
    original=FakeProvider.generate_json
    def writer(self,**kw):
        calls.append(("W",kw)); return LLMResult(next(drafts),self.model,8,4,"stop")
    def review(self,*,task,**kw):
        if task!="semantic_audit":return original(self,task=task,**kw)
        calls.append(("V",kw))
        result=findings(kw) if callable(findings) else {"findings":[]}
        return LLMResult(json.dumps(result,ensure_ascii=False),self.model,10,2,"stop")
    monkeypatch.setattr(FakeProvider,"generate_text",writer)
    monkeypatch.setattr(FakeProvider,"generate_json",review)
    return calls


def project_snapshot(session_factory,p,target):
    with session_factory() as db:
        node=db.get(Node,target)
        def rows(model,where):
            data=db.scalars(select(model).where(where).order_by(model.id)).all()
            return [tuple(getattr(row,c.key) for c in model.__table__.columns) for row in data]
        return (node.content,node.content_generation,
                rows(NarrativeFact,NarrativeFact.project_id==p),
                rows(CharacterRelation,CharacterRelation.project_id==p),
                rows(NarrativeEvent,NarrativeEvent.project_id==p),
                rows(NodeRevision,NodeRevision.node_id==target))


def review_comparison(user):
    # The draft is not an authority for history. Compare only the actual
    # review comparison region after the explicit material heading.
    return user.partition("【历史对照】")[2].partition("\n\n输出 JSON")[0]


@pytest.mark.parametrize("case,draft,later",[
    ("returned",USE,RETURN),
    ("flashback","苏岚想起当年从衣袋掏出刻着芒草的黄铜秒表的那天。",""),
    ("other_prop","苏岚从衣袋里掏出另一只铜表。",""),
    ("lie","苏岚撒谎说自己从衣袋掏出了刻着芒草的黄铜秒表。",""),
    ("hypothetical","假如苏岚能从衣袋掏出刻着芒草的黄铜秒表，她就不会迟到。",""),
    ("new_common","苏岚打开新买的铅笔盒。",""),
    ("draft_explanation","苏岚刚拿回刻着芒草的黄铜秒表。"+USE,""),
])
def test_d02_each_resolved_or_unbound_draft_actual_review_and_no_confirmed_mutation(client,session_factory,monkeypatch,case,draft,later):
    on(monkeypatch)
    p,path,target=make_book(client,[OLD]+([later] if later else []))
    snapshot=project_snapshot(session_factory,p,target)
    assert snapshot[0]=="" and not snapshot[4]
    calls=capture(monkeypatch,[draft])
    r=client.post(f"/api/v1/nodes/{target}/content:generate",json={"preview":True,"instruction":WAIT})
    assert r.status_code==200,r.text
    result=r.json()
    assert [x[0] for x in calls]==["W","V"]
    assert result["content"]==draft and not result["quality"]["blocked"] and result["quality"]["rewrite_rounds"]==0
    assert not any("前文是否已取回" in n or "本稿再次使用相关物件" in n for n in result["quality"]["notes"])
    history=review_comparison(calls[-1][1]["user"])
    assert draft in calls[-1][1]["user"]
    if case=="returned":
        assert RETURN in history and OLD in history
    elif case=="draft_explanation":
        assert "苏岚刚拿回刻着芒草的黄铜秒表。" not in history
    # Existence of the exact old passage in a warning is not evidence that a
    # draft-created return entered the ledger or became past material.
    assert project_snapshot(session_factory,p,target)==snapshot


def test_d04_hard_rewrite_with_two_distinct_soft_queries_and_duplicate_query(client,session_factory,monkeypatch):
    on(monkeypatch)
    a="江舟把鱼纹铜怀表交给妹妹保管。"
    b="白榆把白瓷小瓶交给舅父保管。"
    p,path,target=make_book(client,[a,b])
    from app.models import Project
    with session_factory() as db:
        project=db.get(Project,p); origin=db.get(Node,path[0])
        dead,*_=ledger.write_fact(db,project,origin,{"subject_type":"character","subject_name":"老周",
              "predicate":"状态","value":"已死亡","confidence":"fact"},source="author")
        db.commit()
    snapshot=project_snapshot(session_factory,p,target)
    one="江舟从衣袋掏出鱼纹铜怀表。"
    two="白榆从挎包取出白瓷小瓶。"
    repeat="江舟打开鱼纹铜怀表。"
    revised=one+two+repeat
    initial="老周推门走进来。"+revised
    def warnings(kw):
        return {"findings":[
            dict(rule_id="semantic.fact_loss",severity="WARN",excerpt=one,source_quote=a,
                 reason="待核转交",suggestion="必须和解。"),
            dict(rule_id="semantic.fact_loss",severity="WARN",excerpt=two,source_quote=b,
                 reason="待核转交",suggestion="禁止回乡。"),
            dict(rule_id="semantic.fact_loss",severity="WARN",excerpt=repeat,source_quote=a,
                 reason="重复待核转交",suggestion="必须交代所有旧事。"),
        ]}
    calls=capture(monkeypatch,[initial,revised],warnings)
    r=client.post(f"/api/v1/nodes/{target}/content:generate",json={"preview":True,"instruction":WAIT})
    assert r.status_code==200,r.text
    result=r.json(); q=result["quality"]
    assert result["content"]==revised and not q["blocked"]
    assert [kind for kind,_ in calls]==["W","W","V"]
    assert q["conflict_rounds"]==1 and q["lint_rounds"]==0
    rewrite=calls[1][1]["user"]
    assert "已死亡" in rewrite and "老周推门走进来。" in rewrite
    assert all(phrase not in rewrite for phrase in ("前文是否已取回","本稿再次使用相关物件","必须和解","禁止回乡","必须交代所有旧事"))
    history=review_comparison(calls[2][1]["user"])
    assert a in history and b in history
    notes=[s for s in q["notes"] if "前文是否已取回" in s]
    assert sum("鱼纹铜怀表" in s for s in notes)==1
    assert sum("白瓷小瓶" in s for s in notes)==1
    assert not any(phrase in json.dumps(q,ensure_ascii=False) for phrase in ("必须和解","禁止回乡","必须交代所有旧事"))
    assert project_snapshot(session_factory,p,target)==snapshot


def test_a01_explicit_writer_selected_material_is_independently_in_review(client,session_factory,monkeypatch):
    on(monkeypatch)
    p,path,target=make_book(client,[OLD])
    calls=capture(monkeypatch,[USE])
    r=client.post(f"/api/v1/nodes/{target}/content:generate",json={"preview":True,"instruction":USE})
    assert r.status_code==200,r.text
    assert [k for k,_ in calls]==["W","V"]
    assert OLD in calls[0][1]["user"]
    assert OLD in review_comparison(calls[1][1]["user"])
    # W and V have distinct purposes; no extra request.
    assert not r.json()["quality"]["blocked"]


def test_a03_long_internal_audit_does_not_remove_http_limit(client,session_factory,monkeypatch):
    on(monkeypatch)
    p,path,target=make_book(client,[OLD]); calls=capture(monkeypatch,[])
    r=client.post(f"/api/v1/nodes/{target}/content:audit",json={"content":"字"*20001})
    assert r.status_code==422 and calls==[],r.text


def test_a06_same_version_material_text_change_invalidates_review_cache(world,probe):
    ctx=context(facts=[fact("铜铃","铁",i="attr")]);draft="铜铃的材质是铁。"
    a=run(world,ctx,draft,reuse=True)
    assert run(world,ctx,draft,reuse=True)==a and len(probe[1])==1
    previous=ctx.checks_history
    new=fact("铜铃","陶",i="attr")
    # Preserve project/target/scope/fingerprint stamp and fact row IDs. Only
    # material changes; it must miss regardless of mistaken same-generation metadata.
    ctx.checks_history=prepare_history(previous.passages,[new],previous.recent_ids)
    result=run(world,ctx,draft,reuse=True)
    assert len(probe[1])==2
    assert "铜铃｜材质：陶" in probe[1][-1][1]["user"]
    assert "铜铃｜材质：铁" not in review_comparison(probe[1][-1][1]["user"])
    assert run(world,ctx,draft,reuse=True)==result and len(probe[1])==2

def test_a06_same_second_target_plan_changes_and_author_input_never_reuse_old_review(client,session_factory,monkeypatch):
    from datetime import datetime,timezone
    from app import models
    class FixedClock(datetime):
        @classmethod
        def now(cls,tz=None):
            return cls(2026,12,29,10,46,11,tzinfo=timezone.utc)
    monkeypatch.setattr(models,"datetime",FixedClock)
    on(monkeypatch)
    p=client.post("/api/v1/projects",json={"title":"旧售票厅"}).json()["id"]
    old=chapter(client,p,None,0,OLD)
    r=client.post(f"/api/v1/projects/{p}/nodes",json={"title":"甲班列车","summary":"去往码头","core":"读取时刻表",
        "parent_id":old,"content":""})
    assert r.status_code==201,r.text
    n=r.json()["id"]
    assert client.post(f"/api/v1/nodes/{n}/select").status_code==200
    with session_factory() as db:
        node=db.get(Node,n);stamp=node.updated_at;generation=node.content_generation
    calls=capture(monkeypatch,[])
    body={"content":USE}; url=f"/api/v1/nodes/{n}/content:audit"
    expected=0
    def verify(payload):
        nonlocal expected
        first=client.post(url,json=payload);second=client.post(url,json=payload)
        assert first.status_code==second.status_code==200,(first.text,second.text)
        assert first.json()==second.json() and first.json()["quality"]["review_complete"]
        expected+=1
        assert len(calls)==expected and all(k=="V" for k,_ in calls)
    verify(body)
    for field,value in (("summary","去往桥头"),("core","读取温度表"),("title","乙班列车")):
        patch=client.patch(f"/api/v1/nodes/{n}",json={field:value})
        assert patch.status_code==200,patch.text
        with session_factory() as db:
            node=db.get(Node,n)
            assert getattr(node,field)==value and node.updated_at==stamp and node.content_generation==generation
        verify(body)
    verify({**body,"instruction":"只写窗边雨声。"})
    verify({**body,"instruction":"只写车轮声音。"})
    verify({**body,"instruction":"只写车轮声音。","included_sources":[]})
    assert OLD not in calls[-1][1]["user"] and not any(k=="W" for k,_ in calls)

def test_a02_real_mixed_versioned_pressure_keeps_full_local_rules_and_bounded_v(client,session_factory,monkeypatch):
    """2,050 unrelated, real version identities plus authored relevant/current state."""
    from app.models import Project, LedgerStateChange
    from app.path_service import compute_path_to_node
    from app.routers import tree
    on(monkeypatch)
    p,path,target=make_book(client,[OLD,"院外的钟已经停摆。"])
    secret="静翎密信的旧登记密码"
    with session_factory() as db:
        project=db.get(Project,p); origin=db.get(Node,path[0]); later=db.get(Node,path[1])
        recovered,_=ledger.write_event(db,project,origin,{"kind":"foreshadow","description":secret,
            "keywords":["旧密函"],"state":"planted"},source="author")
        ledger.write_event(db,project,later,{"id":recovered.id,"kind":"foreshadow","description":secret,
            "keywords":["旧密函"],"state":"recovered"},source="author")
        ledger.write_fact(db,project,origin,{"subject_type":"character","subject_name":"老周",
            "predicate":"状态","value":"已死亡","confidence":"fact"},source="author")
        records=[]
        for i in range(1850):
            records.append(("fact",NarrativeFact(project_id=p,subject_type="world",
                subject_name=f"旁支档案{i:04d}",predicate="记录",value="独立仓库清点完毕，货签保持整齐。",
                valid_from_node=origin.id,source="author",confidence="fact")))
        for i in range(100):
            records.append(("relation",CharacterRelation(project_id=p,a_name=f"仓工甲{i:03d}",
                b_name=f"仓工乙{i:03d}",surface="仓库邻班",valid_from_node=origin.id)))
        for i in range(100):
            records.append(("event",NarrativeEvent(project_id=p,kind="payoff",state="planted",
                description=f"旁支箱号{i:03d}待清点",keywords_json=json.dumps([f"旁支箱号{i:03d}"],ensure_ascii=False),
                planted_node=origin.id)))
        records.extend((
            ("fact",NarrativeFact(project_id=p,subject_type="prop",subject_name="黄铜秒表",
                predicate="材质",value="黄铜",valid_from_node=origin.id,source="author",confidence="fact")),
            ("relation",CharacterRelation(project_id=p,a_name="苏岚",b_name="袁柯",surface="同班同事",
                valid_from_node=origin.id)),
            ("event",NarrativeEvent(project_id=p,kind="payoff",state="planted",
                description="候船时差尚待查明",keywords_json='["港口钟声"]',planted_node=origin.id)),
        ))
        # Bulk initial seeding uses actual persisted ORM rows and the same
        # author-version payload shape as ledger._record, not fake review state.
        db.add_all([row for _,row in records]);db.flush()
        db.add_all([LedgerStateChange(project_id=p,kind=kind,entry_id=row.id,scope_node=origin.id,
                    source="author",snapshot_json=json.dumps(ledger._snapshot(row),ensure_ascii=False))
                    for kind,row in records]);db.commit()
        effective=ledger.collect_valid(db,p,compute_path_to_node(db,project,db.get(Node,target)),
                                       target,phase="before",include_recovered=True)
        assert [len(group) for group in effective]==[1852,101,102]
        assert all(getattr(row,"_resolved_seq",0)>0 for group in effective for row in group)
        assert any(e.id==recovered.id and e.state=="recovered" for e in effective[2])
    normal="苏岚取出黄铜秒表，袁柯听见港口钟声。"
    blocked="老周推门进来。苏岚又提到旧密函。"+normal
    local=[]; original=tree.audit_draft
    def audit(*a,**kw):
        result=original(*a,**kw)
        local.append(tuple((item.rule_id,item.severity,item.ledger_entry) for item in result))
        return result
    monkeypatch.setattr(tree,"audit_draft",audit)
    calls=capture(monkeypatch,[normal,blocked,blocked,blocked])
    url=f"/api/v1/nodes/{target}/content:generate"
    first=client.post(url,json={"preview":True,"instruction":WAIT})
    assert first.status_code==200 and first.json()["content"]==normal,first.text
    q=first.json()["quality"]
    assert not q["blocked"] and q["rewrite_rounds"]==0
    assert [k for k,_ in calls]==["W","V"]
    comparison=review_comparison(calls[1][1]["user"])
    assert all(s in comparison for s in ("黄铜秒表｜材质：黄铜","同班同事","候船时差尚待查明",OLD)),comparison
    assert len(comparison)+len("【历史对照】")<=4000
    assert q["comparison_chars"]<=4000 and "旁支档案" not in comparison and "仓工甲" not in comparison
    assert "旁支箱号" not in comparison and secret not in first.text
    local.clear();calls.clear()
    second=client.post(url,json={"preview":True,"instruction":WAIT})
    assert second.status_code==200 and second.json()["quality"]["blocked"],second.text
    assert [k for k,_ in calls]==["W","W","W"]
    assert any(any(rule=="ledger.foreshadow_replant" and secret in entry for rule,_,entry in result) for result in local)
    assert any(any(severity=="error" and "已死亡" in entry for _,severity,entry in result) for result in local)
    assert all(secret not in kw["system"]+kw["user"] for _,kw in calls)
    assert secret not in second.text
    with session_factory() as db:
        assert not db.get(Node,target).content
