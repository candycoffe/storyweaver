from pathlib import Path
import sys,shutil,os,json,hashlib
here=Path(__file__).resolve().parent
old=here.parent/'Codex-独立验收-01a2c20b'
sys.path.insert(0,str(old))
import audit
from audit import root,r,j,sha,py
prev=audit.m
t=audit.q/'qa2'
m=t/'completeness-20261229';a=m/'actual';b=m/'before';back=a/'backend'
def init():
 assert not a.exists()
 for name,dest in [('actual',a),('baseline',b)]:
  allowed={x['path'] for x in j(r/'R3/actual-sha256.json')}
  for row in j(r/f'R3/{name}-sha256.json'):
   f=row['path']
   if f not in allowed:continue
   src=(root if name=='actual' else prev/'before')/f
   assert sha(src)==row['sha256'],f
   (dest/f).parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(src,dest/f)
  shutil.copytree(prev/dest.name/'e2e/node_modules',dest/'e2e/node_modules')
 shutil.copytree(prev/'guard',m/'guard')
 shutil.copyfile(r/'R3/independent-tests/test_independent_toggle.py',back/'tests/test_independent_toggle.py')
 shutil.copyfile(back/'tests/test_completeness_gate.py',b/'backend/tests/test_independent_g01_before.py')
 shutil.copyfile(old/'check-adopt.cjs',a/'e2e/check-adopt.cjs')
 for file in ['audit','run','profile_repeat','cross_version','capture','grade','tabulate','strategy_before']:
  code=(old/(file+'.py')).read_text('utf8').replace("sw-qa-01a2c20b')","sw-qa-01a2c20b\\qa2')")
  (t/(file+'.py')).write_text(code,'utf8')
def copy():
 files=[z['path'] for z in j(r/'R3/actual-sha256.json')]
 for extra in ('backend/app/llm/continuation_scope.py','backend/tests/test_continuation_remedy.py'):
  if (root/extra).is_file():files.append(extra)
 for f in files:
  if not (a/f).exists() or sha(root/f)!=sha(a/f):shutil.copyfile(root/f,a/f)
def qa(tag,paths=None,on=True):
 sys.path.insert(0,str(t));del sys.modules['audit']
 import audit as ctx
 env=ctx.env(tag,back,on);dest=t/tag;dest.mkdir();env['QA_RESULTS']=str(dest)
 if not paths:
  probes={'independent':'extra','pair':'increment','scope_corrected':'scope','history_context':'history_context','public_wire':'public_wire'}
  paths=[]
  for name,src in probes.items():
   code=(old/f'probe_{src}.py').read_text('utf8').replace('context_pack,continuation_checks','continuation_fit,continuation_checks').replace("context_pack,'pack'","continuation_fit,'pack'")
   path=back/'tests'/f'test_qa_{name}.py';path.write_text(code,'utf8');paths.append(str(path))
 rc=ctx.run(tag,[py,'-m','pytest','-q','--tb=short','--junitxml',t/(tag+'.xml'),*paths],back,env)
 print((t/(tag+'.log')).read_text('utf8')[-600:]);return rc
if __name__=='__main__':
 if sys.argv[1]=='init':init()
 elif sys.argv[1]=='sync':copy()
 else:copy();sys.exit(qa(sys.argv[1],sys.argv[2:]))
