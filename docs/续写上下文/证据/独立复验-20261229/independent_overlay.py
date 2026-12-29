"""Independent review. Run in an isolated copy with the existing test fixtures and Fake only."""
import pytest
from sqlalchemy import select,text
from app.services import ledger,content_save
from app.models import Project,Node,LedgerSyncJob,NarrativeFact,NarrativeEvent,Base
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
    if add: return
    assert all(not old for old,new in marks(j))
