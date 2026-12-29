/** P0 independent-report reproduction, localhost/Fake only. */
'use strict'
const {runSpec,openPage}=require('../lib/harness.cjs')
runSpec('one-shot-reference',async({base,api,browser,checks:{check}})=>{
 const {body:p}=await api.json('/projects','POST',{title:'匿名一次参考测试',inspiration:'修灯人在旧港找到收据。'});const root='/projects/'+p.id
 const {page,unexpectedConsole,failedRequests}=await openPage(browser,{viewport:{width:1000,height:800}})
 const button=n=>page.getByRole('button',{name:n,exact:true}).first();const requests=[]
 page.on('request',req=>{if(req.method()==='POST'&&/candidates:generate|content:generate/.test(req.url()))requests.push({url:req.url(),body:req.postDataJSON()})})
 const settings=page.getByRole('dialog',{name:'AI 写作设置'});const preview=page.getByLabel('AI 新稿，可编辑');
 async function oneShot(text){await button('AI 写作设置').click();await settings.waitFor();await settings.getByRole('button',{name:'仅本次',exact:true}).click();const input=settings.getByLabel('参考文字');if(!await input.isVisible())await settings.getByRole('button',{name:'添加',exact:true}).click();await input.fill(text);await settings.getByRole('button',{name:'应用本次',exact:true}).click();await settings.waitFor({state:'hidden'})}
 await page.goto(base+root+'/tree',{waitUntil:'networkidle'});await oneShot('ONE_SHOT_REFERENCE');await button('直接写开篇').click();await preview.waitFor({timeout:30000});await button('采用并保存').click();await button('接着写').waitFor({timeout:30000});
 check('同轮开篇候选和正文共用一次参考',requests.length===2&&requests.every(r=>r.body.settings?.reference_text==='ONE_SHOT_REFERENCE'),JSON.stringify(requests.map(r=>r.body.settings?.reference_text)))
 await button('接着写').click();await preview.waitFor({timeout:30000});check('第二章不再携带第一章临时参考',requests.length===4&&requests.slice(2).every(r=>!r.body.settings?.reference_text),JSON.stringify(requests.map(r=>r.body.settings?.reference_text)))
 await button('采用并保存').click();await button('接着写').waitFor({timeout:30000});check('项目默认不被本次设置覆盖',(await api(root)).body.generation_settings===null)
 await oneShot('CANCEL_REFERENCE');await button('接着写').click();await preview.waitFor({timeout:30000});const cancelStart=requests.length;check('第三章一轮使用取消测试参考',requests.slice(-2).every(r=>r.body.settings?.reference_text==='CANCEL_REFERENCE'))
 await button('丢弃试稿').click();await button('继续试写本章').waitFor({timeout:20000});await button('继续试写本章').click();await preview.waitFor({timeout:30000});check('放弃本轮后同一空章重新试写不自动复用引用',requests.length===cancelStart+1&&!requests.at(-1).body.settings?.reference_text)
 await button('采用并保存').click();await button('接着写').waitFor({timeout:20000});await oneShot('RETRY_REFERENCE');await button('接着写').click();await preview.waitFor({timeout:30000});const beforeRetry=requests.length;await button('重新生成').click();await preview.waitFor({timeout:30000});check('同弹窗明确重生成沿用本轮快照',requests.length===beforeRetry+1&&requests.at(-1).body.settings?.reference_text==='RETRY_REFERENCE');await button('采用并保存').click();await button('接着写').waitFor({timeout:20000});await button('接着写').click();await preview.waitFor({timeout:30000});check('同轮重生成完成后下一轮仍不串参考',requests.slice(-2).every(r=>!r.body.settings?.reference_text));await button('丢弃试稿').click();
 check('无浏览器异常',!unexpectedConsole().length&&!failedRequests.length)
})
