"""Recheck the report without publishing holdout text. All paths refer to this independent acceptance only."""
from audit import *
from collections import Counter
from zipfile import ZipFile
import csv,xml.etree.ElementTree as ET
out=Path(__file__).parent.resolve()
report=doc/'独立验收报告.md'
assert sha(doc/'实施方案.md')=='876B9D814ABF680E3D99FE3D11CB843B24467196339684B1376A666B0D389806'
assert sha(doc/'验收矩阵.md')=='06BB7552CEDFCBF8B343E78600B0E7CC76774C2D8C345F43F7DA15E1B5D50107'
text=report.read_text('utf8')
standard=re.findall(r'^\| ([A-Z]\d\d) \|',(doc/'验收矩阵.md').read_text('utf8'),re.M)
units=re.findall(r'^\| ([A-Z]\d\d) \| (.*?) \| (.*?) \|$',text,re.M)
assert len(units)==48 and standard==[u[0] for u in units]
assert Counter(x[1] for x in units)=={'通过':29,'未通过':17,'部分':2}
with (out/'48项判定.csv').open('w',encoding='utf-8-sig',newline='') as f:
 w=csv.writer(f); w.writerow(['编号','独立判定','变体结果和证据']);w.writerows(units)
print('matrix',len(units),Counter(x[1] for x in units))
sealed={}
freeze=(out/'H02-freeze.log').read_text('utf-8-sig')
for f in ['in','key']:
 path=q/('private-'+f+'.json')
 assert sha(path) in freeze and len(j(path))==120
sealed['freeze_log_sha256']=sha(out/'H02-freeze.log')
for mode in ['before','off','on']:
 path=q/f'private-{mode}.jsonl'
 rows=list(map(json.loads,path.read_text('utf8').splitlines()))
 assert len({x['k'] for x in rows})==len(rows)==120
 assert all(x['status']==200 and [v[0] for v in x['calls']]==['W','V'] and not x['data']['quality']['blocked'] and not x['data']['quality']['rewrite_rounds'] and len(x['logs'])==2 and all(y[1]=='success' for y in x['logs']) for x in rows)
 sealed[mode]={'samples':len(rows),'calls':sum(len(x['calls'])for x in rows),'successful_log_entries':sum(len(x['logs'])for x in rows),'private_capture_sha256':sha(path)}
with (out/'H02.csv').open(encoding='utf-8-sig') as f:
 rows=list(csv.DictReader(f))
 assert len(rows)==120 and len(set(r['编号'] for r in rows))==120
 for stage in 'WV':
  items=[v for v in rows if v['编号'][0]==stage]
  assert len(items)==60
  t=Counter(v['结果'] for v in items)
  assert t['全部']==(40 if stage=='W' else 20) and t['误报']==(1 if stage=='W' else 2)
  assert all(v['匿名复核说明'] for v in items if v['结果'] in ('误报','未检出'))
  sealed[stage]=dict(t)
sealed['anonymous_graded_sha256']=sha(out/'H02.csv')
(out/'H02-核验.json').write_text(json.dumps(sealed,ensure_ascii=False,indent=2),'utf8')
with ZipFile(out/'原始复验.zip') as z:
 assert len(set(z.namelist()))==len(z.namelist())==750 and z.testzip() is None
 assert all(not re.search(r'private|\.env|(?:\.db|\.sqlite)(?:$|-)|seal(?:V)?\.(txt|py)',f,re.I) for f in z.namelist())
 for f in ['sealed-before.log','sealed-off.log','sealed-on.log']:
  assert z.read(f).decode('utf8').strip().endswith('# noqa') and 'DeprecationWarning' in z.read(f).decode('utf8') and len(z.read(f))<300
 for group in ('pairs','pairs-observed','pairs-cross'):
  rows=[json.loads(x) for x in z.read(group+'/raw.jsonl').splitlines()]
  assert len(rows)==384 and sum(x['True']['pair']>=0 for x in rows)==320
 for f,n in [('on.xml',9),('off.xml',0),('g01.xml',4),('c05-before.xml',0),('wire-before.xml',0),('wire-on.xml',0),('wire-off.xml',0)]:
  assert len(ET.fromstring(z.read(f)).findall('.//failure'))==n
 print('zip',len(z.namelist()),'CRC OK')
refs=re.findall(r'\]\(([^)\n]*)\)',text)
assert all((doc/url).exists() for url in refs if not url.endswith('SHA256.txt'))
for f in out.glob('*.py'):ast.parse(f.read_text('utf-8-sig'))
files=[report]+sorted(f for f in out.rglob('*') if f.is_file() and f.name!='SHA256.txt')
assert all(f.resolve().is_relative_to(doc) for f in files)
index=out/'SHA256.txt'
index.write_text(''.join(sha(f)+'  '+f.relative_to(doc).as_posix()+'\n' for f in files),'utf8')
for line in index.read_text('utf8').splitlines():
 h,file=line.split('  ',1);assert sha(doc/file)==h
assert all((doc/url).exists() for url in refs)
print('verified files',len(files),'links',len(refs),'report',sha(report))
