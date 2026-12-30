/** I02/I04. Author changes pending sources, revises the draft, and regenerates.
 * No route mocks: real UI, HTTP/SSE and a provider-side witness against a new Fake-only DB.
 */
'use strict'
const assert=require('node:assert/strict'), fs=require('node:fs'),os=require('node:os'),path=require('node:path'),crypto=require('node:crypto')
const {runSpec,openPage}=require('../lib/harness.cjs')
const temporary=fs.mkdtempSync(path.join(os.tmpdir(),'sw-completeness-ui-')), trace=path.join(temporary,'wire.jsonl')
const hash=text=>crypto.createHash('sha256').update(text).digest('hex').slice(0,16)
const read=()=>fs.existsSync(trace)?fs.readFileSync(trace,'utf8').trim().split(/\r?\n/).filter(Boolean).map(JSON.parse):[]
const timeout=45000
const ancestorText='林岚把紫檀票匣交给许禾保管，票匣底部刻有青瓷双燕印。'
const marker='青瓷双燕印'
const draft=i=>'林岚掂起紫檀票匣，许禾停下脚步。两人朝码头望去。'+['暗潮漫过台阶。','门铃响起。','灯光渐暗。','远处汽笛响了。'][i]
function wireEvidence(rows,task) {
  return rows.filter(row=>row.task===task).map(row=>({
    hash:hash(row.system+'\n'+row.user),chars:[...row.system,...row.user].length,
    marker:row.user.includes(marker)||row.system.includes(marker),
    method:row.method,
  }))
}
runSpec('completeness-review-scope',async({base,api,browser,checks})=>{
  const p=await api.json('/projects','POST',{title:'合成票匣校对'});assert.equal(p.status,201)
  async function node(title,summary,content,parent=null) {
    const r=await api.json('/projects/'+p.body.id+'/nodes','POST',{title,summary,core:summary,content,parent_id:parent});assert.equal(r.status,201);return r.body
  }
  const first=await node('泊船','待船',ancestorText+'木栈桥下水声很轻。'.repeat(6))
  const target=await node('返程','林岚和许禾沿街走向码头。','这是手稿，不会在预览中覆盖。',first.id)
  assert.equal((await api.json('/nodes/'+target.id+'/select','POST',{})).status,200)
  const {page,failedRequests,unexpectedConsole}=await openPage(browser)
  const url=base+'/projects/'+p.body.id+'/manuscript?node='+target.id
  const row=()=>page.locator('[data-context-block="adjacent_chapters"]').first()
  const button=name=>page.getByRole('button',{name,exact:true}).filter({visible:true}).last()
  const show=async()=>{
    const panel=page.locator('details').filter({has:page.locator('summary',{hasText:'上下文清单'})}).first()
    if(await panel.getAttribute('open')===null)await panel.locator('summary').click()
    await row().waitFor({timeout})
  }
  async function generate(tag,action,excluded) {
    const n=read().length
    const response=page.waitForResponse(r=>r.url().includes('/content:generate:stream')&&r.request().method()==='POST',{timeout})
    await action();const r=await response;assert.equal(r.status(),200)
    const payload=r.request().postDataJSON(),sse=await r.text()
    const done=sse.split(/\r?\n/).filter(s=>s.startsWith('data: ')).map(s=>JSON.parse(s.slice(6))).find(e=>e.type==='done')
    assert.ok(done?.result);await page.getByLabel('AI 新稿，可编辑').waitFor({timeout})
    const w=wireEvidence(read().slice(n),'writer')
    const ref=done.result.context_manifest.find(i=>i.id==='adjacent_chapters')
    const observed={generationScope:payload.author_excludes??[],reason:ref?.reason,writer:w}
    checks.check(tag+'：请求范围、相邻章清单和 Fake 实际起草保持一致',
      (payload.author_excludes??[]).includes('adjacent_chapters')===excluded &&
      Boolean(ref?.reason==='excluded_by_author')===excluded && w.length>0&&w.every(v=>v.marker===!excluded),JSON.stringify(observed))
  }
  async function audit(tag,i,excluded) {
    await page.getByLabel('AI 新稿，可编辑').fill(draft(i))
    const n=read().length, received=page.waitForResponse(r=>r.url().includes('/content:audit')&&r.request().method()==='POST',{timeout})
    await button('重新检查冲突').click({timeout})
    const r=await received;assert.equal(r.status(),200)
    const body=r.request().postDataJSON(),result=await r.json(),v=wireEvidence(read().slice(n),'semantic_audit')
    assert.equal(body.content,draft(i));assert.ok(!body.content.includes(marker))
    checks.check(tag+'：手改复检带交付稿的范围，不使用未生成的新勾选',
      (body.author_excludes??[]).includes('adjacent_chapters')===excluded,
      JSON.stringify({request:body.author_excludes??[],status:r.status(),draftHash:hash(body.content)}))
    checks.check(tag+'：审核 Fake 实收验证（标记只存在于合成历史，不在作者正文或方向）',
      v.length===1&&v[0].marker===!excluded,JSON.stringify({expectedVisible:!excluded,received:v,historyPartial:result.quality.history_partial??null,reviewComplete:result.quality.review_complete??null}))
    await page.getByText('草稿已手动修改；替换前请先重新检查台账冲突。').waitFor({state:'hidden',timeout})
  }
  await page.goto(url,{waitUntil:'networkidle'})
  async function enter(){
    await page.locator('#chapter-'+target.id).getByRole('button',{name:'AI 重写本章'}).click({timeout})
    await generate('初次打开',()=>button('直接起草').click({timeout}),false)
  }
  await enter();await show();await row().getByRole('button',{name:'排除'}).click()
  await audit('勾排除但未再生成',0,false)
  await generate('按排除重新生成',()=>button('按当前排除重新生成').click({timeout}),true)
  await audit('已按排除重生',1,true)
  await show();await row().getByRole('button',{name:'恢复'}).click()
  await audit('勾恢复但未再生成',2,true)
  await generate('恢复后另生成',()=>button('重新生成').click({timeout}),false)
  await audit('恢复后另生成',3,false)
  await button('取消').click()
  checks.check('取消预览不覆盖正式稿',(await api('/nodes/'+target.id)).body.content===target.content)
  await enter();await button('取消').click()
  checks.check('重新打开未受已取消状态影响、没有新增保存',(await api('/nodes/'+target.id)).body.content===target.content)
  checks.check('无意外浏览器错误',unexpectedConsole().length===0&&failedRequests.length===0,
      JSON.stringify([unexpectedConsole(),failedRequests]))
},{env:{STORYWEAVER_CONTINUATION_STRATEGY:'candidate',STORYWEAVER_CONTINUATION_CHECKS:'true',
  SW_COMPLETENESS_UI_TRACE:trace,
  PYTHONPATH:[path.resolve(__dirname,'probes/completeness-scope'),path.resolve(__dirname,'../../backend'),process.env.PYTHONPATH].filter(Boolean).join(path.delimiter)}})
.finally(()=>{if(fs.existsSync(trace))fs.unlinkSync(trace);fs.rmdirSync(temporary)})
