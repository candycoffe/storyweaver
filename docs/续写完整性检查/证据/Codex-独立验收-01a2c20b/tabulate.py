from audit import *
from collections import defaultdict,Counter
import statistics,csv,uuid,xml.etree.ElementTree as ET,zipfile,math
out=Path(__file__).parent
def table(name,rows):
 with (out/(name+'.csv')).open('w',encoding='utf-8-sig',newline='') as fp:csv.writer(fp).writerows(rows)
def lines(f):return [json.loads(x) for x in f.read_text('utf-8-sig').splitlines()]
def p95(x):return sorted(x)[math.ceil(.95*len(x))-1]
def result(x):return [round(statistics.median(x),3),round(p95(x),3)]
def perf_table():
 result_rows=[['轮次','章:记录','命中','实长','对数','差值中位','新增P95']+[mode+kind+stat for mode in ['关','开'] for kind in ['总','装配','反查','审核准备'] for stat in ['中位','P95']]+['关SELECT','开SELECT','开快照次数','开快照中位','开快照P95','开验证次数','开验证中位','开验证P95','开分类中位','开分类P95','P95所在配对','该对关闭耗时','该对开启耗时','结论']]
 for wave,suffix in enumerate(['pairs','pairs-observed','pairs-cross'],1):
  tab=defaultdict(list)
  for z in lines(m/suffix/'raw.jsonl'):
   u,v=z['False'],z['True']
   assert u['pair']==v['pair'] and u['calls']==v['calls']==2 and u['content_sha']==v['content_sha']
   assert abs(v['local_ms']-u['local_ms']-z['increment_ms'])<.001
   for obj in [u,v]:
    w=obj['actual_budget'][0]
    assert w['input_chars']==obj['W'] and w['estimated_input_tokens']+w['reserved_output']<=w['window'] and w['optional_chars']<=20000
   tab[z['size'],z['density']].append(z)
  assert len(tab)==16
  for (size,density),allrows in tab.items():
   assert [x['True']['pair'] for x in allrows]==list(range(-4,20))
   rows=allrows[4:]; worst=sorted(rows,key=lambda x:x['increment_ms'])[18]
   data=[wave,size,density,worst['True']['article_chars'],len(rows),*result([x['increment_ms'] for x in rows])]
   for mode in ['False','True']:
    data+=result([x[mode]['local_ms'] for x in rows])
    for stage in ('assemble_ms','reverse_ms','semantic_preparation_ms'):data+=result([x[mode]['stages'][stage] for x in rows])
   for mode in ['False','True']:data.append('/'.join(map(str,sorted({x[mode]['select_count'] for x in rows}))))
   for name in ['snapshot','verify','classify']:
    if name!='classify':data+=[worst['True']['timers'].get(name,{}).get('num','')]
    data+=result([x['True']['timers'][name]['ms'] for x in rows]) if wave==2 else ['','']
   data+=[worst['True']['pair'],worst['False']['local_ms'],worst['True']['local_ms'],'压力或长章' if size not in [str(i)+':'+str(n) for i in (10,100,300) for n in (20,200)] else ('超标' if data[6]>200 else '通过')]
   assert len(data)==len(result_rows[0]);result_rows.append(data)
   if size=='300:200' and density=='many':
    print(wave,'p95 pair stages',[(x,worst[x]['stages']) for x in ['False','True']])
 table('C04',result_rows)
def ident(*args):return str(uuid.uuid5(uuid.NAMESPACE_URL,"storyweaver.public.complete/"+"/".join(map(str,args))))
def public():
 rows=[['套件','样例','策略','重复','预算','W应发','W严格送达','V应发','V送达','W禁发命中','V禁发命中','W字符','V字符','SQL','原始路径']]
 detail=[['组','案例','运行','序号','任务','模型','字符','估算token','预留','状态','结束','回复SHA','原始路径']]
 for mode in ['before','off','on']:
  ct=Counter()
  for suite in ('completeness-public','completeness-public-supplement','completeness-timeline','C03-conditions'):
   base=r/'public-freeze'/suite;exp=j(base/'judgments.json')
   for c in j(base/'inputs.json'):
    name=c['name'];expect=exp[name];history=c['bodies']; chaps={ident(name,'chapter',k):body for k,body in enumerate(history)}
    for n in range(1 if suite.startswith('C03') else 2):
     path=m/('B-'+mode+'-'+suite)/f'{name}-{n}.json'; o=j(path); calls=o['actual_calls']
     ref=path.relative_to(m).as_posix()
     for i,z in enumerate(calls):
      detail.append([mode,name,n,i+1,z['task'],z['model'],len(z['system']+z['user']),z['estimated_tokens'],z['max_output'],z['status'],z.get('finish'),z.get('output_sha'),ref])
     if suite.startswith('C03'):continue
     assert o['status']==200 and [z['task'] for z in calls]==['writer','semantic_audit']
     w,v=[z['system']+z['user'] for z in calls]
     vtext=v.replace(o['output'],'')
     refs=[z for block in o['manifest'] if not block['dropped'] for z in block['source_refs']]
     def delivered(t):
      if t not in w:return False
      if expect['group']=='letter':
       return any(t in str(rr) and any(z.get('type')=='character_relation' and z['id']==ident(name,'relation',i) for z in refs) for i,rr in enumerate(c['relations']))
      for z in refs:
       if z.get('node_id') not in chaps or 'start' not in z or z.get('type')!='node':continue
       body=chaps[z['node_id']];s=z['start'];e=z['end'];seg=body[s:e]
       if 0<=s<e<=len(body) and t in seg and seg in w and str(z['revision'])=='0' and hashlib.sha256(body.encode()).hexdigest()==z['content_hash']:return True
      return False
     ww=expect['writer'];vv=expect['review'];ff=expect['forbid']
     flags=[int(bool(ww)),int(bool(ww) and all(map(delivered,ww))),int(bool(vv)),int(bool(vv) and all(t in vtext and (t in str(c['facts']) or any(t in body and (mode!='on' or re.search(r'历史原文｜河岸纪事·'+str(i+1)+r'\][^\[]*'+re.escape(t),vtext)) for i,body in enumerate(history))) for t in vv)),int(any(t in w for t in ff)),int(any(t in vtext for t in ff))]
     if not n:ct.update(dict(zip(['wd','W','vd','V','wf','vf'],flags)));digest=o['digests']
     else:assert digest==o['digests'] and flags==rows[-1][5:11]
     rows.append([suite,name,mode,n,c['budget'],*flags,len(w),len(v),o['select_count'],ref])
  print(mode,ct)
 table('B-实发复算',rows);table('B-C03-逐调用',detail)
def tests():
 rows=[['组','文件','用例','状态','耗时秒','相对接手时哈希']]
 summary=[['组','通过','失败','跳过']]
 for p in sorted(q.glob('*.xml')):
  counts=Counter()
  for o in ET.parse(p).findall('.//testcase'):
   f=o.get('classname').split('.')[1]+'.py'
   status='失败' if o.find('failure') is not None else '跳过' if o.find('skipped') is not None else '通过'
   counts[status]+=1
   x,y=b/'backend/tests'/f,back/'tests'/f
   same='同' if x.exists() and y.exists() and sha(x)==sha(y) else '异或新增'
   rows.append([p.stem,f,o.get('name'),status,o.get('time'),same])
  summary.append([p.stem,*[counts[k] for k in summary[0][1:]]])
 table('测试逐例',rows);table('测试分组',summary)
 cmds=lines(q/'commands.jsonl')
 table('命令索引',[['标识','退出码','持续秒','目录','命令','日志']]+[[label,rc,sec,dir,subprocess.list2cmdline(argv),label+'.log'] for label,rc,sec,dir,argv in cmds])
 print('commands',len(cmds),'on failures',[(z[1],z[-1]) for z in rows if z[0]=='on' and z[3]=='失败'])
def package():
 files=[q/'commands.jsonl',*q.glob('*.log'),*q.glob('*.xml'),*m.glob('aggregate-*.json'),*m.glob('B-*.json'),*m.glob('B-*/*.json'),m/'refits']
 for name in ['pairs','pairs-observed','pairs-cross','cold-off','cold-on',*['journey-'+x for x in ['before','on','off']],*['preview-'+x for x in ['before','on','off']]]:
  files.extend((m/name).glob('*.json*'))
 for f in files:
  assert f.is_file() and not re.search(r'private|seal(?:\.|V)|\.db|\.env|node_modules',f.relative_to(q).as_posix(),re.I)
  if f.name.startswith('sealed-'):assert f.stat().st_size<300 and 'DeprecationWarning' in f.read_text('utf8')
 with zipfile.ZipFile(out/'原始复验.zip','w',zipfile.ZIP_DEFLATED,compresslevel=6) as z:
  for f in files:z.write(f,f.relative_to(m if f.is_relative_to(m) else q).as_posix())
 with zipfile.ZipFile(out/'原始复验.zip') as z:assert z.testzip() is None
 print('package',len(files))
 for name in ['adopt-ui','info-default','on','off','ui-on-content-policy-preview']:shutil.copyfile(q/(name+'.log'),out/(name+'.log'))
if __name__=='__main__':
 perf_table();tests();public();package()

