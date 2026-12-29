"""Independent regressions for shared state; entirely synthetic."""
import pytest
from sqlalchemy import select
from app.errors import AppError
from app.llm.ledger_extraction import validate_confirmed_extraction
from app.models import NarrativeFact, LedgerStateChange, Project, Node
from app.services import ledger
from sqlalchemy import text
from sqlalchemy.orm import Session
from app.models import Base, LedgerSyncJob
from app.services import content_save
from app.llm.ledger_extraction import ExtractionOutcome
from app.db import create_engine_for, init_db




@pytest.mark.parametrize("body", [
    "林默不在码头。", "有人说林默在码头。", "林默没去码头。",
    "林默或许在码头。", "林默说明天到码头。",
    "如果林默在码头，大家就出发。", "林默自称在码头。",
])
def test_v02_negative_claims_never_become_confirmed_state(body):
    data = {"facts": [{"subject_name": "林默", "predicate": "location", "value": "码头", "evidence": body}]}
    with pytest.raises(AppError) as caught:
        validate_confirmed_extraction(data, body, strict=True)
    assert caught.value.code == "LEDGER_EVIDENCE_UNCERTAIN"
    assert validate_confirmed_extraction(data, body, strict=False)["facts"] == [None]


@pytest.mark.parametrize("body", [
    "林默在码头。", "林默站在码头，看着明天的航班表。",
    "林默拿着木匣，在码头等人。",
])
def test_v02_actual_claim_not_blocked_by_unrelated_temporal_modifier(body):
    parsed = validate_confirmed_extraction(
        {"facts": [{"subject_name": "林默", "predicate": "location", "value": "码头", "evidence": body}]},
        body, strict=True)
    assert parsed["facts"][0]["evidence_start"] == 0


def test_s03_author_moves_effective_date_reloaded(client, session_factory):
    pid, ids = tree(client, 5)
    with session_factory() as db:
        project = db.get(Project, pid)
        item = ledger.create_entry(db, project, "fact", {"subject_name": "萧宁", "predicate": "location", "value": "小镇",
                                   "valid_from_node": ids[2]}, node=db.get(Node, ids[3]))
        fid = item.id
        db.commit()
    with session_factory() as db:
        ledger.update_entry(db, pid, "fact", fid, {"valid_from_node": ids[1]}, node_id=ids[3])
        db.commit()
    with session_factory() as db:
        assert [[len(ledger.collect_valid(db,pid,[],i,phase=phase)[0]) for i in ids] for phase in ("before","after")] == [[0,1,1,1,1]] * 2
        assert db.get(NarrativeFact,fid).valid_from_node == ids[1]


def test_s04_strict_batch_scope_rejects_without_any_side_effect(client, session_factory):
    pid, ids = tree(client, 2)
    sibling = client.post(f"/api/v1/projects/{pid}/nodes", json={"title":"旁支", "summary":"旁支描述", "parent_id":ids[0]}).json()["id"]
    with session_factory() as db:
        project, node = db.get(Project,pid), db.get(Node,ids[1])
        with pytest.raises(AppError):
            ledger.apply_extraction(db,project,node,{"facts":[{"subject_name":"甲","predicate":"location","value":"河岸"}],
                "relations":[{"a_name":"甲","b_name":"乙","valid_from_node":sibling,"surface":"朋友"}]})
        assert not db.scalars(select(NarrativeFact)).all()
        assert not db.scalars(select(LedgerStateChange)).all()


def tree(client, count=4, old='海面平静。'):
    pid=client.post('/api/v1/projects',json={'title':'验收样本'}).json()['id']
    ids=[]
    for n in range(count):
        resp=client.post('/api/v1/projects/'+pid+'/nodes',json={'title':'场景'+str(n),'summary':'海上','parent_id':ids[-1] if ids else None, 'content':old})
        assert resp.status_code==201,resp.text
        ids.append(resp.json()['id'])
    return pid,ids

def test_cutoff(client,session_factory):
    pid,ids=tree(client)
    with session_factory() as db:
        p=db.get(Project,pid)
        ledger.create_entry(db,p,'relation',dict(a_name='白石',b_name='青松',surface='师徒',valid_from_node=ids[1],valid_to_node=ids[3]),node=db.get(Node,ids[3]))
        db.commit()
    with session_factory() as db:
        path=[db.get(Node,i) for i in ids]
        a=[[len(ledger.collect_valid(db,pid,path,i,phase=ph)[1]) for i in ids] for ph in ('before','after')]
    print('S03 relation before/after',a)
    assert a==[[0,1,1,0]]*2



def test_mixed(client,session_factory,monkeypatch):
    pid,ids=tree(client,2)
    sibling=client.post('/api/v1/projects/'+pid+'/nodes',json={'title':'旁支','summary':'路人','parent_id':ids[0]}).json()['id']
    txt='林诚把玉牌放回口袋。'
    def model(**kw):
        return ExtractionOutcome({'facts':[dict(subject_type='character',subject_name='林诚',predicate='owns',value='玉牌',confidence='fact',evidence=txt)],'relations':[],'events':[dict(kind='foreshadow',state='planted',description='玉牌来历',evidence=txt,planned_reveal_node=sibling)]},attempts=1)
    monkeypatch.setattr(content_save,'run_ledger_extraction',model)
    r=client.patch('/api/v1/nodes/'+ids[1],json={'content':txt,'ledger_sync':'gate','idempotency_key':'scope-probe'})
    with session_factory() as db:
        state=(r.status_code,db.get(Node,ids[1]).content,db.scalars(select(NarrativeFact.value)).all(),db.scalars(select(LedgerSyncJob.status)).all())
    print('S04 mixed gate',state)
    assert state[0]>=400 and state[1]=='海面平静。' and not state[2]



def test_orphan(tmp_path):
    engine=create_engine_for('sqlite:///'+str(tmp_path/'old.db'))
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        p=Project(title='旧版');db.add(p);db.flush()
        root=Node(project_id=p.id,title='根',summary='序');db.add(root);db.flush()
        side=Node(project_id=p.id,parent_id=root.id,title='支线',summary='支');db.add(side);db.flush()
        pid,rid,sid=p.id,root.id,side.id
        db.add(NarrativeFact(project_id=pid,subject_type='character',subject_name='林诚',predicate='location',value='废弃支线的码头',valid_from_node=sid,source='author'))
        db.commit()
    with engine.begin() as conn:
        conn.execute(text('DROP TABLE ledger_state_changes'))
        for table,col in [('nodes','content_generation'),('node_summaries','content_generation'),('ledger_sync_jobs','content_generation'),('ledger_sync_jobs','claim_token')]:
            conn.execute(text(f'ALTER TABLE {table} DROP COLUMN {col}'))
        conn.execute(text("INSERT INTO app_config(key,value) VALUES ('schema_version','8')"))
        conn.execute(text('DELETE FROM nodes WHERE id=:sid'),{'sid':sid})
        assert conn.execute(text('SELECT valid_from_node FROM narrative_facts')).one()[0] is None
    init_db(engine);init_db(engine)
    with Session(engine) as db:
        row=db.scalar(select(LedgerStateChange))
        vals=[v.value for v in ledger.collect_valid(db,pid,[db.get(Node,rid)],rid,phase='before')[0]]
        print('S06 deleted old source -> root',row.scope_node,row.quarantine_reason,vals)
    engine.dispose()
    assert vals==[]


def test_s03_cutoff_and_start_correction_does_not_reveal_branch_update(client,session_factory):
    pid, ids=tree(client,4)
    branch=client.post(f"/api/v1/projects/{pid}/nodes",json={"title":"乙支","summary":"乙支","parent_id":ids[2]}).json()["id"]
    with session_factory() as db:
        rel=ledger.create_entry(db,db.get(Project,pid),"relation",{"a_name":"明英","b_name":"小华","known_by":{"读者":False},"valid_from_node":ids[2]},node=db.get(Node,ids[3]))
        rid=rel.id
        ledger.update_entry(db,pid,"relation",rid,{"known_by":{"读者":True},"surface":"私下相认"},node_id=ids[3])
        db.commit()
    with session_factory() as db:
        ledger.update_entry(db,pid,"relation",rid,{"valid_from_node":ids[1]},node_id=ids[3])
        db.commit()
    with session_factory() as db:
        def view(ch):
            rows=ledger.collect_valid(db,pid,[],ch)[1]
            return [(r.surface,r.known_by_json,r.valid_from_node) for r in rows]
        assert view(ids[0])==[]
        assert view(ids[1])==[(None,'{"读者": false}',ids[1])]
        assert view(ids[2])==[(None,'{"读者": false}',ids[1])]
        assert view(ids[3])==[("私下相认",'{"读者": true}',ids[1])]
        assert view(branch)==[(None,'{"读者": false}',ids[1])]
    with session_factory() as db:
        ledger.update_entry(db,pid,"relation",rid,{"valid_from_node":ids[2]},node_id=ids[3])
        db.commit()
    with session_factory() as db:
        assert ledger.collect_valid(db,pid,[],ids[1])[1]==[]
        assert ledger.collect_valid(db,pid,[],branch)[1][0].valid_from_node==ids[2]


def test_s06_v10_quarantine_and_explicit_author_confirmation(client,session_factory):
    import json
    from app import migrations
    pid, ids=tree(client,2)
    with session_factory() as db:
        p=db.get(Project,pid)
        genuine=ledger.write_fact(db,p,None,{"subject_name":"风向","predicate":"rule","value":"东风"},source="author")[0]
        lost=ledger.write_fact(db,p,None,{"subject_name":"旧驿站","predicate":"location","value":"未核来源"},source="author")[0]
        gid,lid=genuine.id,lost.id
        change=db.scalar(select(LedgerStateChange).where(LedgerStateChange.entry_id==lid))
        data=json.loads(change.snapshot_json)
        del data["_scope_explicit"]
        change.snapshot_json=json.dumps(data,ensure_ascii=False)
        db.commit()
    with session_factory() as db:
        # Simulate rows already incorrectly mapped before release. The existing
        # v10 legacy record has no proof; the positive marker is the paired case.
        migrations._v11_ledger_scope_proof(db.connection())
        migrations._v11_ledger_scope_proof(db.connection())
        db.commit()
    with session_factory() as db:
        assert [f.id for f in ledger.collect_valid(db,pid,[],ids[0])[0]]==[gid]
        old=db.scalar(select(LedgerStateChange).where(LedgerStateChange.entry_id==lid))
        assert old.quarantine_reason=="legacy_ambiguous_author_scope"
        old_seq=old.seq
    pending=client.get(f"/api/v1/projects/{pid}/ledger",params={"node_id":ids[1]}).json()["pending_review"]
    assert len(pending)==1 and pending[0]["id"]==lid and pending[0]["can_confirm"]
    # Confirm a missing origin specifically at a known chapter, not globally.
    response=client.post(f"/api/v1/projects/{pid}/ledger:resolve",json={"id":lid,"kind":"fact","action":"confirm_origin_here","node_id":ids[1]})
    assert response.status_code==200,response.text
    assert response.json()["pending_review"]==[]
    with session_factory() as db:
        assert [f.id for f in ledger.collect_valid(db,pid,[],ids[0])[0]]==[gid]
        assert {f.id for f in ledger.collect_valid(db,pid,[],ids[1])[0]}=={gid,lid}
        assert db.get(LedgerStateChange,old_seq).quarantine_reason=="legacy_ambiguous_author_scope"
        assert db.get(NarrativeFact,lid).value=="未核来源"


def test_s05_same_name_distinct_people_and_multiple_possessions_combined(db_session):
    p=Project(title="同名与多值")
    db_session.add(p);db_session.flush()
    root=Node(project_id=p.id,title="根章",summary="雨夜")
    db_session.add(root);db_session.flush()
    for ident,value in [("person-A","西岸旅店"),("person-B","东岸")]:
        ledger.write_fact(db_session,p,root,{"subject_type":"character","subject_name":"林舟","subject_id":ident,
                           "predicate":"location","value":value},source="author")
        for possession in ("罗盘","木箱"):
            ledger.write_fact(db_session,p,root,{"subject_type":"character","subject_name":"林舟","subject_id":ident,
                               "predicate":"owns","value":possession,"multi_value":True},source="author")
    ledger.write_fact(db_session,p,root,{"subject_type":"character","subject_name":"林舟","subject_id":"person-A",
                       "predicate":"location","value":"不确定地点","confidence":"inferred"})
    db_session.commit()
    facts=ledger.collect_valid(db_session,p.id,[],root.id)[0]
    assert {(f.subject_id,f.value) for f in facts}=={
        ("person-A","西岸旅店"),("person-A","罗盘"),("person-A","木箱"),
        ("person-B","东岸"),("person-B","罗盘"),("person-B","木箱")}


def test_v02_legitimate_explicit_negative_fact_preserved():
    body="林默左腕骨折，不能提重物。"
    data={"facts":[{"subject_name":"林默","predicate":"physical_limit","value":"不能提重物","evidence":body}]}
    assert validate_confirmed_extraction(data,body,strict=True)["facts"][0]["value"]=="不能提重物"


def test_s04_direct_write_rejects_wrong_scope_and_cross_project_entity(client,session_factory):
    from app.models import SettingItem
    pid,ids=tree(client,2);other,_=tree(client,1)
    with session_factory() as db:
        p=db.get(Project,pid);node=db.get(Node,ids[1])
        item=SettingItem(project_id=other,type="character",name="异项目实体")
        db.add(item);db.flush()
        for payload in ({"valid_from_node":ids[0]}, {"subject_id":item.id}):
            with pytest.raises(AppError) as caught:
                ledger.write_fact(db,p,node,{"subject_name":"林默","predicate":"location","value":"码头",**payload})
            assert caught.value.code=="LEDGER_INVALID_SCOPE"
        assert not db.scalars(select(NarrativeFact)).all()


def test_s06_v10_real_startup_and_backup_restore_remap(tmp_path):
    import json
    import sqlite3
    from app import migrations
    from app.models import CharacterRelation
    db_path=tmp_path/"v10.db"
    engine=create_engine_for("sqlite:///"+str(db_path))
    init_db(engine)
    with Session(engine) as db:
        p=Project(title="合成旧版")
        db.add(p);db.flush()
        root=Node(project_id=p.id,title="根",summary="根")
        db.add(root);db.flush()
        a=Node(project_id=p.id,title="甲",parent_id=root.id,summary="甲")
        b=Node(project_id=p.id,title="乙",parent_id=root.id,summary="乙")
        db.add_all([a,b]);db.flush()
        good=ledger.write_fact(db,p,None,{"subject_name":"世界","predicate":"rule","value":"有明确全局证据"},source="author")[0]
        lost=ledger.write_fact(db,p,None,{"subject_name":"世界","predicate":"location","value":"未知旧位置"},source="author")[0]
        change=db.scalar(select(LedgerStateChange).where(LedgerStateChange.entry_id==lost.id))
        data=json.loads(change.snapshot_json);del data["_scope_explicit"];change.snapshot_json=json.dumps(data,ensure_ascii=False)
        relation=ledger.write_relation(db,p,a,{"a_name":"丁","b_name":"戊","surface":"旁支关系"},source="author")[0]
        version=db.scalar(select(LedgerStateChange).where(LedgerStateChange.entry_id==relation.id))
        invalid=json.loads(version.snapshot_json);invalid["valid_to_node"]=b.id;version.snapshot_json=json.dumps(invalid,ensure_ascii=False)
        ids,pid,rid,gid,lid,relid=(a.id,b.id),p.id,root.id,good.id,lost.id,relation.id
        db.commit()
    # Downgrade ONLY the migration bookkeeping of this test-created synthetic
    # v10-compatible schema; v11 added no columns. No real DB touched.
    with engine.begin() as conn:
        conn.execute(text("DELETE FROM applied_migrations WHERE version=11"))
        conn.execute(text("UPDATE app_config SET value='10' WHERE key='schema_version'"))
        assert migrations.current_version(conn)==10
    backup=tmp_path/"before-v11.db"
    with sqlite3.connect(db_path) as src,sqlite3.connect(backup) as dst: src.backup(dst)
    for target in (engine,create_engine_for("sqlite:///"+str(backup))):
        init_db(target);init_db(target)
        with Session(target) as db:
            assert [f.id for f in ledger.collect_valid(db,pid,[],rid)[0]]==[gid]
            assert {r.entry_id:r.quarantine_reason for r in db.scalars(select(LedgerStateChange))}=={
                gid:None,lid:"legacy_ambiguous_author_scope",relid:"legacy_cross_branch"}
            assert db.get(NarrativeFact,lid).value=="未知旧位置"
            assert db.get(CharacterRelation,relid).surface=="旁支关系"
        with target.connect() as conn:
            assert migrations.current_version(conn)==11
            assert conn.execute(text("PRAGMA foreign_key_check")).all()==[]
        target.dispose()


def test_s05_model_cannot_duplicate_or_arbitrarily_merge_ambiguous_event(db_session):
    p=Project(title="同描述两事件");db_session.add(p);db_session.flush()
    root=Node(project_id=p.id,title="根章",summary="两只铃");db_session.add(root);db_session.flush()
    child=Node(project_id=p.id,title="续章",summary="调查铃",parent_id=root.id);db_session.add(child);db_session.flush()
    common={"kind":"foreshadow","description":"铃的来历","state":"planted"}
    first,_=ledger.write_event(db_session,p,root,{**common,"related":["小甲"],"keywords":["铜铃"]},source="author")
    second,_=ledger.write_event(db_session,p,root,{**common,"related":["小乙"],"keywords":["银铃"]},source="author")
    ids={first.id,second.id}
    db_session.commit()
    result=ledger.apply_extraction(db_session,p,child,{"events":[{**common,"state":"recovered"}]})
    events=ledger.collect_valid(db_session,p.id,[],child.id,include_recovered=True)[2]
    print("S05 ambiguous event:",result["events"],[(e.id,e.state) for e in events])
    assert result["events"]=={"created":0,"updated":0,"skipped":1}
    assert {e.id for e in events}==ids and all(e.state=="planted" for e in events)
    # Exact independent identity metadata uniquely selects the first event;
    # the other remains, and an explicit stable ID can still recover it later.
    result=ledger.apply_extraction(db_session,p,child,{"events":[{**common,"state":"recovered","related":["小甲"],"keywords":["铜铃"]}]})
    assert result["events"]=={"created":0,"updated":1,"skipped":0}
    states={e.id:e.state for e in ledger.collect_valid(db_session,p.id,[],child.id,include_recovered=True)[2]}
    assert states=={first.id:"recovered",second.id:"planted"}
    result=ledger.apply_extraction(db_session,p,child,{"events":[{**common,"state":"recovered","event_id":second.id}]})
    assert result["events"]=={"created":0,"updated":1,"skipped":0}
    assert {e.id:e.state for e in ledger.collect_valid(db_session,p.id,[],child.id,include_recovered=True)[2]}=={
        first.id:"recovered",second.id:"recovered"}
