from pathlib import Path
import json
r=Path(r"C:\Users\22284\AppData\Local\Temp\storyweaver-completeness-independent-beab6457fe6e496a9d679d565370f61d-r3\completeness-20261229"); old=Path(r"C:\Users\22284\AppData\Local\Temp\storyweaver-completeness-independent-beab6457fe6e496a9d679d565370f61d\completeness-20261229")
for mode,base in [('before',old),('off',r),('on',r)]:
 rows=[]
 for suite in ['completeness-public','completeness-public-supplement','completeness-timeline']:
  rows+=json.loads((base/('B-'+mode+'-'+suite)/'summary.json').read_text(encoding='utf-8-sig'))
 w=[x for x in rows if x['writer']];v=[x for x in rows if x['review']];f=[x for x in rows if x['forbidden']]
 wp=[x for x in w if all(y['valid'] for y in x['writer'])]
 vp=[x for x in v if all(y['in_comparison'] for y in x['review'])]
 fw=[x for x in f if any(y['writer'] for y in x['forbidden'])]
 fv=[x for x in f if any(y['reviewer'] for y in x['forbidden'])]
 both=[x for x in f if x in fw or x in fv]
 print(mode,'rows',len(rows),'HTTP200',sum(x['status']==200 for x in rows),'stable',sum(x['stable'] for x in rows),'W',len(wp),len(w),'V',len(vp),len(v),'forbidden cases',len(both),len(f),'W forbidden',len(fw),'V forbidden',len(fv))
 print('strict W missing',[x['case'] for x in w if x not in wp])
 c=json.loads((base/('B-'+mode+'-C03-conditions')/'summary.json').read_text(encoding='utf-8-sig'))
 print('C03', [(x['case'],x['status'],x['route_calls']) for x in c])
