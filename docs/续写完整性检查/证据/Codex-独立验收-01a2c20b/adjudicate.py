"""Second scoring pass. Original CSV is kept. Emit only aggregate indicators and anonymous codes."""
from audit import *
import csv,collections
base=Path(__file__).parent
previous=base/'H02-wire-delta.csv'
if not previous.exists():shutil.copyfile(base/'H02.csv',previous)
freeze=(base/'H02-freeze.log').read_text('utf-8-sig')
for f in ['in','key']:assert sha(q/('private-'+f+'.json')) in freeze
observations={x['k']:x for x in map(json.loads,(q/'private-on.jsonl').read_text('utf8').splitlines())}
assert len(observations)==120
why={
'VA03':'查询与原文能对齐对象，完成结果的词形判定未命中',
'VA04':'命中原因，查询和证据未建立同一对象',
'VA05':'前一段原因缺少对象对齐，后一段未进动作候选',
'VA06':'原文有动作标记，对象提取未对齐',
'VA07':'原文同时有动作与原因标记，未能对齐对象',
'VA08':'能对齐对象，来源未被标成动作或原因',
'VA09':'原文有动作标记，稿件未触发动作查询',
'VA10':'动作候选存在，查询与证据未能对齐对象',
'VB04':'原文有约定标记，稿中无适配的返乡或关系入口',
'VB07':'约定已标记，稿件未触发相应检索分支',
'VB09':'原文标为约定，稿件无返乡或见面触发词',
'VC03':'转交与使用均触发，未形成匹配的物件归属组',
'VC07':'两次状态变化都有标记，稿中未触发物件查询',
'VD03':'原文与稿件均触发知情规则，未对齐所指',
'VD04':'原文有知情标记，稿件未触发知情查询',
'VD05':'稿件未触发查询，知情候选未入组',
'VD06':'两端知情规则均触发，未对齐所指',
'VD07':'知情候选存在，未建立共同对象',
'VD08':'原文有多种标记，知情分支未对齐对象',
'VD10':'稿中触发查询，原文仅标为转交，未识别知情信息',
'WC11':'原有文字未增加，新增主动归属绑定有误',
'VB15':'误绑定并主动外发两个不相干的远章来源',
'VC11':'误绑定并增发一个远章来源，另有无依据提示'}
with previous.open(encoding='utf-8-sig') as fp:rows=list(csv.DictReader(fp))
with (base/'H02.csv').open('w',encoding='utf-8-sig',newline='') as fp:
 w=csv.DictWriter(fp,fieldnames=[*rows[0],'主动分组数','审核流程完成','匿名复核说明'])
 w.writeheader()
 for row in rows:
  k=row['编号'];o=observations[k];key=k[0];groups=o['look'][0 if key=='W' else -1]
  row['主动分组数']=len(groups);row['审核流程完成']=int(o['data']['quality']['review_complete'])
  if row['正负']=='-':
   if key=='W' and groups:
    assert any(y.get('reason')=='history_evidence' for b0 in o['data']['context_manifest'] if not b0['dropped'] for y in b0['source_refs'])
    row['结果']='误报'
   assert bool(groups)==(row['结果']=='误报')
   for field in ('基线送达','关闭送达','开启送达','实发支持条数','全部依据数'):row[field]=''
  if row['结果']=='未检出':assert not groups
  assert (k in why)==(row['结果'] not in ('全部','符合'))
  row['匿名复核说明']=why.get(k,'')
  w.writerow(row)
print(collections.Counter((x['编号'][:2],x['结果']) for x in rows))
