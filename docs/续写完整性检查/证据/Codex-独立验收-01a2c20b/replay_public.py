"""Independent regression runner for public synthetic cases only. Creates a new directory, never reuses a project DB."""
import tempfile,sys,os,shutil,xml.etree.ElementTree as ET
from pathlib import Path
import audit
def main():
 if not sys.flags.utf8_mode:raise SystemExit('use -B -X utf8')
 dest=Path(tempfile.mkdtemp(prefix='sw-review-')).resolve()
 print('Independent evidence directory',dest,flush=True)
 audit.q=dest;audit.m=dest/'completeness-20261229'
 audit.a=audit.m/'actual';audit.b=audit.m/'before'
 audit.back=audit.a/'backend';audit.scripts=audit.back/'scripts'
 audit.freeze(True)
 folder=Path(__file__).parent
 sources={'independent':'extra','pair':'increment','scope_corrected':'scope','history_context':'history_context','public_wire':'public_wire'}
 files=[]
 for name,src in sources.items():
  text=(folder/f'probe_{src}.py').read_text('utf-8-sig')
  if src=='scope':
   text=text.replace('context_pack,continuation_checks','continuation_fit,continuation_checks').replace("context_pack,'pack'","continuation_fit,'pack'")
  file=audit.back/'tests'/f'test_qa_{name}.py'
  with file.open('x',encoding='utf8') as fp:fp.write(text)
  files.append(file)
 results=dest/'received';results.mkdir()
 e=audit.env('replay',audit.back,True);e['QA_RESULTS']=str(results)
 xml=dest/'replay.xml'
 rc=audit.run('replay',[audit.py,'-m','pytest','-q','-s','--tb=short','-p','no:cacheprovider','--junitxml',xml,*files],audit.back,e)
 tests=ET.parse(xml).findall('.//testcase')
 print('cases',len(tests),'failed',sum(t.find('failure') is not None for t in tests),'errors',sum(t.find('error') is not None for t in tests))
 print('Log',dest/'replay.log')
 if len(tests)!=69:raise SystemExit('unexpected case count')
 if '--compare' in sys.argv:
  import csv
  selected={'extra-on','paired-on','history-context','wire-on'}
  with (folder/'测试逐例.csv').open(encoding='utf-8-sig') as fp:
   baseline={(f,n,status) for group,f,n,status,*_ in csv.reader(fp) if group in selected}
  observed={(x.get('classname').split('.')[1]+'.py',x.get('name'),'失败' if x.find('failure') is not None else '通过') for x in tests}
  evidence=folder/('compare-'+dest.name)
  evidence.mkdir()
  for f in [xml,dest/'replay.log',dest/'commands.jsonl']:shutil.copyfile(f,evidence/f.name)
  print('Matched cases',len(observed & baseline),'symmetric difference',len(observed ^ baseline),flush=True)
  if observed!=baseline:raise SystemExit('results differ from the prior observations')
 return rc
if __name__=='__main__':sys.exit(main())
