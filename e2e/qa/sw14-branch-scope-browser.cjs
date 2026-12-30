'use strict'
// Dedicated real Edge + HTTP regression. Isolated temporary database, fake provider.
// Usage: node e2e/qa/sw14-branch-scope-browser.cjs <dist> <evidence.json>
const fs = require('node:fs')
const os = require('node:os')
const path = require('node:path')
const net = require('node:net')
const {spawn} = require('node:child_process')
const root = path.resolve(__dirname, '..', '..')
const dist = path.resolve(process.argv[2] || path.join(root,'frontend','dist-sw14-selftest'))
const output = path.resolve(process.argv[3])
const deps = process.env.SW_QA_DEPS || 'D:\\故事编织机'
const {chromium} = require(path.join(deps,'e2e','node_modules','playwright-core'))
const temp = fs.mkdtempSync(path.join(os.tmpdir(),'sw14-branch-ui-'))
const checks=[]
const requests=[]
const logs=[]
let app,browser,base
const sleep=ms=>new Promise(r=>setTimeout(r,ms))
function assert(name,ok,actual){
  checks.push({name,ok:!!ok,actual})
  console.log((ok?'PASS ':'FAIL ')+name+' '+JSON.stringify(actual))
  if(!ok) throw Error(name)
}
async function freePort(){
  return new Promise((res,rej)=>{
    const s=net.createServer()
    s.on('error',rej)
    s.listen(0,'127.0.0.1',()=>{const p=s.address().port;s.close(()=>res(p))})
  })
}
async function raw(p,method='GET',body) {
  const r=await fetch(base+'/api/v1'+p,{method,...(body===undefined?{}:{headers:{'content-type':'application/json'},body:JSON.stringify(body)})})
  const txt=await r.text()
  let value
  try{value=JSON.parse(txt)}catch{value=txt}
  return {status:r.status,body:value}
}
async function api(p,m='GET',b){
  const r=await raw(p,m,b)
  if(r.status>=400) throw Error(m+' '+p+' '+r.status+' '+JSON.stringify(r.body).slice(0,400))
  return r.body
}
const idList=items=>items.map(r=>r.id)
const texts=async p=>p.locator('tbody').innerText()
async function failedPathCacheTest() {
  const p=await api('/projects','POST',{title:'SW14路径失败缓存独立对照'})
  const pr='/projects/'+p.id
  const node=(title,parent_id=null)=>api(pr+'/nodes','POST',{title,summary:title,content:title,parent_id})
  const rootN=await node('缓存共根')
  const a=await node('缓存A',rootN.id)
  const b=await node('缓存B',rootN.id)
  for (const [node_id,narration] of [[a.id,'CACHE_A_VISIBLE_0520'],[b.id,'CACHE_B_VISIBLE_0520']]) {
    await api(pr+'/shots','POST',{node_id,narration})
  }
  await api('/nodes/'+a.id+'/select','POST',{})
  if(!browser)browser=await chromium.launch({channel:'msedge',headless:true})
  const page=await browser.newPage({viewport:{width:1440,height:950}})
  page.setDefaultTimeout(18000)
  await page.goto(base+pr+'/shots',{waitUntil:'networkidle'})
  await page.getByRole('cell',{name:'CACHE_A_VISIBLE_0520',exact:true}).waitFor()
  // SPA navigation retains TanStack cache in the same JS runtime.
  await page.getByRole('link',{name:'导出',exact:true}).first().click()
  await page.waitForURL('**'+pr+'/export')
  await api('/nodes/'+b.id+'/select','POST',{})
  let failures=0
  const oldLeafRequests=[]
  const pattern='**/api/v1'+pr+'/tree?include_content=false'
  const fail=async route=>{
    failures++
    await route.fulfill({status:503,contentType:'application/json',body:JSON.stringify({error:{code:'QA_TEMP_TREE_FAIL',message:'匿名隔离树请求故障'}})})
  }
  await page.route(pattern,fail)
  const onRequest=req=>{
    const u=new URL(req.url())
    if(u.pathname.endsWith('/shots')||u.pathname.endsWith('/shots-jobs')||u.pathname.endsWith('/shots/checks')) {
      if(u.searchParams.get('expected_active_leaf')===a.id)oldLeafRequests.push(req.method()+' '+u.pathname+u.search)
    }
  }
  page.on('request',onRequest)
  const failed=page.waitForResponse(resp=>resp.status()===503&&new URL(resp.url()).pathname.endsWith('/tree'))
  await page.getByRole('link',{name:'分镜',exact:true}).first().click()
  await page.waitForURL('**'+pr+'/shots')
  await failed
  await sleep(800)
  const body=await page.locator('body').innerText()
  assert('failed fresh tree cannot bind cached A leaf or request old branch',failures===1&&body.includes('当前路径加载失败')&&!body.includes('CACHE_A_VISIBLE_0520')&&oldLeafRequests.length===0,{failures,oldLeafRequests,showsTreeFailure:body.includes('当前路径加载失败'),showsCacheA:body.includes('CACHE_A_VISIBLE_0520'),body:body.slice(-400)})
  await page.unroute(pattern,fail)
  await page.getByRole('button',{name:'重试',exact:true}).click()
  await page.getByRole('cell',{name:'CACHE_B_VISIBLE_0520',exact:true}).waitFor()
  const recovered=await texts(page)
  assert('successful retry binds real B, not cached A',recovered.includes('CACHE_B_VISIBLE_0520')&&!recovered.includes('CACHE_A_VISIBLE_0520')&&oldLeafRequests.length===0,{recovered,oldLeafRequests})
  await page.close()
}
async function main(){
  if(!fs.existsSync(path.join(dist,'index.html'))) throw Error('missing dedicated dist')
  const port=await freePort()
  base='http://127.0.0.1:'+port
  const environment={...process.env,
    STORYWEAVER_LLM_PROVIDER:'fake',STORYWEAVER_LLM_MODEL:'fake-branch-ui',
    STORYWEAVER_DEEPSEEK_API_KEY:'',STORYWEAVER_MINIMAX_API_KEY:'',
    STORYWEAVER_DATABASE_URL:'sqlite:///'+path.join(temp,'data.db').replace(/\\/g,'/'),
    STORYWEAVER_UPLOAD_DIR:path.join(temp,'uploads'),
    STORYWEAVER_LEDGER_SYNC_INLINE:'true',STORYWEAVER_AGENT_INLINE:'true',
    STORYWEAVER_SUMMARY_REFRESH_ENABLED:'false',STORYWEAVER_AUTH_MODE:'local',
    PYTHONDONTWRITEBYTECODE:'1',PYTHONUTF8:'1',
  }
  // Override only the test instance's static root in memory. Never overwrite
  // the release lead's dist or change application files/configuration.
  const python = 'import sys,uvicorn; import app.main as m; from pathlib import Path; m._frontend_dist=Path(sys.argv[1]); m._frontend_root=m._frontend_dist.resolve(); uvicorn.run(m.app,host="127.0.0.1",port=int(sys.argv[2]))'
  app=spawn(path.join(deps,'backend','.venv','Scripts','python.exe'),['-c',python,dist,''+port],{
    cwd:path.join(root,'backend'),env:environment,windowsHide:true,stdio:['ignore','pipe','pipe']
  })
  app.stdout.on('data',c=>logs.push(c.toString()))
  app.stderr.on('data',c=>logs.push(c.toString()))
  for(let i=0;i<200;i++){
    try{if((await fetch(base+'/api/v1/health')).ok)break}catch{}
    if(i===199)throw Error('isolated backend never became healthy')
    await sleep(100)
  }
  const cfg=await api('/config')
  assert('isolated Fake provider',cfg.llm_provider==='fake',cfg.llm_provider)
  if(process.env.SW14_CACHE_ONLY==='1'){await failedPathCacheTest();return}
  const p=await api('/projects','POST',{title:'SW14独立浏览器分支复验'})
  const pr='/projects/'+p.id
  const node=(title,content,parent_id=null)=>api(pr+'/nodes','POST',{title,summary:title,content,parent_id})
  const r=await node('共同根','共同根：渡口')
  const a=await node('A枝','A枝北门独占标记 A_ONLY_OMIT_0510',r.id)
  const b=await node('B枝','B枝赤钥南门独占标记 B_ONLY_0510',r.id)
  const shot=(node_id,narration)=>api(pr+'/shots','POST',{node_id,narration,end_state:narration,visual_description:narration})
  const rs=await shot(r.id,'共享根末镜 ROOT_SHARED_0510')
  const as=await shot(a.id,'A专属北门 A_ONLY_OMIT_0510')
  const select=id=>api('/nodes/'+id+'/select','POST',{})
  await select(a.id)
  const aJob=await api(pr+'/shots:plan','POST',{preview:true,replace_existing:false})
  const aReady=await api('/shots-jobs/'+aJob.id)
  assert('A isolated preview ready',aReady.preview_state==='ready'&&aReady.preview_shots.every(x=>[r.id,a.id].includes(x.node_id)),{job:aJob.id,nodes:aReady.preview_shots.map(x=>x.node_id)})
  browser=await chromium.launch({channel:'msedge',headless:true})
  const page=await browser.newPage({viewport:{width:1440,height:950}})
  page.setDefaultTimeout(18000)
  page.on('pageerror',err=>logs.push('pageerror: '+err.message))
  page.on('request',req=>{
    if(req.url().includes('/api/v1/')&&req.url().includes('shots'))requests.push({method:req.method(),path:new URL(req.url()).pathname+new URL(req.url()).search})
  })
  const go=async()=>{await page.goto(base+pr+'/shots',{waitUntil:'networkidle'});await page.getByText('当前路径（含共用镜头）',{exact:true}).waitFor()}
  const rows=()=>page.locator('tbody tr')
  await go()
  await page.getByText('新分镜预览（尚未写入正式镜头）',{exact:true}).waitFor()
  const aTable=await texts(page)
  assert('A browser shows root+A and own ready preview',aTable.includes('A_ONLY_OMIT_0510')&&aTable.includes('ROOT_SHARED_0510')&&await rows().count()===2,{aTable})
  const before=(await api(pr+'/shots')).items
  await select(b.id)
  await go()
  const bTable=await texts(page)
  assert('B browser hides A and stale A preview',!bTable.includes('A_ONLY_OMIT_0510')&&bTable.includes('ROOT_SHARED_0510')&&await rows().count()===1&&(await page.getByText('新分镜预览（尚未写入正式镜头）',{exact:true}).count())===0,{bTable})
  await page.getByRole('button',{name:'生成',exact:true}).waitFor()
  await page.getByRole('button',{name:'生成',exact:true}).click()
  await page.getByRole('button',{name:'预览追加到现有镜头',exact:true}).click()
  await page.getByText('新分镜预览（尚未写入正式镜头）',{exact:true}).waitFor()
  const bJobs=await api(pr+'/shots-jobs?current_path=true')
  const bReady=await api('/shots-jobs/'+bJobs[0].id)
  assert('B generated independent preview and no write before adoption',bReady.id!==aJob.id&&bReady.preview_state==='ready'&&bReady.preview_shots.every(x=>[r.id,b.id].includes(x.node_id))&&JSON.stringify((await api(pr+'/shots')).items)===JSON.stringify(before),{job:bReady.id,origin:aJob.id,nodes:bReady.preview_shots.map(x=>x.node_id)})
  const previewCopy=await page.locator('body').innerText()
  assert('preview discloses shared-node effects',previewCopy.includes('保留锁定镜头及其他分支专属镜头')&&previewCopy.includes('共用节点和未绑定手工镜头'),true)
  await page.getByRole('button',{name:'采用并保存分镜',exact:true}).click()
  await page.getByRole('button',{name:'撤销本次分镜采用',exact:true}).waitFor()
  const adopted=(await api(pr+'/shots')).items
  const bScoped=(await api(pr+'/shots?current_path=true')).items
  assert('B adoption preserves A, B table no sibling',idList(adopted).includes(as.id)&&bScoped.some(x=>x.node_id===b.id)&&!bScoped.some(x=>x.node_id===a.id),{all:adopted.map(x=>({id:x.id,node:x.node_id})),visible:bScoped.map(x=>x.node_id)})
  await page.getByRole('button',{name:'撤销本次分镜采用',exact:true}).click()
  await page.getByText('已恢复采用前的镜头',{exact:true}).waitFor()
  assert('B browser undo restores entire prior state',JSON.stringify((await api(pr+'/shots')).items)===JSON.stringify(before),true)
  const bs1=await shot(b.id,'B专属第一镜 B1_DISPLAY_0510')
  const bs2=await shot(b.id,'B专属第二镜 B2_DISPLAY_0510')
  await go()
  const aBefore=(await api(pr+'/shots')).items.find(x=>x.id===as.id)
  const reorder=page.waitForResponse(resp=>resp.request().method()==='POST'&&resp.url().includes('/shots/reorder?current_path=true'))
  await page.getByRole('row').filter({hasText:'B2_DISPLAY_0510'}).dragTo(page.getByRole('row').filter({hasText:'B1_DISPLAY_0510'}))
  const ordered=await reorder
  const listed=(await api(pr+'/shots?current_path=true')).items
  assert('B browser drag sends scoped reorder, no sibling row change',ordered.status()===200&&idList(listed).indexOf(bs2.id)<idList(listed).indexOf(bs1.id)&&JSON.stringify((await api(pr+'/shots')).items.find(x=>x.id===as.id))===JSON.stringify(aBefore),{http:ordered.status(),ids:idList(listed)})
  const lock=page.waitForResponse(resp=>resp.request().method()==='POST'&&resp.url().includes('/shots:lock?current_path=true'))
  await page.getByRole('button',{name:'锁定全部',exact:true}).click()
  const locked=await lock
  const allAfter=(await api(pr+'/shots')).items
  assert('B browser scoped batch lock leaves A unlocked',locked.status()===200&&allAfter.find(x=>x.id===as.id).approved_at===null&&[rs.id,bs1.id,bs2.id].every(id=>!!allAfter.find(x=>x.id===id).approved_at),{status:locked.status(),a:allAfter.find(x=>x.id===as.id).approved_at})
  await select(a.id)
  await go()
  const returnedA=await texts(page)
  assert('switching back to A shows preserved A and hides B',returnedA.includes('A_ONLY_OMIT_0510')&&!returnedA.includes('B1_DISPLAY_0510')&&!returnedA.includes('B2_DISPLAY_0510'),{returnedA})
  assert('actual browser queried scoped list and scoped jobs',requests.some(q=>q.path.includes('/shots?current_path=true'))&&requests.some(q=>q.path.includes('/shots-jobs?current_path=true')),requests.filter(q=>q.path.includes('current_path')).map(q=>q.method+' '+q.path))
  if(process.env.SW14_STALE_PROBE!=='0'){
  // Stale visible B page (another tab/device selects A before clicking).
  // Do not simulate requests: use the actual browser buttons.
  async function staleFixture(label) {
    const p2=await api('/projects','POST',{title:'SW14旧标签冲突 '+label})
    const pr2='/projects/'+p2.id
    const addNode=(title,content,parent_id=null)=>api(pr2+'/nodes','POST',{title,summary:title,content,parent_id})
    const r2=await addNode('共根','共根')
    const a2=await addNode('A','A独占',r2.id)
    const b2=await addNode('B','B独占',r2.id)
    const sa=await api(pr2+'/shots','POST',{node_id:a2.id,narration:'STALE_A_LOCK_'+label})
    const sb=await api(pr2+'/shots','POST',{node_id:b2.id,narration:'STALE_B_VIS_'+label})
    await select(b2.id)
    await page.goto(base+pr2+'/shots',{waitUntil:'networkidle'})
    await page.getByRole('cell',{name:'STALE_B_VIS_'+label,exact:true}).waitFor()
    const old=await texts(page)
    // Normal selection from another client while this visible page remains open.
    await select(a2.id)
    return {pr2,r2,a2,b2,sa,sb,old,visible:await texts(page)}
  }
  const lockScope=await staleFixture('lock')
  const lockWait=page.waitForResponse(resp=>resp.request().method()==='POST'&&resp.url().includes('/shots:lock'))
  await page.getByRole('button',{name:'锁定全部',exact:true}).click()
  const lockResult=await lockWait
  const lockAfter=(await api(lockScope.pr2+'/shots')).items
  const aLocked=!!lockAfter.find(x=>x.id===lockScope.sa.id).approved_at
  const bLocked=!!lockAfter.find(x=>x.id===lockScope.sb.id).approved_at
  const lockOk=lockResult.status()===409&&!aLocked&&!bLocked
  const lockEvidence={http:lockResult.status(),oldPage:lockScope.old,visibleBeforeClick:lockScope.visible,aLocked,bLocked}
  checks.push({name:'stale B page lock never mutates A',ok:lockOk,actual:lockEvidence})
  console.log((lockOk?'PASS ':'FAIL ')+'stale visible B lock '+JSON.stringify(lockEvidence))
  if(lockOk){
    await page.getByRole('button',{name:'刷新并核对当前路径',exact:true}).waitFor()
    assert('409 preserves old B visible content before explicit refresh',(await texts(page)).includes('STALE_B_VIS_lock'),await texts(page))
    await page.getByRole('button',{name:'刷新并核对当前路径',exact:true}).click()
    await page.getByRole('cell',{name:'STALE_A_LOCK_lock',exact:true}).waitFor()
    assert('explicit refresh reveals actual A without wrong write',!(await texts(page)).includes('STALE_B_VIS_lock'),await texts(page))
  }
  const planScope=await staleFixture('plan')
  await page.getByRole('button',{name:'生成',exact:true}).click()
  const planWait=page.waitForResponse(resp=>resp.request().method()==='POST'&&resp.url().includes('/shots:plan'))
  await page.getByRole('button',{name:'预览替换现有镜头',exact:true}).click()
  const planResult=await planWait
  const planJobs=await api(planScope.pr2+'/shots-jobs')
  const planJob=planJobs.length?await api('/shots-jobs/'+planJobs[0].id):null
  const planOk=planResult.status()===409&&planJobs.length===0
  const planEvidence={http:planResult.status(),oldPage:planScope.old,visibleBeforeClick:planScope.visible,A:planScope.a2.id,B:planScope.b2.id,jobs:planJobs.length,generatedNodes:planJob?.preview_shots?.map(x=>x.node_id)}
  checks.push({name:'stale B page plan never starts A job',ok:planOk,actual:planEvidence})
  console.log((planOk?'PASS ':'FAIL ')+'stale visible B plan '+JSON.stringify(planEvidence))
  if(planOk){
    await page.getByRole('button',{name:'刷新并核对当前路径',exact:true}).waitFor()
    assert('409 rejects stale plan without silently switching B',(await texts(page)).includes('STALE_B_VIS_plan'),await texts(page))
  }
  assert('all new scoped browser requests carry expected leaf',requests.filter(q=>q.path.includes('current_path=true')).every(q=>q.path.includes('expected_active_leaf='))&&requests.some(q=>q.method==='POST'&&q.path.includes('/shots:plan?expected_active_leaf=')),true)
  }
  await failedPathCacheTest()
}
main().catch(e=>{checks.push({name:'fatal',ok:false,actual:String(e.stack).slice(0,1400)});console.error(e.stack)})
.finally(async()=>{
  if(browser)await browser.close()
  if(app){app.kill();await sleep(500)}
  fs.writeFileSync(output,JSON.stringify({checks,requests,logs:logs.slice(-25),provider:'fake',dist},null,2),'utf8')
  // Delete only the isolated fixture directory constructed above.
  const actual=fs.realpathSync(temp), tmpRoot=fs.realpathSync(os.tmpdir())
  const rel=path.relative(tmpRoot,actual)
  if(rel.startsWith('sw14-branch-ui-')&&!rel.includes(path.sep))fs.rmSync(actual,{recursive:true,force:true})
  const passing=checks.filter(c=>c.ok).length
  console.log('RESULTS '+passing+'/'+checks.length+' '+output)
  process.exitCode=passing===checks.length?0:1
})
