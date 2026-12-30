/** Independent label witness; reproduces original content-policy-preview fixture and navigation, but records actual DOM and SSE. */
'use strict'
const path=require('node:path'),assert=require('node:assert/strict')
const runtime=path.resolve(process.env.SW_LABEL_RUNTIME||'')
assert.ok(['ui-before-runtime','work'].includes(path.basename(runtime))&&path.basename(path.dirname(runtime))==='completeness-20261229')
const {runSpec,openPage}=require(path.join(runtime,'e2e/lib/harness.cjs'))
runSpec('content-policy-label-witness',async({base,api,browser,checks:{check}})=>{
 const project=await api.json('/projects','POST',{title:'正文策略 E2E'});assert.equal(project.status,201)
 let parentId=null,nodeId=null
 for(let index=1;index<=3;index++){
   const r=await api.json('/projects/'+project.body.id+'/nodes','POST',{title:'第'+index+'章',summary:'事件'+index,core:'核心'+index,content:('第'+index+'章正文标记。').repeat(30),parent_id:parentId})
   assert.equal(r.status,201);parentId=nodeId=r.body.id
 }
 const {page,failedRequests,unexpectedConsole}=await openPage(browser)
 await page.goto(base+'/projects/'+project.body.id+'/manuscript?node='+nodeId,{waitUntil:'networkidle'})
 await page.getByRole('button',{name:'AI 重写本章'}).first().click()
 const direct=page.getByRole('button',{name:'直接起草'}),timeout=60000
 await direct.waitFor({state:'visible',timeout})
 const received=page.waitForResponse(r=>r.url().includes('/content:generate:stream')&&r.request().method()==='POST',{timeout})
 await direct.click({timeout});const r=await received,raw=await r.text()
 const done=raw.split(/\r?\n/).filter(x=>x.startsWith('data: ')).map(x=>JSON.parse(x.slice(6))).find(x=>x.type==='done')
 assert.ok(done?.result);await page.getByText('AI 新稿（可编辑）').waitFor({timeout})
 await page.getByText('上下文清单',{exact:true}).click()
 const row=page.locator('[data-context-block="adjacent_chapters"]').first();await row.waitFor({timeout})
 const block=done.result.context_manifest.find(x=>x.id==='adjacent_chapters')
 const strategy=done.result.context_manifest.find(x=>x.id==='current_node').source_refs.find(x=>x.type==='input_budget').strategy
 const dom=await row.innerText(),expected=process.env.STORYWEAVER_CONTINUATION_STRATEGY
 const label=expected==='legacy'?'前 3 章全文':'近期原文与节选'
 check('同一旧夹具真实SSE与DOM匹配本策略标签',strategy===expected&&block.label===label&&dom.includes(label),
   JSON.stringify({strategy,expected,manifestLabel:block.label,dom,originalLegacyLocatorCount:await page.locator('li',{hasText:'前 3 章全文'}).count()}))
 const doneAgain=page.waitForResponse(r=>r.url().includes('/content:generate:stream')&&r.request().method()==='POST',{timeout})
 await row.getByRole('button',{name:'排除'}).click();await page.getByRole('button',{name:'按当前排除重新生成'}).click()
 const rr=await doneAgain,payload=rr.request().postDataJSON(),ss=await rr.text()
 const dd=ss.split(/\r?\n/).filter(x=>x.startsWith('data: ')).map(x=>JSON.parse(x.slice(6))).find(x=>x.type==='done')
 assert.ok(dd?.result)
 check('不依赖标签查找时原流程排除语义仍完整',payload.author_excludes.includes('adjacent_chapters')&&dd.result.context_manifest.find(x=>x.id==='adjacent_chapters').reason==='excluded_by_author')
 check('无意外请求/浏览器错误',failedRequests.length===0&&unexpectedConsole().length===0)
})
