"""Independent review. Run in an isolated copy with the existing test fixtures and Fake only."""
import pytest
from sqlalchemy import select,text
from app.services import ledger,content_save
from app.models import Project,Node,LedgerSyncJob,NarrativeFact,NarrativeEvent,LedgerStateChange,Base
from app.llm.ledger_extraction import ExtractionOutcome
from app.db import create_engine_for,init_db
from sqlalchemy.orm import Session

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

def test_duplicate(client,session_factory):
    txt='林诚发觉断剑来历成谜。'
    pid,ids=tree(client,1,txt)
    patch={'operations':[{'type':'add_event','kind':'foreshadow','description':'断剑来历的伏笔','keywords':['断剑','来历'],'related':['林诚'],'state':'planned','evidence':{'direction_quote':'写一个断剑伏笔','ledger_entry':'暂无台账'}}],'summary':'把断剑收进抽屉写成伏笔'}
    payload=dict(content=txt,ledger_sync='background',ledger_patch=patch,idempotency_key='same-content-probe')
    url=f'/api/v1/nodes/{ids[-1]}'
    outcomes=[]
    for _ in range(2):
        r=client.patch(url,json=payload)
        assert r.status_code==200,r.text
        with session_factory() as db:
            outcomes.append((r.status_code,len(db.scalars(select(NarrativeEvent)).all()),len(db.scalars(select(LedgerSyncJob)).all())))
    print('V04 same payload replay (HTTP,events,jobs)',outcomes)
    assert outcomes[1][1]==outcomes[0][1]==1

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

def test_supersede(client,session_factory):
    pid,ids=tree(client,2)
    with session_factory() as db:
        item=ledger.write_fact(db,db.get(Project,pid),db.get(Node,ids[0]),dict(subject_type='character',subject_name='老周',predicate='location',value='渡口'),source='author')[0]
        db.commit()
        fid=item.id
    patch={'operations':[{'type':'supersede_fact','target_fact_id':fid,'evidence':{'direction_quote':'老周去别处','ledger_entry':'老周｜地点：渡口'}}],'summary':'老周离开渡口'}
    r=client.patch('/api/v1/nodes/'+ids[1],json={'content':'老周离开渡口。','ledger_sync':'background','ledger_patch':patch,'idempotency_key':'bg-test'})
    assert r.status_code==200,r.text
    with session_factory() as db:
        jobs=db.scalars(select(LedgerSyncJob)).all()
        j=jobs[-1]
        print('V03 supersede',r.status_code,[(k,v) for k,v in vars(j).items() if 'error' in k or k=='status'])
        assert j.status=='succeeded'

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
@pytest.mark.parametrize('strategy',['legacy','candidate'])
@pytest.mark.parametrize('add',[False,True])
def test_audit_patch(add,strategy,client,session_factory,monkeypatch):
    from app.config import get_settings
    from app.llm.providers import FakeProvider
    from app.llm.base import LLMResult
    if hasattr(get_settings(),'continuation_strategy'): monkeypatch.setattr(get_settings(),'continuation_strategy',strategy,raising=False)
    pid,ids=tree(client,2)
    with session_factory() as db:
        fact=ledger.write_fact(db,db.get(Project,pid),db.get(Node,ids[0]),dict(subject_type='character',subject_name='小周',predicate='location',value='琥珀渡口'),source='author')[0]
        db.commit()
        fid=fact.id
    assert client.post('/api/v1/nodes/'+ids[1]+'/select').status_code==200
    t=[];j=[]
    def write(self,*,system,user,**kw):
        t.append(user)
        return LLMResult(text='小周拿起一只木杯，走向窗边。',model=self.model)
    orig=FakeProvider.generate_json
    def check(self,*,task,user,**kw):
        if task=='semantic_audit':j.append(user)
        return orig(self,task=task,user=user,**kw)
    monkeypatch.setattr(FakeProvider,'generate_text',write)
    monkeypatch.setattr(FakeProvider,'generate_json',check)
    note='小周到别处'
    patch={'operations':[{'type':'supersede_fact','target_fact_id':fid,'evidence':{'direction_quote':note,'ledger_entry':'旧位置'}},{'type':'add_fact','subject_name':'小周','subject_type':'character','predicate':'location','value':'白鹭山庄','confidence':'fact','evidence':{'direction_quote':note,'ledger_entry':'改为新位置'}}],'summary':'本次变化'}
    if not add: patch['operations']=patch['operations'][:1]
    r=client.post('/api/v1/nodes/'+ids[1]+'/content:generate',json={'preview':True,'direction':note,'ledger_patch':patch})
    assert r.status_code==200,r.text
    assert t and j
    marks=lambda a:[('琥珀渡口' in x,'白鹭山庄' in x) for x in a]
    print('P06',strategy,add,r.status_code,'writer/audit old+new',marks(t),marks(j))
    print('trace', [y for y in t[0].splitlines() if '琥珀渡口' in y or '白鹭山庄' in y], [y for y in j[0].splitlines() if '琥珀渡口' in y or '白鹭山庄' in y])
    assert all(new==add for old,new in marks(t))
    assert all(new==add and not old for old,new in marks(j))
