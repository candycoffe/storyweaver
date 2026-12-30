"""Cross-process C04. The controller alternates requests, never concurrent. Only the HTTP call is timed."""
from audit import *
from collections import Counter
import contextlib
def worker(mode):
 import eval_completeness_perf as perf
 src=back if mode else b/'backend'
 temp=Path(os.environ['TEMP'])
 meta=perf.setup(src,temp,str(mode).lower())
 assert meta['incremental']==mode
 from app.db import create_engine_for,init_db,get_db
 from app.main import app
 from fastapi.testclient import TestClient
 from sqlalchemy import event
 from sqlalchemy.orm import sessionmaker
 en=create_engine_for('sqlite:///'+(temp/'cross.db').as_posix());init_db(en)
 fac=sessionmaker(bind=en,autoflush=False,expire_on_commit=False)
 def override():
  with fac() as s:yield s
 app.dependency_overrides[get_db]=override
 client=TestClient(app);probe=perf.Probe();clk=perf.Clock();clk.install();sql=Counter()
 @event.listens_for(en,'before_cursor_execute')
 def capture(conn,cursor,stmt,args,ctx,many):
  if stmt.lstrip().upper().startswith('SELECT'):
   tab=re.search(r'\bFROM\s+([\w.]+)',stmt,re.I);sql[tab.group(1) if tab else 'scalar']+=1
 def emit(o):print('@row '+json.dumps(o,ensure_ascii=False),flush=True)
 emit(meta)
 for line in sys.stdin:
  size,density,pos=json.loads(line)
  if pos==-4:
   n,k=(10,20) if size=='22k' else map(int,size.split(':'))
   f=perf.make(n,k,density,size=='22k')
   with fac() as s:uid,ids=perf.seed(s,f)
   h=perf.sha(json.dumps(f,sort_keys=True,ensure_ascii=False))
  sql.clear();clk.clear();probe.reset(f);t=time.perf_counter_ns()
  response=client.post(f"/api/v1/nodes/{ids[-1]}/content:generate",json=dict(preview=True,instruction=f["request"]))
  elapsed=(time.perf_counter_ns()-t)/1e6
  assert response.status_code==200
  data=response.json()
  assert data['quality']['semantic']=='pass' and [z['task'] for z in probe.calls]==['writer','semantic_audit']
  if mode:assert clk.calls['reverse'] and clk.calls['review_fit']
  w,v=probe.calls
  budget=[z for block in data['context_manifest'] for z in block.get('source_refs',[]) if z.get('type')=='input_budget']
  emit(dict(pair=pos,checks=mode,raw_ms=elapsed,local_ms=elapsed-clk.durations['provider'],timers={k:{'ms':val,'num':clk.calls[k]} for k,val in clk.durations.items()},stages={'assemble_ms':clk.durations['assemble'],'reverse_ms':clk.durations['reverse'],'semantic_preparation_ms':clk.durations['review_legacy']+clk.durations['review_fit']},selects=dict(sql),select_count=sum(sql.values()),W=len(w['system']+w['user']),V=len(v['system']+v['user']),actual_budget=budget,article_chars=sum(map(len,f['bodies'])),calls=2,content_sha=perf.sha(data['content']),fixture_sha=h,input_sha=[perf.sha(z['system']+z['user']) for z in probe.calls],usage=[(z['task'],z['estimated_tokens'],z['max_output'],z['model']) for z in probe.calls]))
 client.close();en.dispose()
def control():
 dest=m/'pairs-cross';dest.mkdir()
 def receive(s):
  for t in s.stdout:
   if t.startswith('@row '):return json.loads(t[5:])
  raise RuntimeError('worker stopped')
 with contextlib.ExitStack() as stack:
  pool={};info={}
  for mode in (False,True):
   src=back if mode else b/'backend'
   e=env('cross'+str(mode),src,mode);e['PYTHONHASHSEED']='303'
   pool[mode]=stack.enter_context(subprocess.Popen([py,'-B',str(Path(__file__).resolve()),str(mode)],cwd=src,env=e,stdin=subprocess.PIPE,stdout=subprocess.PIPE,encoding='utf8'))
   info[str(mode)]=receive(pool[mode])
  (dest/'env.json').write_text(json.dumps(info,ensure_ascii=False),'utf8')
  with (dest/'raw.jsonl').open('x',encoding='utf8') as fp:
   for size in ['10:20','10:200','100:20','100:200','300:20','300:200','100:2001','22k']:
    for density in ('few','many'):
     deltas=[]
     for pos in range(-4,20):
      z=dict(size=size,density=density)
      for flag in ([False,True] if pos%2==0 else [True,False]):
       w=pool[flag];print(json.dumps([size,density,pos]),file=w.stdin,flush=True);z[str(flag)]=receive(w)
      u,v=z['False'],z['True']
      assert u['fixture_sha']==v['fixture_sha'] and u['content_sha']==v['content_sha']
      z['increment_ms']=v['local_ms']-u['local_ms']
      if pos>=0:deltas.append(z['increment_ms'])
      print(json.dumps(z),file=fp,flush=True)
     print(size,density,sorted(deltas)[18],flush=True)
  for w in pool.values():w.stdin.close()
  for w in pool.values():assert w.wait()==0
if __name__=='__main__':
 if len(sys.argv)==1:sys.exit(run('cross-version',[py,'-B',Path(__file__).resolve(),'controller']))
 elif sys.argv[1]=='controller':control()
 else:worker(sys.argv[1]=='True')
