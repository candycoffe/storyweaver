"""Synthetic state/branch regression; no real model or database."""
from app.models import Project, Node
from app.services import ledger


def test_branch_recovery_is_local(db_session):
    p = Project(title="synthetic")
    db_session.add(p)
    db_session.flush()
    root = Node(project_id=p.id,title="root",summary="")
    db_session.add(root)
    db_session.flush()
    a = Node(project_id=p.id,parent_id=root.id,title="a",summary="")
    b = Node(project_id=p.id,parent_id=root.id,title="b",summary="")
    db_session.add_all([a,b]); db_session.flush()
    event, _ = ledger.write_event(db_session,p,root,{"description":"key","state":"planted"},source="author")
    db_session.flush()
    ledger.resolve_entry(db_session,p.id,"event",event.id,"recover",node_id=a.id)
    db_session.commit()
    assert [len(ledger.collect_valid(db_session,p.id,[root,a],n.id)[2]) for n in [root,a,b]] == [1,0,1]


def test_write_before_excludes_old_target(db_session):
    p = Project(title="synthetic")
    db_session.add(p); db_session.flush()
    root = Node(project_id=p.id,title="root",summary="")
    db_session.add(root); db_session.flush()
    ledger.write_fact(db_session,p,root,{"subject_name":"X","predicate":"location","value":"old"})
    ledger.write_fact(db_session,p,root,{"subject_name":"Y","predicate":"goal","value":"author"},source="author")
    db_session.commit()
    facts,_,_ = ledger.collect_valid(db_session,p.id,[root],root.id,phase="before")
    assert {f.value for f in facts} == {"author"}

def test_branch_knowledge_and_distinct_events(db_session):
    p=Project(title="synthetic");db_session.add(p);db_session.flush()
    root=Node(project_id=p.id,title="r",summary="")
    db_session.add(root);db_session.flush()
    a=Node(project_id=p.id,parent_id=root.id,title="a",summary="")
    b=Node(project_id=p.id,parent_id=root.id,title="b",summary="")
    db_session.add_all([a,b]);db_session.flush()
    rel,_,_=ledger.write_relation(db_session,p,root,{"a_name":"X","b_name":"Y","known_by":{"X":False}},source="author")
    event,_=ledger.write_event(db_session,p,root,{"description":"same","state":"planted"},source="author")
    other,_=ledger.write_event(db_session,p,root,{"description":"same","state":"planted"},source="author")
    assert event.id!=other.id
    ledger.update_entry(db_session,p.id,"relation",rel.id,{"known_by":{"X":True}},node_id=a.id)
    ledger.update_entry(db_session,p.id,"event",event.id,{"keywords":["a"],"planned_reveal_node":a.id},node_id=a.id)
    ledger.update_entry(db_session,p.id,"event",event.id,{"keywords":["b"],"planned_reveal_node":b.id},node_id=b.id)
    db_session.commit();db_session.expire_all()
    aa=ledger.collect_valid(db_session,p.id,[root,b],a.id)
    bb=ledger.collect_valid(db_session,p.id,[root,a],b.id)
    assert '"X": true' in aa[1][0].known_by_json
    assert '"X": false' in bb[1][0].known_by_json
    assert len(aa[2])==len(bb[2])==2
    assert [x.keywords_json for x in aa[2] if x.id==event.id]==['["a"]']
    assert [x.keywords_json for x in bb[2] if x.id==event.id]==['["b"]']


def test_author_creation_period_and_inference(db_session):
    p=Project(title="synthetic");db_session.add(p);db_session.flush()
    path=[]
    for i in range(4):
        n=Node(project_id=p.id,title=str(i),summary="",parent_id=path[-1].id if path else None)
        db_session.add(n);db_session.flush();path.append(n)
    fact=ledger.create_entry(db_session,p,"fact",{"subject_name":"X","predicate":"city","value":"north",
        "valid_from_node":path[1].id,"valid_to_node":path[3].id},node=path[3])
    db_session.commit()
    assert [len(ledger.collect_valid(db_session,p.id,path,n.id)[0]) for n in path]==[0,1,1,0]
    ledger.write_fact(db_session,p,path[2],{"subject_name":"X","predicate":"city","value":"south","confidence":"inferred"})
    db_session.commit()
    assert [x.value for x in ledger.collect_valid(db_session,p.id,path,path[2].id)[0]]==["north"]


def test_legacy_v8_shape_roundtrip(tmp_path,monkeypatch):
    from sqlalchemy import text
    from app.db import create_engine_for,init_db
    from app import migrations
    from app.models import Base
    import sqlite3
    f=tmp_path/"old.db"
    engine=create_engine_for("sqlite:///"+str(f))
    Base.metadata.create_all(engine)
    # Remove exactly the new schema columns/table to synthesize the pre-change shape.
    with engine.begin() as conn:
        conn.execute(text("DROP TABLE ledger_state_changes"))
        for table,col in [("nodes","content_generation"),("node_summaries","content_generation"),("ledger_sync_jobs","content_generation"),("ledger_sync_jobs","claim_token")]:
            conn.execute(text(f"ALTER TABLE {table} DROP COLUMN {col}"))
        conn.execute(text("INSERT INTO app_config(key,value) VALUES ('schema_version','8')"))
        conn.execute(text("INSERT INTO projects(id,title,created_at,updated_at) VALUES ('p','synthetic','1','1')"))
        conn.execute(text("INSERT INTO narrative_facts(id,project_id,subject_type,subject_name,predicate,value,source,created_at,updated_at) VALUES ('f','p','world','x','k','v','author','1','1'),('q','p','world','x','l','v','confirmed_text','1','1')"))
    # Backup truly old contents using the sqlite backup API.
    backup=tmp_path/"backup.db"
    with sqlite3.connect(f) as src,sqlite3.connect(backup) as dst: src.backup(dst)
    import pytest
    original_migrations=migrations.MIGRATIONS
    def interrupted(conn):
        migrations._v9_ledger_state(conn)
        raise RuntimeError("synthetic interruption")
    with monkeypatch.context() as patched:
        patched.setattr(migrations,"MIGRATIONS",[
            migrations.Migration(m.version,m.name,interrupted) if m.version==9 else m
            for m in original_migrations])
        with pytest.raises(RuntimeError,match="synthetic interruption"):
            init_db(engine)
    with engine.connect() as conn:
        assert migrations.current_version(conn)==8
        assert conn.execute(text("SELECT COUNT(*) FROM narrative_facts")).scalar()==2
        assert conn.execute(text("SELECT COUNT(*) FROM ledger_state_changes")).scalar()==0
    init_db(engine);init_db(engine)
    with engine.connect() as conn:
        assert migrations.current_version(conn)==migrations.CURRENT_SCHEMA_VERSION==11
        assert conn.execute(text("SELECT COUNT(*) FROM narrative_facts")).scalar()==2
        assert conn.execute(text("SELECT COUNT(*) FROM ledger_state_changes")).scalar()==2
        assert conn.execute(text("SELECT COUNT(*) FROM ledger_state_changes WHERE quarantine_reason IS NOT NULL")).scalar()==2
        assert dict(conn.execute(text("SELECT entry_id, quarantine_reason FROM ledger_state_changes")).all())=={
            "f":"legacy_ambiguous_author_scope", "q":"legacy_unknown_origin"}
        assert conn.execute(text("PRAGMA foreign_key_check")).all()==[]
    restore=create_engine_for("sqlite:///"+str(backup))
    with restore.connect() as conn:
        assert migrations.current_version(conn)==8
    init_db(restore)
    with restore.connect() as conn:
        assert conn.execute(text("SELECT COUNT(*) FROM ledger_state_changes")).scalar()==2

def test_retcon_author_fact_is_branch_local(db_session):
    from app.services.story_bible import record_retcon_versions,scoped_story_bible
    import json
    p=Project(title="synthetic");db_session.add(p);db_session.flush()
    root=Node(project_id=p.id,title="root",summary="")
    db_session.add(root);db_session.flush()
    a=Node(project_id=p.id,parent_id=root.id,title="a",summary="")
    b=Node(project_id=p.id,parent_id=root.id,title="b",summary="")
    db_session.add_all([a,b]);db_session.flush()
    from app.services.story_bible import STORY_BIBLE_FIELDS
    field=next(iter(STORY_BIBLE_FIELDS))
    record_retcon_versions(db_session,p,a,[field],{field:"old"},{field:"new"})
    p.story_bible_json=json.dumps({field:"new"})
    db_session.commit()
    assert scoped_story_bible(db_session,p,a)[field]=="new"
    assert scoped_story_bible(db_session,p,b)[field]=="old"

def test_distinct_identity_multivalue_and_source_retraction(db_session):
    p=Project(title="synthetic");db_session.add(p);db_session.flush()
    root=Node(project_id=p.id,title="root",summary="",content="one")
    db_session.add(root);db_session.flush()
    a=Node(project_id=p.id,parent_id=root.id,title="a",summary="",content="two")
    db_session.add(a);db_session.flush()
    base={"subject_name":"same","predicate":"status"}
    for ident in ["person1","person2"]:
        ledger.write_fact(db_session,p,root,{**base,"subject_id":ident,"value":ident},source="author")
    for value in ["apple","book"]:
        ledger.write_fact(db_session,p,root,{"subject_name":"same","subject_id":"person1","predicate":"possessions","value":value,"multi_value":True},source="author")
    for node in [root,a]:
        ledger.write_fact(db_session,p,node,{"subject_name":"object","predicate":"color","value":"red","evidence":node.content})
    db_session.commit()
    rows=ledger.collect_valid(db_session,p.id,[],a.id)[0]
    assert {x.value for x in rows}=={"person1","person2","apple","book","red"}
    ledger.invalidate_node_state(db_session,p.id,a.id)
    db_session.commit()
    rows=ledger.collect_valid(db_session,p.id,[],a.id)[0]
    red=next(x for x in rows if x.value=="red")
    assert red.valid_from_node==root.id
    ledger.invalidate_node_state(db_session,p.id,root.id)
    db_session.commit()
    assert "red" not in {x.value for x in ledger.collect_valid(db_session,p.id,[],a.id)[0]}


def test_deleted_cutoff_does_not_revive(db_session):
    from app.path_service import delete_node
    p=Project(title="synthetic");db_session.add(p);db_session.flush()
    root=Node(project_id=p.id,title="root",summary="")
    db_session.add(root);db_session.flush()
    child=Node(project_id=p.id,parent_id=root.id,title="cutoff",summary="")
    db_session.add(child);db_session.flush()
    ledger.create_entry(db_session,p,"fact",{"subject_name":"item","predicate":"v","value":"old","valid_from_node":root.id,"valid_to_node":child.id},node=root)
    db_session.commit()
    delete_node(db_session,child);db_session.commit()
    assert not ledger.collect_valid(db_session,p.id,[],root.id)[0]


def test_author_api_reloads_period_and_clear(client):
    root_url="/api/v1/projects"
    p=client.post(root_url,json={"title":"synthetic"}).json()["id"]
    url=f"{root_url}/{p}"
    ids=[]
    for i in range(4):
        resp=client.post(url+"/nodes",json={"title":str(i),"summary":"synthetic summary","parent_id":ids[-1] if ids else None})
        assert resp.status_code==201,resp.text
        ids.append(resp.json()["id"])
    created=client.post(url+"/ledger:update",json={"kind":"fact","node_id":ids[-1],"data":{"subject_name":"X","predicate":"color","value":"blue","valid_from_node":ids[1],"valid_to_node":ids[3]}})
    assert created.status_code==200,created.text
    rows=[client.get(url+"/ledger",params={"node_id":n}).json()["facts"] for n in ids]
    assert list(map(len,rows))==[0,1,1,0]
    ident=rows[1][0]["id"]
    result=client.post(url+"/ledger:update",json={"kind":"fact","id":ident,"node_id":ids[1],"data":{"valid_to_node":None}})
    assert result.status_code==200,result.text
    reload=client.get(url+"/ledger",params={"node_id":ids[-1]}).json()["facts"]
    assert len(reload)==1 and reload[0]["valid_to_node"] is None

def test_partial_knowledge_roundtrip(client):
    base="/api/v1/projects"
    p=client.post(base,json={"title":"synthetic"}).json()["id"]
    url=f"{base}/{p}"
    node=client.post(url+"/nodes",json={"title":"chapter","summary":"synthetic summary"}).json()["id"]
    resp=client.post(url+"/ledger:update",json={"kind":"relation","node_id":node,"data":{
        "a_name":"A","b_name":"B","true_relation":"secret","known_by":{"A":"部分","B":"unknown","读者":True}}})
    assert resp.status_code==200,resp.text
    known=client.get(url+"/ledger",params={"node_id":node}).json()["relations"][0]["known_by"]
    assert known=={"A":"partial","B":False,"读者":True}
    from app.services.ledger_patch import UpdateKnownByOperation
    patch=UpdateKnownByOperation.model_validate({"relation_id":"x","known_by":{"A":"部分"},"evidence":{"direction_quote":"x","ledger_entry":"x"}})
    assert patch.known_by=={"A":"partial"}

def test_two_sessions_same_chapter_defer_order(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy import select,update
    from app.db import create_engine_for,init_db
    from app.models import LedgerStateChange
    import json
    engine=create_engine_for("sqlite:///"+str(tmp_path/"concurrent.db"))
    init_db(engine);factory=sessionmaker(bind=engine,autoflush=False,expire_on_commit=False)
    with factory() as s:
        p=Project(title="synthetic");s.add(p);s.flush()
        r=Node(project_id=p.id,title="r",summary="");s.add(r);s.flush()
        e,_=ledger.write_event(s,p,r,{"description":"key","state":"planted"},source="author")
        s.commit();pid,nid,eid=p.id,r.id,e.id
    barrier=Barrier(2)
    def worker(reason):
        with factory() as s:
            barrier.wait(timeout=5)
            ledger.resolve_entry(s,pid,"event",eid,"defer",node_id=nid,reason=reason)
            s.commit()
    with ThreadPoolExecutor(2) as pool:
        list(pool.map(worker,["first","second"]))
    with factory() as s:
        changes=list(s.scalars(select(LedgerStateChange).where(LedgerStateChange.entry_id==eid).order_by(LedgerStateChange.seq)))
        assert len(changes)==3
        reason=json.loads(changes[-1].snapshot_json)["defer_reason"]
        s.execute(update(LedgerStateChange).where(LedgerStateChange.entry_id==eid).values(created_at="2020-01-01T00:00:00Z"))
        s.commit()
    with factory() as s:
        rows=ledger.collect_valid(s,pid,[],nid)[2]
        assert len(rows)==1 and rows[0].review_count==2 and rows[0].defer_reason==reason
    engine.dispose()

def test_local_scope_defer_restore_and_deleted_origin(db_session):
    import pytest
    from sqlalchemy import select
    from app.errors import AppError
    from app.models import LedgerStateChange
    from app.path_service import delete_node
    p=Project(title="synthetic");db_session.add(p);db_session.flush()
    root=Node(project_id=p.id,title="root",summary="")
    db_session.add(root);db_session.flush()
    a=Node(project_id=p.id,parent_id=root.id,title="a",summary="")
    b=Node(project_id=p.id,parent_id=root.id,title="b",summary="")
    db_session.add_all([a,b]);db_session.flush()
    event,_=ledger.write_event(db_session,p,root,{"description":"key","state":"planted"},source="author")
    ledger.resolve_entry(db_session,p.id,"event",event.id,"defer",node_id=a.id,reason="next")
    ledger.resolve_entry(db_session,p.id,"event",event.id,"defer",node_id=a.id,reason="next")
    assert ledger.collect_valid(db_session,p.id,[],a.id)[2][0].review_count==1
    assert ledger.collect_valid(db_session,p.id,[],b.id)[2][0].review_count==0
    ledger.resolve_entry(db_session,p.id,"event",event.id,"recover",node_id=a.id)
    ledger.resolve_entry(db_session,p.id,"event",event.id,"replan",node_id=a.id)
    assert ledger.collect_valid(db_session,p.id,[],a.id)[2][0].state=="planned"
    local,_,_=ledger.write_fact(db_session,p,a,{"subject_name":"item","predicate":"type","value":"local"},source="author")
    db_session.commit()
    before=len(list(db_session.scalars(select(LedgerStateChange))))
    # Ordinary invalid field association in local synthetic data: rejected,
    # no partial state; valid scope elsewhere remains unchanged.
    with pytest.raises(AppError):
        ledger.update_entry(db_session,p.id,"event",event.id,{"planned_reveal_node":b.id},node_id=a.id)
    db_session.rollback()
    assert len(list(db_session.scalars(select(LedgerStateChange))))==before
    assert ledger.collect_valid(db_session,p.id,[],b.id)[2][0].state=="planted"
    delete_node(db_session,a);db_session.commit()
    assert not ledger.collect_valid(db_session,p.id,[],root.id)[0]
    assert not ledger.collect_valid(db_session,p.id,[],b.id)[0]
    assert any(row.entry_id==local.id for row in db_session.scalars(select(LedgerStateChange)))
