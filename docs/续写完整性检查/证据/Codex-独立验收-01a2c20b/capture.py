from audit import *
from dataclasses import asdict
def execute(mode):
 import eval_completeness_baseline as helpers
 src=(b if mode=='before' else a)/'backend'
 info=helpers.setup(src,Path(os.environ['TEMP']),str(mode=='on').lower())
 from app.main import app
 from app.db import create_engine_for,init_db,get_db
 from app.llm.base import LLMResult
 from app.llm.providers import FakeProvider
 from app.models import LLMCall
 from fastapi.testclient import TestClient
 from sqlalchemy.orm import sessionmaker
 from sqlalchemy import select
 en=create_engine_for('sqlite:///'+(Path(os.environ['TEMP'])/'only.db').as_posix());init_db(en)
 db=sessionmaker(bind=en,autoflush=False,expire_on_commit=False)
 def override():
  with db() as s:yield s
 app.dependency_overrides[get_db]=override
 client=TestClient(app)
 def write(self,*,system,user,**kwargs):
  assert self.model=='fake-metrics'
  calls.append(['W',system,user,kwargs.get('max_tokens')])
  return LLMResult(text=case['draft'],model=self.model,finish_reason='stop')
 def review(self,*,system,user,task,**kwargs):
  assert task=='semantic_audit' and self.model=='fake-metrics'
  calls.append(['V',system,user,kwargs.get('max_tokens')])
  return LLMResult(text='{"findings":[]}',model=self.model,finish_reason='stop')
 FakeProvider.generate_text=write;FakeProvider.generate_json=review
 if mode=='on':
  from app.services import continuation_semantic as cs
  from app.llm.continuation_checks import HistorySnapshot
  orig=cs._fit
  def capture(*args,**kw):
   result=orig(*args,**kw);packet=result[0]
   if packet:ev.extend(asdict(x) for x in packet.rows.values())
   return result
  cs._fit=capture
  old=HistorySnapshot.select
  def inspect(self,*args,**kw):
   result=old(self,*args,**kw)
   look.append([[g.kind,g.status,g.needs_review,[f.text for f in g.fragments]] for g in result.groups])
   return result
  HistorySnapshot.select=inspect
 with (q/f'private-{mode}.jsonl').open('x',encoding='utf8') as fh:
  for k,case in j(q/'private-in.json').items():
   calls=[];ev=[];look=[]
   with db() as s:pid,ids=helpers.seed(s,case)
   res=client.post('/api/v1/nodes/'+ids[-1]+'/content:generate',json={'preview':True,'instruction':'按本章安排续写。'})
   with db() as s:logs=[(c.endpoint,c.status) for c in s.scalars(select(LLMCall).where(LLMCall.project_id==pid))]
   print(json.dumps(dict(k=k,ids=ids,calls=calls,logs=logs,ev=ev,look=look,status=res.status_code,data=res.json()),ensure_ascii=False),file=fh,flush=True)
 client.close();en.dispose()
if __name__=='__main__':
 if len(sys.argv)>1:execute(sys.argv[1])
 else:
  for mode in ['before','off','on']:
   base=(b if mode=='before' else a)/'backend'
   assert not run('sealed-'+mode,[py,Path(__file__).resolve(),mode],base,env('sealed-'+mode,base,mode=='on'))
