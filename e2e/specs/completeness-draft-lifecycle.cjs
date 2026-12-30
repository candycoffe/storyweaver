/** I02/I04: real browser draft ownership, interrupted replacement and old session compatibility.
 * The explicitly labelled historical/partial UI replay mutates a temporary anonymous *session*
 * fixture only; it is not counted as evidence for the back-end's historical retrieval accuracy.
 */
'use strict'
const assert=require('node:assert/strict')
const {runSpec,openPage}=require('../lib/harness.cjs')
const timeout=30000
runSpec('completeness-draft-lifecycle',async({base,api,browser,checks:{check}})=>{
 const {body:project}=await api.json('/projects','POST',{title:'合成旧港口试稿',inspiration:'修匠沿着堤岸走来。'})
 const root='/projects/'+project.id
 const {page}=await openPage(browser)
 const button=name=>page.getByRole('button',{name,exact:true}).filter({visible:true}).last()
 const text=page.getByLabel('AI 新稿，可编辑'), generation='**/content:generate:stream', audit='**/content:audit'
 let generators=0,rechecks=0
 page.on('request',r=>{if(r.method()!=='POST')return;if(r.url().includes('/content:generate'))generators++
 if(r.url().includes('/content:audit'))rechecks++})
 await page.goto(base+root+'/tree',{waitUntil:'networkidle'})
 await button('AI 写作设置').click()
 const setting=page.getByRole('dialog',{name:'AI 写作设置'})
 await setting.getByRole('button',{name:'仅本次',exact:true}).click()
 await setting.getByRole('button',{name:'添加',exact:true}).click()
 const reference='这是一条本轮限定的合成参考。'
 await setting.getByLabel('参考文字').fill(reference)
 await setting.getByRole('button',{name:'应用本次',exact:true}).click()
 await button('直接写开篇').click();await text.waitFor({timeout})
 const original=await text.inputValue(),firstDraft='修匠合上工具箱，向码头走去。',nextDraft='修匠拉下船篷，向桥洞走去。'
 await text.fill(firstDraft)
 let unhold, seen
 const reached=new Promise(ok=>{seen=ok}),barrier=new Promise(ok=>{unhold=ok})
 await page.route(audit,async route=>{
   // The real HTTP endpoint completes, but the network delivers its answer after another edit.
   const result=await route.fetch()
   seen(route.request().postDataJSON())
   await barrier
   await route.fulfill({response:result})
 },{times:1})
 const firstCheck=page.waitForResponse(r=>r.url().includes('/content:audit'),{timeout})
 await button('重新检查冲突').click();const initialBody=await reached
 await text.fill(nextDraft);unhold()
 await firstCheck;await page.getByRole('button',{name:'重新检查冲突'}).last().waitFor({timeout})
 check('旧稿审核响应不能令另一稿可采纳',await button('采用并保存').isDisabled()&&await text.inputValue()===nextDraft)
 check('手改检查沿用这份稿自己的临时参考',initialBody.settings?.reference_text===reference)
 const secondCheck=page.waitForResponse(r=>r.url().includes('/content:audit'),{timeout})
 await button('重新检查冲突').click();assert.equal((await secondCheck).status(),200)
 await page.waitForFunction(()=>Array.from(document.querySelectorAll('button')).some(b=>b.textContent.includes('采用并保存')&&!b.disabled),null,{timeout})

 // Sync fallback is forbidden for an error after partial SSE. Existing draft+scope must survive.
 const fragment='独立未成功片段，不得冒充当前稿。'
 await page.route(generation,r=>r.fulfill({status:200,contentType:'text/event-stream',
   body:'data: '+JSON.stringify({type:'delta',text:fragment})+'\n\n'}),{times:1})
 await button('重新生成').click()
 await page.getByText(/生成连接中断/).waitFor({timeout})
 check('失败轮保持原稿和已验版本，不将未完成片段套给上一稿',
   await text.inputValue()===nextDraft&&original!==nextDraft&&!await button('采用并保存').isDisabled())
 await button('稍后继续').click()
 const beforeOpen=generators;await page.goto(base+root+'/manuscript',{waitUntil:'networkidle'})
 const reopen=async()=>{await button('继续试写本章').click();await text.waitFor({timeout})}
 await reopen()
 check('恢复草稿不调用模型',generators===beforeOpen&&await text.inputValue()===nextDraft)
 const receive=page.waitForResponse(r=>r.url().includes('/content:audit'),{timeout})
 await text.fill(nextDraft+'潮位开始下降。');await button('重新检查冲突').click()
 const review=await receive
 check('恢复草稿复检通过真实请求保留原稿约束',review.status()===200&&review.request().postDataJSON().settings?.reference_text===reference)
 await button('稍后继续').click()
 async function setSnapshot(mode) {
   await page.evaluate(({projectId,mode})=>{
     const k=Object.keys(sessionStorage).find(s=>s.includes(projectId)&&s.includes('.complete.'));if(!k)throw Error('No synthetic quick draft')
     const saved=JSON.parse(sessionStorage.getItem(k));saved.draft=saved.result.content
     const q=saved.result.quality
     q.semantic='pass';q.semantic_findings=[];q.notes=[]
     for(const field of ['review_complete','history_partial','window_verified','comparison_chars'])delete q[field]
     if(mode==='legacy'){delete saved.result.reviewScope}
     else if(mode==='history'){q.history_partial=true;q.review_complete=true}
     else if(mode==='incomplete'){q.history_partial=false;q.review_complete=false}
     sessionStorage.setItem(k,JSON.stringify(saved))
   },{projectId:project.id,mode})
 }
 async function details(){const more=page.locator('details').filter({has:page.locator('summary',{hasText:'更多文风与语义检查'})}).last()
   if(await more.getAttribute('open')===null)await more.locator('summary').first().click();return more}
 for(const type of ['history','incomplete','legacy']){
   await setSnapshot(type);await reopen();const more=await details(), body=await more.innerText()
   if(type==='legacy'){
     check('无新增字段旧缓存可打开且不推断隐藏材料',body.includes('语义体检：通过')&&!body.includes('部分历史依据尚未核实'))
     await text.fill('船靠上旧码头。')
     const r=page.waitForResponse(resp=>resp.url().includes('/content:audit'),{timeout})
     await button('重新检查冲突').click();const b=(await r).request().postDataJSON()
     check('无历史范围的旧缓存按独立复检，不从正文或上次方向提升许可',
       !Object.hasOwn(b,'settings')&&!Object.hasOwn(b,'direction')&&!Object.hasOwn(b,'included_sources'))
   }else{
     check(type==='history'?'显示历史待核，与正文核对分开（快照呈现夹具）':'未完成正文审核不显示通过（快照呈现夹具）',
       body.includes(type==='history'?'部分历史依据尚未核实':'本次审核未完成')&&
       !body.includes(type==='history'?'本次审核未完成':'部分历史依据尚未核实')&&
       !body.includes('语义体检：通过')&&!body.includes('%')&&!body.includes('秘密'))
   }
   await button('稍后继续').click()
 }
 check('只打开缓存和检查说明没有隐式生成或审核',generators===beforeOpen&&rechecks===4,JSON.stringify({generators,beforeOpen,rechecks}))
 const tree=(await api(root+'/tree')).body
 check('全程预览及重开没有正式写入',tree.nodes.every(node=>!node.content))
},{env:{STORYWEAVER_CONTINUATION_STRATEGY:'candidate',STORYWEAVER_CONTINUATION_CHECKS:'true'}})
