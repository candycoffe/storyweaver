# coding: utf-8
"""Standalone independent SW02 second-stage acceptance. Local temp sqlite + scripted providers only."""
import os,sys,json,tempfile,copy
from pathlib import Path
root=Path(sys.argv[1])
sys.path.insert(0,str(root/'backend'))
sys.path.insert(0,str(root/'backend'/'tests'))
os.environ.update(STORYWEAVER_LLM_PROVIDER='fake',STORYWEAVER_LLM_MODEL='fake-test',STORYWEAVER_DEEPSEEK_API_KEY='',STORYWEAVER_MINIMAX_API_KEY='',STORYWEAVER_AUTH_MODE='local',STORYWEAVER_LEDGER_SYNC_INLINE='true',STORYWEAVER_AGENT_INLINE='true',STORYWEAVER_SUMMARY_REFRESH_ENABLED='false')
from app.config import get_settings
from app.db import get_db,create_engine_for,init_db
from app.main import app
from app.models import Node,NodeRevision,LedgerSyncJob,NarrativeFact,CharacterRelation,NarrativeEvent,LedgerStateChange,Project
from app.services import ledger,ledger_sync,content_save
from app.llm import ledger_extraction
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker
from fastapi.testclient import TestClient
from test_ledger_sync import ScriptedProvider
from unittest.mock import patch
assert get_settings().llm_provider=='fake' and not get_settings().deepseek_api_key and not get_settings().minimax_api_key

old='风停了。'
location='陆遥在河堤。'
neg='方宁没到码头。'
reported='有人说陈禾与钟林是朋友。'
hyp='假如灯塔倾倒，归人会迷路。'
inscription='木牌印着蓝雀。'
valid_rel='安琴与曾英是姐妹。'
valid_evt='白石灯塔已经倒塌。'
repeated='船靠岸了。'
body=location+neg+reported+hyp+inscription+valid_rel+valid_evt+repeated+repeated
def f(n,v,q,**kw):return dict(subject_type='character',subject_name=n,predicate='location',value=v,evidence=q,confidence='fact',**kw)
good_f=f('陆遥','河堤',location)
good_r=dict(a_name='安琴',b_name='曾英',surface='姐妹',evidence=valid_rel)
good_e=dict(kind='twist',state='planted',description='白石灯塔倒塌',evidence=valid_evt)
invalid_f=[
 f('沈城','船坞','原文绝无此句'),
 f('古帆','河堤',location,evidence_start=4,evidence_end=5),
 f('阿榛','河边',repeated),
 dict(subject_type='prop',subject_name='木牌',predicate='status',value='印着红鹿',evidence=inscription,confidence='fact')]
invalid_r=[dict(a_name='岑耳',b_name='林宕',surface='同谋',evidence='原文不存在这个关系')]
invalid_e=[dict(kind='twist',state='recovered',description='北塘火灾',evidence='源文没有火灾')]
unc_f=f('方宁','码头',neg)
unc_r=dict(a_name='陈禾',b_name='钟林',surface='朋友',evidence=reported)
unc_e=dict(kind='twist',state='recovered',description='灯塔倾倒',evidence=hyp)
good=dict(facts=[good_f],relations=[good_r],events=[good_e])
bad=dict(facts=invalid_f,relations=invalid_r,events=invalid_e)
mix={k:good[k]+bad[k]+[u] for k,u in zip(('facts','relations','events'),(unc_f,unc_r,unc_e))}
def local_case(name,route,batch,expected,*,policy='safe_partial',valid=True,invalid_counts=None,unc_counts=None,repeat=False,repair=False,scenario=None):
 with tempfile.TemporaryDirectory(prefix='sw07qa-') as tmp:
  eng=create_engine_for('sqlite:///'+(Path(tmp)/'fixture.db').as_posix());init_db(eng)
  sf=sessionmaker(bind=eng,autoflush=False,expire_on_commit=False)
  def db_dep():
   with sf() as s:yield s
  app.dependency_overrides[get_db]=db_dep
  try:
   cli=TestClient(app,raise_server_exceptions=False)
   pid=cli.post('/api/v1/projects',json={'title':'QA SW07 '+name}).json()['id']
   initial=body if route in ('explicit','manual') else old
   node=cli.post('/api/v1/projects/'+pid+'/nodes',json={'title':'合成测试章','summary':'合成事实','content':initial}).json()
   nid=node['id']; url='/api/v1/nodes/'+nid
   scope='/api/v1/projects/'+pid
   req={'content':body,'ledger_sync':route,'idempotency_key':'qa-same'}
   if policy:req['ledger_candidate_policy']=policy
   ext={'node_id':nid}
   if policy:ext['ledger_candidate_policy']=policy
   batch=copy.deepcopy(batch)
   if scenario=='scope':
    other=cli.post('/api/v1/projects',json={'title':'Other synthetic'}).json()['id']
    othernode=cli.post('/api/v1/projects/'+other+'/nodes',json={'title':'other node','summary':'other'}).json()['id']
    batch['facts'][1]['valid_from_node']=othernode
   if scenario=='wrongtext':ext['text']='作者未保存的不同文本。'
   if scenario=='wrongsource':ext['source']='model_declared'
   if scenario=='rule':
    with sf() as d:
     ledger.create_entry(d,d.get(Project,pid),'fact',dict(subject_type='character',subject_name='老周',predicate='status',value='已死亡'))
     d.commit()
    req['content']='老周推门进来，站在柜台后面。'
   if scenario=='manual-invalid':
    manual={'kind':'fact','node_id':nid,'data':f('陆遥','河堤','不存在',evidence_start=0,evidence_end=4)}
   elif scenario=='manual-author':
    manual={'kind':'fact','node_id':nid,'data':{'subject_name':'作者确认','predicate':'身份','value':'见证人'}}
   provider=ScriptedProvider(batch,good) if repair else ScriptedProvider(batch)
   orig_write=ledger.write_fact;writes=[0]
   def doomed(*a,**kw):
    r=orig_write(*a,**kw);writes[0]+=1;raise RuntimeError('synthetic write failure')
   origgen=provider.generate_json
   def concurrent(**kw):
    r=origgen(**kw)
    with sf() as d:
     n=d.get(Node,nid);n.content='并发新版。';n.content_generation+=1;d.commit()
    return r
   if scenario=='race':provider.generate_json=concurrent
   def snapshot():
    with sf() as d:
     read=d.get(Node,nid)
     jobs=d.scalars(select(LedgerSyncJob).where(LedgerSyncJob.project_id==pid)).all()
     facts=d.scalars(select(NarrativeFact).where(NarrativeFact.project_id==pid)).all()
     relations=d.scalars(select(CharacterRelation).where(CharacterRelation.project_id==pid)).all()
     events=d.scalars(select(NarrativeEvent).where(NarrativeEvent.project_id==pid)).all()
     changes=d.scalars(select(LedgerStateChange)).all()
     revisions=d.scalars(select(NodeRevision)).all()
     return dict(content=read.content,generation=read.content_generation,job=[dict(id=j.id,status=j.status,skipped=j.skipped,result=json.loads(j.result_json or '{}'),last_error=j.last_error_code) for j in jobs],facts=[{'subject':x.subject_name,'value':x.value,'evidence':x.evidence,'source':x.source} for x in facts],relations=[{'a':x.a_name,'b':x.b_name,'surface':x.surface,'evidence':x.evidence} for x in relations],events=[{'description':x.description,'evidence':x.evidence} for x in events],changes=len(changes),revision_count=len(revisions))
   before=snapshot()
   with patch.object(ledger_extraction,'build_provider',return_value=provider),patch.object(ledger,'write_fact',side_effect=doomed if scenario=='db' else orig_write):
    r=cli.post(scope+'/ledger:extract',json=ext) if route=='explicit' else cli.post(scope+'/ledger:update',json=manual) if route=='manual' else cli.patch(url,json=req)
    try:j=r.json()
    except:j={}
    first=snapshot();first_calls=provider.calls; replay=None;retry=None;policy_replay=None
    if repeat and r.status_code==200:
     rr=cli.patch(url,json=req);replay=dict(http=rr.status_code,id=(rr.json().get('ledger_sync') or {}).get('id'),calls=provider.calls)
     second=dict(req);second.pop('ledger_candidate_policy',None);rr2=cli.patch(url,json=second);policy_replay=rr2.status_code
    if repair and first.get('job') and r.status_code==200:
     rr=cli.post(scope+'/ledger:sync-jobs/'+first['job'][0]['id']+':retry')
     retry={'http':rr.status_code,'state':snapshot(),'calls':provider.calls}
   err=j.get('error') or {}
   expected_codes={'scope':'LEDGER_INVALID_SCOPE','race':'NODE_CONTENT_STALE','rule':'CONTENT_CONFLICTS_UNRESOLVED','manual-invalid':'LEDGER_INVALID_EVIDENCE','wrongtext':'LEDGER_UNSAVED_TEXT','wrongsource':'LEDGER_SOURCE_INVALID','strict':'LEDGER_EVIDENCE_INVALID','schema':'LLM_INVALID_SCHEMA'}
   ok=r.status_code==expected
   final=first
   if expected==200:
    ok=ok and first['content']==body
    if route=='manual':ok=ok and first['facts']==[{'subject':'作者确认','value':'见证人','evidence':None,'source':'author'}] and first_calls==0
    else:
     ok=ok and first_calls==1
     if valid:ok=ok and first['facts']==[{'subject':'陆遥','value':'河堤','evidence':location,'source':'confirmed_text'}] and first['relations']==[{'a':'安琴','b':'曾英','surface':'姐妹','evidence':valid_rel}] and first['events']==[{'description':'白石灯塔倒塌','evidence':valid_evt}]
     else:ok=ok and not first['facts'] and not first['relations'] and not first['events']
     if route!='explicit':
      ok=ok and len(first['job'])==1 and first['revision_count']==1
      detail=first['job'][0]['result'] if first['job'] else {}
      count=sum((invalid_counts or {}).values())+sum((unc_counts or {}).values())
      if first['job']:
       ok=ok and first['job'][0]['status']==('partial' if count else 'succeeded') and first['job'][0]['skipped']==count
      ok=ok and not detail.get('no_changes') and not detail.get('accepted_empty')
      if invalid_counts:ok=ok and detail.get('invalid_evidence_skipped')==invalid_counts and detail.get('invalid_evidence_reasons')=={'not_in_text':3,'position_mismatch':1,'ambiguous_quote':1,'literal_mismatch':1}
      if unc_counts:ok=ok and detail.get('uncertain_skipped')==unc_counts
      by=detail.get('counts') or {}
     else:
      by=j.get('counts') or {}
      ok=ok and j.get('status')==('partial' if invalid_counts or unc_counts else 'succeeded')
      if invalid_counts:ok=ok and j.get('invalid_evidence_skipped')==invalid_counts and j.get('invalid_evidence_reasons')=={'not_in_text':3,'position_mismatch':1,'ambiguous_quote':1,'literal_mismatch':1}
      if unc_counts:ok=ok and j.get('uncertain_skipped')==unc_counts
     ok=ok and {k:by.get(k,{}).get('skipped') for k in ('facts','relations','events')}=={k:(invalid_counts or {}).get(k,0)+(unc_counts or {}).get(k,0) for k in ('facts','relations','events')}
     if repeat:ok=ok and replay==dict(http=200,id=first['job'][0]['id'],calls=1) and policy_replay==409
     if repair:
      ok=ok and retry is not None
      if retry:
       after=retry['state'];ok=ok and retry['http']==200 and retry['calls']==2 and len(after['job'])==1 and after['job'][0]['status']=='succeeded' and after['job'][0]['skipped']==0 and after['facts']==first['facts'] and after['relations']==first['relations'] and after['events']==first['events'] and after['revision_count']==first['revision_count'] and after['content']==body and after['generation']==first['generation']
   else:
    ok=ok and first['content']==('并发新版。' if scenario=='race' else initial) and first['facts']==before['facts'] and first['relations']==before['relations'] and first['events']==before['events'] and first['changes']==before['changes'] and first['job']==before['job'] and first['revision_count']==before['revision_count']
    if scenario in expected_codes:ok=ok and (err.get('last_error_code') or err.get('code'))==expected_codes[scenario]
    if scenario=='db':ok=ok and writes[0]>0
    if scenario=='schema':ok=ok and first_calls==3
    if scenario in ('rule','manual-invalid','wrongtext','wrongsource'):ok=ok and first_calls==0
   return dict(name=name,passed=ok,http=r.status_code,error=err.get('code'),last_code=err.get('last_error_code'),calls=first_calls,write_fault_count=writes[0],response_counts=j.get('counts'),first=first,before=before,replay=replay,policy_replay=policy_replay,retry=retry)
  finally:app.dependency_overrides.pop(get_db,None);eng.dispose()

ic={'facts':4,'relations':1,'events':1};uc={'facts':1,'relations':1,'events':1}
cases=[
 ('mixed-gate','gate',mix,200,dict(invalid_counts=ic,unc_counts=uc,repeat=True,repair=True)),
 ('all-invalid-gate','gate',bad,200,dict(invalid_counts=ic,valid=False,repeat=True)),
 ('mixed-explicit','explicit',mix,200,dict(invalid_counts=ic,unc_counts=uc)),
 ('all-invalid-explicit','explicit',bad,200,dict(invalid_counts=ic,valid=False)),
 ('mixed-background','background',mix,200,dict(invalid_counts=ic,unc_counts=uc,repeat=True,repair=True)),
 ('all-invalid-background','background',bad,200,dict(invalid_counts=ic,valid=False)),
 ('all-valid-gate','gate',good,200,dict()),
 ('bad-schema-gate','gate',{'facts':[good_f,{'evidence':location}],'relations':[],'events':[]},502,dict(scenario='schema')),
 ('strict-compat-gate','gate',mix,502,dict(policy=None,scenario='strict')),
 ('strict-compat-extract','explicit',mix,422,dict(policy=None,scenario='strict')),
 ('foreign-scope-gate','gate',mix,422,dict(scenario='scope')),
 ('mid-transaction-db-gate','gate',mix,500,dict(scenario='db')),
 ('concurrent-gate','gate',mix,409,dict(scenario='race')),
 ('hard-constraint-gate','gate',mix,409,dict(scenario='rule')),
 ('manual-invalid-range','manual',{},422,dict(scenario='manual-invalid')),
 ('manual-author-no-quote','manual',{},200,dict(scenario='manual-author')),
 ('explicit-unsaved-text','explicit',mix,409,dict(scenario='wrongtext')),
 ('explicit-forged-source','explicit',mix,422,dict(scenario='wrongsource')),
]
rows=[]
for name,route,batch,status,kwargs in cases:
 try:r=local_case(name,route,batch,status,**kwargs)
 except Exception as exc:r=dict(name=name,passed=False,harness_error=type(exc).__name__+': '+str(exc)[:300])
 rows.append(r)
 print(r['name'],r.get('passed'),r.get('http'),r.get('error'),r.get('last_code'),r.get('harness_error'),flush=True)
evidence=dict(provider='fake/scripted, no network',rows=rows,passed=sum(bool(r['passed']) for r in rows),total=len(rows))
Path(sys.argv[2]).write_text(json.dumps(evidence,ensure_ascii=False,indent=2),encoding='utf8')
print('SUMMARY',evidence['passed'],evidence['total'],flush=True)
raise SystemExit(0 if evidence['passed']==evidence['total'] else 1)

