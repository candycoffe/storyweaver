/** Visual cards and 8-chapter storyboard preview, apply and undo; anonymous Fake fixture. */
'use strict'
const {runSpec,openPage}=require('../lib/harness.cjs')
runSpec('visual-adoption',async({base,api,browser,checks:{check}})=>{
  const {body:p}=await api.json('/projects','POST',{title:'匿名视觉链工程测试'})
  const root='/projects/'+p.id, ids=[]
  for(let i=0;i<8;i++){const n=await api.json(root+'/nodes','POST',{title:`第${i+1}章`,summary:'夜港寻找灯',content:`匿名样本第${i+1}章，修灯人来到候船廊。`,parent_id:ids.at(-1)??null});if(n.status!==201)throw Error('node create');ids.push(n.body.id);await api('/nodes/'+n.body.id+'/select',{method:'POST'})}
  let setting=(await api.json(root+'/setting-items','POST',{type:'character',name:'测试人物A',description:'手工人物描述',traits:{aliases:['手工别名']},tags:['手工标签']})).body
  const readSetting=async()=>(await api(root+'/setting-items')).body.items.find(x=>x.id===setting.id)
  const {page,unexpectedConsole,failedRequests}=await openPage(browser,{viewport:{width:1000,height:800}})
  const button=n=>page.getByRole('button',{name:n,exact:true}).first()
  const to=path=>page.goto(base+root+path,{waitUntil:'networkidle'})
  page.setDefaultTimeout(20000)
  let plans=0;page.on('request',r=>{if(r.method()==='POST'&&new URL(r.url()).pathname.endsWith('/shots:plan'))plans++})
  const beforeSetting=await readSetting();await to('/bible');await button('AI 生成预览').click();let dialog=page.getByRole('dialog',{name:'AI 生成设定预览'});await dialog.waitFor({timeout:30000});check('视觉设定生成只预览',JSON.stringify(await readSetting())===JSON.stringify(beforeSetting));await dialog.getByRole('button',{name:'取消',exact:true}).click();await dialog.waitFor({state:'hidden'});check('取消不修改设定',JSON.stringify(await readSetting())===JSON.stringify(beforeSetting));
  await button('AI 生成预览').click();await dialog.waitFor({timeout:30000});const checks=dialog.getByRole('checkbox');for(const b of await checks.all())await b.uncheck();await dialog.getByRole('checkbox',{name:'描述',exact:true}).check();await dialog.getByRole('button',{name:'采用并保存',exact:true}).click();await dialog.waitFor({state:'hidden'});await button('撤销本次 AI 采用').waitFor();const adopted=await readSetting();check('仅所选人物描述发生改变',adopted.description!==beforeSetting.description&&JSON.stringify(adopted.traits)===JSON.stringify(beforeSetting.traits)&&JSON.stringify(adopted.tags)===JSON.stringify(beforeSetting.tags));await button('撤销本次 AI 采用').click();await button('撤销本次 AI 采用').waitFor({state:'hidden'});const restored=await readSetting();check('人物卡撤销恢复原有业务字段',restored.description===beforeSetting.description&&JSON.stringify(restored.traits)===JSON.stringify(beforeSetting.traits)&&JSON.stringify(restored.tags)===JSON.stringify(beforeSetting.tags))
  const old=(await api.json(root+'/shots','POST',{node_id:ids[0],narration:'手工旧镜头'})).body
  const locked=(await api.json(root+'/shots','POST',{node_id:ids[1],narration:'已锁定旧镜头'})).body;await api('/shots/'+locked.id+'/lock',{method:'POST'})
  const readShots=async()=>(await api(root+'/shots')).body;const beforeShots=await readShots();
  await to('/shots');await button('生成').click();await button('预览替换现有镜头').click();await button('采用并保存分镜').waitFor({timeout:60000});check('分镜候选生成无正式镜头写入',JSON.stringify(await readShots())===JSON.stringify(beforeShots));const jobSummary=(await api(root+'/shots-jobs')).body.find(j=>j.preview_state==='ready');const job1=(await api('/shots-jobs/'+jobSummary.id)).body;check('8章都有有效预览镜头和提示词',ids.every(id=>job1.preview_shots.some(s=>s.node_id===id&&s.positive_prompt)));
  await page.reload({waitUntil:'networkidle'});await button('采用并保存分镜').waitFor({timeout:30000});const job2=(await api(root+'/shots-jobs')).body.find(j=>j.preview_state==='ready');check('分镜生成结果刷新恢复，不重复提交',job1.id===job2.id&&plans===1,JSON.stringify({firstJob:job1.id,reloadedJob:job2.id,planPostCount:plans}));
  await button('采用并保存分镜').click();await button('撤销本次分镜采用').waitFor();const saved=await readShots();check('采用后锁定镜头保留、旧未锁镜头被替换',saved.items.some(x=>x.id===locked.id)&&!saved.items.some(x=>x.id===old.id)&&ids.every(id=>saved.items.some(x=>x.node_id===id)));
  const exportCheck=(await api(root+'/export/check')).body;check('分镜导出前检查覆盖8章',exportCheck.path_total===8&&exportCheck.path_covered===8);
  await button('撤销本次分镜采用').click();await button('撤销本次分镜采用').waitFor({state:'hidden'});check('撤销分镜精确恢复旧镜头及锁定',JSON.stringify(await readShots())===JSON.stringify(beforeShots));
  check('无异常网络或控制台',!unexpectedConsole().length&&!failedRequests.length,[...unexpectedConsole(),...failedRequests].join(' | '))
})
