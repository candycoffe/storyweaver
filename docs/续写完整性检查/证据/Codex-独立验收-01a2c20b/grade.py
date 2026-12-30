from audit import *
from collections import Counter
import csv
inputs=j(q/'private-in.json');truth=j(q/'private-key.json')
def assess(mode):
 results={}
 for line in (q/f'private-{mode}.jsonl').read_text('utf8').splitlines():
  row=json.loads(line); k=row['k'];case=inputs[k]; t=truth[k];stage=k[0]
  calls=row['calls']; quality=row['data']['quality']
  assert row['status']==200 and [x[0] for x in calls]==['W','V'] and len(row['logs'])==2 and not quality['blocked'] and not quality['rewrite_rounds'],k
  wire=calls[0 if stage=='W' else 1][2];bodies=case['bodies']
  refs=[]
  if stage=='W':
   for block in row['data']['context_manifest']:
    if block['dropped']:continue
    for x in block.get('source_refs',[]):
     if x.get('source_kind')=='node' and 'start' in x:refs.append([x['node_id'],x['revision'],x['content_hash'],x['start'],x['end']])
  else:
   wire=wire.replace(case['draft'],'')
   for x in row['ev']:
    assert x['body'] in wire
    refs.append(x['ref'][1:])
   if mode!='on':assert not any(y in wire for y in t['meaning'])
  actual={}
  for node,rev,h,start,end in refs:
   i=row['ids'].index(node); txt=bodies[i]
   assert hashlib.sha256(txt.encode()).hexdigest()==h and str(rev)=='0' and 0<=start<end<=len(txt) and txt[start:end] in wire,(k,mode,i)
   actual[i]=txt[start:end]
  match=[actual.get(i)==bodies[i] for i in t['source']]
  alert=any('前文是否已取回' in x for x in quality.get('notes',[]))
  ok=all(match) or (t['allow_newer_only'] and match[0] and match[-1])
  extra={i for i in actual if i<7 and not (t['positive'] and i in t['source'])}
  results[k]=dict(ok=int(ok),count=sum(match),alert=int(alert),extra=extra,parts=len(match),short=[i for i in t['source'] if i in actual and actual[i]!=bodies[i]],chars=len(wire),partial=int(bool(quality.get('history_partial'))),inwire=sum(t in wire for t in truth[k]['meaning']),wlen=sum(map(len,calls[0][1:3])),vlen=sum(map(len,calls[1][1:3])))
 return results
pre,off,on=map(assess,['before','off','on'])
print('off differences',sum(pre[k]!=off[k] for k in pre))
with (Path(__file__).parent/'H02.csv').open('w',encoding='utf-8-sig',newline='') as f:
 w=csv.writer(f); w.writerow(['编号','正负','全部依据数','基线送达','关闭送达','开启送达','实发支持条数','结果','新增无关远章数','取回提示','部分提示','旧W字符','新W字符','旧V字符','新V字符'])
 for k,t in truth.items():
  l=pre[k];u=on[k]
  positive=t['positive'];n=len(u['extra']-l['extra'])
  bad=(u['alert'] or (t.get('negative_test')!='note' and any(i in u['extra']-l['extra'] for i in t['source'])))
  result=('全部' if u['ok'] else '部分' if u['count'] else '仅提示' if u['partial'] or u['alert'] else '未检出') if positive else ('误报' if bad else '符合')
  if u['short'] or u['inwire']!=u['count']:print('review',k,u['short'],u['inwire'],u['count'])
  w.writerow([k,'+' if positive else '-',u['parts'],l['ok'],off[k]['ok'],u['ok'],u['count'],result,n,u['alert'],u['partial'],l['wlen'],u['wlen'],l['vlen'],u['vlen']])
for stage in 'WV':
 for typ in 'ABCD':
  keys=[k for k in truth if k.startswith(stage+typ) and truth[k]['positive']]
  print(stage+typ,sum(pre[k]['ok'] for k in keys),sum(on[k]['ok'] for k in keys),[k for k in keys if not on[k]['ok']])
