from pathlib import Path
import json,hashlib,os,sys,shutil,subprocess,time,re,ast
root=Path(r'D:\故事编织机')
doc=root/'docs/续写完整性检查'
r=doc/'证据/Dot-最终独立自验-20261229/R3'
q=Path(r'C:\Users\22284\AppData\Local\Temp\sw-qa-01a2c20b')
m=q/'completeness-20261229'
a=m/'actual'; b=m/'before'; back=a/'backend';scripts=back/'scripts'
py=str(root/'backend/.venv/Scripts/python.exe')
def j(p):return json.loads(p.read_text('utf-8-sig'))
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest().upper()
def check(base,x,h):
 assert not re.search(r'holdout|xiangyang|\.env|作品|answer|密钥|密码|留出|答案',x,re.I),x
 p=base/x
 assert p.resolve()==p.absolute() and p.resolve().is_relative_to(base) and sha(p)==h,x
 return p
def freeze(copy):
 rows={}
 for i in ['','独立复验整改','物件归属复验整改']:
  f=doc/(i+'交付清单.json');g=doc/((i or '交付')+'核验回执.json')
  assert sha(f)==j(g)['manifest_sha256']
  for x in [f,g]:rows[x.relative_to(root).as_posix()]=sha(x)
  for k in ['product_and_test_targets','anonymous_evidence','documentation']:
   for y in j(f)[k]:rows[y['path']]=y['after']
  for y in j(f)['product_and_test_targets']:
   if y['path'].endswith('.py'):ast.parse((root/y['path']).read_text('utf-8-sig'))
 assert rows=={x['path']:x['sha256'] for x in j(r/'R3/delivery-sha256.json')}
 for x,h in rows.items():check(root,x,h)
 print('delivery',len(rows))
 assert sha(r/'archive-index.json')==j(r/'archive-receipt.json')['archive_index_sha256']
 for v in j(r/'archive-index.json')['entries']:check(r,v['archive_rel'],v['sha256'])
 print('R3',len(j(r/'archive-index.json')['entries']))
 old=root/'.git/dot-takeover/completeness-20261229/before'
 actual={x['path']:x['sha256'] for x in j(r/'R3/actual-sha256.json')}
 for mode,base,dest in [('baseline',old,b),('actual',root,a)]:
  n=0
  for v in j(r/'R3'/f'{mode}-sha256.json'):
   x=v['path']
   if x not in actual:continue
   f=check(base,x,v['sha256']);n+=1
   if copy:
    (dest/x).parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(f,dest/x)
   assert sha(dest/x)==v['sha256'],x
  print(mode,n)
 if not copy:return
 shutil.copyfile(r/'R3/independent-tests/test_independent_toggle.py',back/'tests/test_independent_toggle.py')
 shutil.copyfile(back/'tests/test_completeness_gate.py',b/'backend/tests/test_independent_g01_before.py')
 (m/'guard').mkdir()
 (m/'guard/sitecustomize.py').write_text((r/'R3/guard/sitecustomize.py').read_text('utf8')+'\nif os.environ.get("SW_METRIC_EVID"):\n    from eval_completeness_journey_capture import install\n    install()\n','utf8')
def env(phase,base=back,on=False,strategy='candidate'):
 t=q/('tmp-'+phase);t.mkdir(exist_ok=True)
 e={k:os.environ[k] for k in ['SYSTEMROOT','WINDIR','COMSPEC','PATH','PATHEXT','USERPROFILE','PROGRAMFILES','PROGRAMFILES(X86)','LOCALAPPDATA','APPDATA','SYSTEMDRIVE','NUMBER_OF_PROCESSORS','PROCESSOR_ARCHITECTURE','PUBLIC','PROGRAMDATA'] if k in os.environ}
 e.update(TMP=str(t),TEMP=str(t),SW_TEST_NETWORK_GUARD='1',PYTHONPATH=os.pathsep.join(map(str,[m/'guard',scripts,base])),PYTHONUTF8='1',PYTHONDONTWRITEBYTECODE='1',STORYWEAVER_LLM_PROVIDER='fake',STORYWEAVER_LLM_MODEL='fake-test',STORYWEAVER_DATABASE_URL='sqlite:///'+(t/'boot.db').as_posix(),STORYWEAVER_UPLOAD_DIR=str(t/'uploads'),STORYWEAVER_AGENT_INLINE='true',STORYWEAVER_LEDGER_SYNC_INLINE='true',STORYWEAVER_SUMMARY_REFRESH_ENABLED='false',UV_NO_SYNC='true',UV_OFFLINE='true',UV_PROJECT_ENVIRONMENT=str(root/'backend/.venv'),UV_CACHE_DIR=str(t/'uv'),SW_E2E_BROWSER='msedge',STORYWEAVER_CONTINUATION_STRATEGY=strategy,STORYWEAVER_CONTINUATION_CHECKS=str(on).lower(),SW_CONTINUATION_UI_CASE=strategy,NO_COLOR='1')
 return e
def run(tag,cmd,cwd=back,e=None):
 print(tag,flush=True);start=time.time()
 with (q/(tag+'.log')).open('xb') as f:rc=subprocess.run(list(map(str,cmd)),cwd=cwd,env=e or env(tag,cwd),stdout=f,stderr=subprocess.STDOUT).returncode
 with (q/'commands.jsonl').open('a',encoding='utf8') as f:print(json.dumps([tag,rc,round(time.time()-start,2),str(cwd),list(map(str,cmd))],ensure_ascii=False),file=f)
 print(tag,rc,flush=True);return rc
def perf():
 for label,name,args in [('pairs','perf',[]),('cold-on','perf',['--cold-mode','on','--sizes','300:200','--densities','many']),('cold-off','perf',['--cold-mode','off','--sizes','300:200','--densities','many']),('refits','refits',[])]:
  assert not run(label,[py,scripts/f'eval_completeness_{name}.py','--source',back,'--output',m/label,*args])
if __name__=='__main__':
 for x in sys.argv[1:]:
  if x=='freeze':freeze(True)
  if x=='verify':freeze(False)
  if x=='perf':perf()
