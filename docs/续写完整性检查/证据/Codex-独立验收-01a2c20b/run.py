from audit import *
def backend(phases):
 for phase in phases:
  case=phase.removesuffix('0')
  strategy=case if case in ['legacy','shadow'] else 'candidate'
  base=b/'backend' if case=='g01' else back
  e=env(phase,base,phase in ['on','legacy','shadow','new'],'legacy' if case=='legacy' else strategy)
  args=[py,'-m','pytest','-q','-rs','--tb=short','-p','no:cacheprovider','--junitxml',q/(phase+'.xml'),'-m','perf' if case=='search' else 'not perf','-k','not (test_r03_holdout or xiangyang or test_each_case_set_declares_its_own_story or test_binding_validation_rejects_wrong_story or test_binding_validation_rejects_forged_story_field or test_search_cases_reference_nodes_in_their_own_fixture or test_historical_search_cases_have_revisions or test_lexical_baseline_keeps_its_conclusions)']
  paths=['tests']
  if case in ('legacy','shadow','on','new'):
   paths=[x for x in j(doc/f'证据/Dot-实施自测-20261229/backend-{case}-final04freeze-command.json')['arguments'] if re.fullmatch('tests/test_\\w+.py',x)] if case!='new' else []
   if case in ('on','new'):paths.extend('tests/'+p.name for p in (back/'tests').glob('test_*.py') if re.match('test_(completeness|independent_|r2_independent_|concurrent_snapshot_boundaries|snapshot_refit_send_boundary)',p.name))
  if case=='search':paths=['tests/test_search_perf.py']
  if case=='g01':paths=['tests/test_independent_g01_before.py']
  paths=sorted(set(paths));assert all((base/x).exists() for x in paths)
  run(phase,args+paths,base,e)
def public():
 for mode in ['before','off','on']:
  base=b/'backend' if mode=='before' else back
  for s in ['completeness-public','completeness-public-supplement','completeness-timeline','C03-conditions']:
   label='B-'+mode+'-'+s
   assert not run(label,[py,scripts/'eval_completeness_baseline.py','--source',base,'--fixtures',r/'public-freeze'/s,'--output',m/label,'--checks',str(mode=='on').lower(),'--replay',1 if s.startswith('C03') else 2],base)
def deps():
 for folder in [a,b]:
  shutil.copytree(root/'e2e/node_modules/playwright-core',folder/'e2e/node_modules/playwright-core')
 src=root/'frontend/node_modules';dst=m/'node_modules'
 import _winapi
 links=[]
 for path,dirs,files in os.walk(src):
  f=Path(path)
  out=dst/f.relative_to(src)
  out.mkdir(parents=True,exist_ok=True)
  for name in dirs[:]:
   p=f/name
   if name in ['.vite','.vitest','.vite-temp','.tmp','.cache','.bin']:dirs.remove(name)
   elif p.is_junction() or p.is_symlink():
    links.append((dst/p.resolve().relative_to(src),out/name));dirs.remove(name)
  for name in files:
   if not name.startswith('.env') and not name.endswith('rc') and not (f/name).is_symlink():shutil.copyfile(f/name,out/name)
 for target,path in links:
  assert target.exists()
  _winapi.CreateJunction(str(target),str(path))
 print('package links',len(links))
def front():
 assert not run('contract',[py,'-m','scripts.dump_openapi',q/'openapi.json'])
 assert sha(q/'openapi.json')==sha(a/'frontend/openapi.json')
 for tag,args in [('schema','openapi-typescript/bin/cli.js openapi.json -o ../../schema.d.ts'),('vitest','vitest/vitest.mjs run'),('types','typescript/bin/tsc -b'),('build','vite/bin/vite.js build'),('lint','oxlint/bin/oxlint'),('build-before','vite/bin/vite.js build')]:
  f=(b if tag=='build-before' else a)/'frontend'
  ret=run(tag,['node',*('../../node_modules/'+args).split()],f,env(tag))
  if tag=='schema':assert sha(m/'schema.d.ts')==sha(f/'src/api/schema.d.ts')
def ui(tag,base=a,checks=False,strategy='candidate',spec='run-all.cjs',filters=[],extra={}):
 e=env(tag,base/'backend',checks,strategy);e.update(extra)
 return run(tag,['node','e2e/'+spec,*filters],base,e)
def journey(prefix=''):
 hist=m/(prefix+'journey-before')/'events.jsonl';snaps=m/('weaver-preview-'+prefix+'temp')
 for mode in ['before','off','on']:
  base=b if mode=='before' else a
  label=prefix+'journey-'+mode
  extra=dict(SW_METRIC_BACKEND=str(base/'backend'),SW_METRIC_EVID=str(m/label),STORYWEAVER_LLM_MODEL='fake-metrics',STORYWEAVER_CONTENT_MODEL_WINDOWS='{"fake-metrics":65536}')
  if mode=='before':extra['SW_METRIC_SNAPDIR']=str(snaps)
  else:extra['SW_METRIC_REPLAY']=str(hist)
  assert not ui(label,base,mode=='on',spec='specs/author-journey.cjs',extra=extra)
  label=prefix+'preview-'+mode
  assert not run(label,[py,scripts/'eval_completeness_preview.py','--source',base/'backend','--history',hist,'--snapshots',snaps,'--output',m/label,'--checks',str(mode=='on').lower()],base/'backend')
def browser():
 ui('ui-off')
 for f in ['completeness-','continuation-','content-policy-preview','context-policy','chapter-impact','quick-writing','interrupted-writing','draft-recovery','draft-account-isolation','one-shot-reference','author-journey','agent-handoff','local-edit']:
  ui('ui-on-'+f,checks=True,filters=[f])
 for base in [a,b]:
  for strategy in ['legacy','candidate']:
   if base==b or strategy=='legacy':ui('label-'+base.name+strategy,base,base==a,strategy,filters=['content-policy-preview'])
  name='independent-label-contract-targeted.cjs'
  shutil.copyfile(r/'R3/independent-tests'/name,base/'e2e/specs'/name)
  for strategy in ['legacy','candidate','shadow']:
   for on in ([False] if base==b else [False,True]):ui('witness-'+base.name+strategy+str(on),base,on,strategy,'specs/'+name)
if __name__=='__main__':
 for cmd in sys.argv[1:]:
  if cmd=='back':backend(['g01','off','on','legacy','shadow','legacy0','shadow0','search'])
  if cmd=='public':public()
  if cmd=='deps':deps()
  if cmd=='front':front()
  if cmd=='browser':browser()
  if cmd=='journey':journey()
  if cmd=='smoke':ui('smoke',checks=True,filters=['continuation-source-kinds'])
