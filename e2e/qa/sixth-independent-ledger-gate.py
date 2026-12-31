# coding: utf-8
"""Standalone independent SW02 acceptance. Local temp sqlite + scripted providers only."""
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
body=location+neg+reported+hyp
def f(n,v,q):
 return dict(subject_type='character',subject_name=n,predicate='location',value=v,evidence=q,confidence='fact')
mixed={'facts':[f('陆遥','河堤',location),f('方宁','码头',neg)],
       'relations':[dict(a_name='陈禾',b_name='钟林',surface='朋友',evidence=reported)],
       'events':[dict(kind='twist',state='recovered',description='灯塔倾倒',evidence=hyp)]}
uncertain={**mixed,'facts':[mixed['facts'][1]]}
truebad={**mixed,'facts':mixed['facts']+[f('陆遥','渡口','原文绝无此句')]}

def check_case(name,kind,extraction,expected_success=False,expected_skipped=None,expected_good=None,options=None):
 options=options or {}
 with tempfile.TemporaryDirectory(prefix='sw02qa-') as tmp:
  eng=create_engine_for('sqlite:///'+(Path(tmp)/'fixture.db').as_posix())
  init_db(eng)
  sf=sessionmaker(bind=eng,autoflush=False,expire_on_commit=False)
  def db_dep():
   with sf() as s:yield s
  app.dependency_overrides[get_db]=db_dep
  try:
   cli=TestClient(app,raise_server_exceptions=False)
   project=cli.post('/api/v1/projects',json={'title':'QA SW02 '+name}).json()['id']
   initial=body if kind=='explicit' else old
   node=cli.post('/api/v1/projects/'+project+'/nodes',json={'title':'合成测试章','summary':'合成事实','content':initial}).json()
   nid=node['id']
   payload=copy.deepcopy(extraction)
   if options.get('bad_scope'):
    elsewhere=cli.post('/api/v1/projects',json={'title':'Synthetic unrelated'}).json()['id']
    unrelated=cli.post('/api/v1/projects/'+elsewhere+'/nodes',json={'title':'其他章','summary':'其他作品'}).json()['id']
    if payload.get('relations'):
     payload['relations'][0]['valid_from_node']=unrelated
   provider=ScriptedProvider(payload)
   url='/api/v1/nodes/'+nid
   req={'content':body,'ledger_sync':kind,'idempotency_key':'same-request'}
   orig_write=ledger.write_fact
   writes=[0]
   def faulty(*a,**kw):
    r=orig_write(*a,**kw); writes[0]+=1
    raise RuntimeError('synthetic failure after fact write')
   orig_gen=provider.generate_json
   def concurrent(**kw):
    r=orig_gen(**kw)
    with sf() as s:
     row=s.get(Node,nid);row.content='另一位作者刚保存的新稿。';row.content_generation+=1;s.commit()
    return r
   if options.get('concurrent'):provider.generate_json=concurrent
   patch_write=patch.object(ledger,'write_fact',side_effect=faulty) if options.get('db_fault') else patch.object(ledger,'write_fact',side_effect=orig_write)
   with patch.object(ledger_extraction,'build_provider',return_value=provider),patch_write:
    r=cli.post('/api/v1/projects/'+project+'/ledger:extract',json={'node_id':nid}) if kind=='explicit' else cli.patch(url,json=req)
    try:j=r.json()
    except:j={}
    first_calls=provider.calls
    replay=None
    if options.get('replay') and r.status_code==200:
     again=cli.patch(url,json=req);replay=(again.status_code,again.json().get('ledger_sync',{}).get('id'))
   with sf() as s:
    read=s.get(Node,nid)
    facts=s.scalars(select(NarrativeFact).where(NarrativeFact.project_id==project)).all()
    relations=s.scalars(select(CharacterRelation).where(CharacterRelation.project_id==project)).all()
    events=s.scalars(select(NarrativeEvent).where(NarrativeEvent.project_id==project)).all()
    jobs=s.scalars(select(LedgerSyncJob).where(LedgerSyncJob.project_id==project)).all()
    change_count=len(s.scalars(select(LedgerStateChange)).all())
    revisions=len(s.scalars(select(NodeRevision)).all())
    ledgerjob=j.get('ledger_sync') or {}
    result=json.loads(jobs[0].result_json or '{}') if jobs else j
    counts=result.get('counts') or {}
    expected_body=body if expected_success or kind=='explicit' else '另一位作者刚保存的新稿。' if options.get('concurrent') else old
    values=[f.value for f in facts]
    passed=(r.status_code==200 if expected_success else r.status_code>=400) and read.content==expected_body
    passed=passed and values==(['河堤'] if expected_good else []) and not relations and not events
    if expected_success and kind!='explicit':
     passed=passed and len(jobs)==1 and jobs[0].status==('partial' if expected_skipped else 'succeeded') and jobs[0].skipped==expected_skipped and revisions==1
    if expected_success:
     passed=passed and first_calls==1
     if kind!='explicit':passed=passed and result.get('no_changes') is False and result.get('accepted_empty') is False
     if expected_skipped:
      passed=passed and [counts.get(k,{}).get('skipped') for k in ('facts','relations','events')]==[1,1,1] and (kind=='explicit' or result.get('uncertain_skipped')=={'facts':1,'relations':1,'events':1})
    else:
     passed=passed and not jobs and not revisions and not change_count
     if options.get('db_fault'):passed=passed and writes[0]>0 and r.status_code==500
     if options.get('bad_scope'):passed=passed and j.get('error',{}).get('code')=='LEDGER_INVALID_SCOPE'
     if options.get('concurrent'):passed=passed and j.get('error',{}).get('code')=='NODE_CONTENT_STALE'
     if options.get('invalid_evidence'):passed=passed and (j.get('error',{}).get('last_error_code') or j.get('error',{}).get('code'))=='LEDGER_EVIDENCE_INVALID'
    if options.get('replay') and expected_success:
     passed=passed and replay==(200,ledgerjob.get('id')) and provider.calls==1
    if values:
     passed=passed and facts[0].evidence==location and facts[0].valid_from_node==nid
    return dict(name=name,passed=passed,http=r.status_code,error=j.get('error',{}).get('code'),last_code=j.get('error',{}).get('last_error_code'),body_ok=read.content==expected_body,values=values,relations=len(relations),events=len(events),changes=change_count,revisions=revisions,job_status=[x.status for x in jobs],job_skips=[x.skipped for x in jobs],counts=counts,job_result_no_changes=result.get('no_changes'),uncertain_skipped=result.get('uncertain_skipped'),db_writes_observed=writes[0],calls=provider.calls,replay=replay)
  finally:
   app.dependency_overrides.pop(get_db,None)
   eng.dispose()

cases=[
 ('mixed-gate','gate',mixed,True,3,True,{'replay':True}),
 ('all-nonfacts-gate','gate',uncertain,True,3,False,{}),
 ('mixed-background','background',mixed,True,3,True,{'replay':True}),
 ('all-nonfacts-background','background',uncertain,True,3,False,{}),
 ('true-invalid-evidence-gate','gate',truebad,False,None,False,{'invalid_evidence':True}),
 ('forbidden-foreign-id-gate','gate',mixed,False,None,False,{'bad_scope':True}),
 ('forced-db-write-failure-gate','gate',mixed,False,None,False,{'db_fault':True}),
 ('concurrent-edit-gate','gate',mixed,False,None,False,{'concurrent':True}),
 ('mixed-explicit','explicit',mixed,True,3,True,{}),
 ('all-nonfacts-explicit','explicit',uncertain,True,3,False,{}),
 ('true-invalid-evidence-explicit','explicit',truebad,False,None,False,{'invalid_evidence':True})
]
rows=[]
for case in cases:
 try:r=check_case(*case)
 except Exception as e:r=dict(name=case[0],passed=False,harness_error=type(e).__name__+': '+str(e)[:380])
 rows.append(r);print(json.dumps(r,ensure_ascii=False),flush=True)
qa={'provider':'fake/scripted, no network','rows':rows,'pass':sum(bool(r['passed']) for r in rows),'total':len(rows)}
print('SUMMARY',qa['pass'],qa['total'],flush=True)
Path(sys.argv[2]).write_text(json.dumps(qa,ensure_ascii=False,indent=2),encoding='utf8')
raise SystemExit(0 if qa['pass']==qa['total'] else 1)

