/** Simulate a broken SSE response with an actual browser; no external model. */
'use strict'
const {runSpec,openPage}=require('../lib/harness.cjs')
runSpec('interrupted-writing',async({base,api,browser,checks:{check}})=>{
 const {body:p}=await api.json('/projects','POST',{title:'匿名中断试写',inspiration:'修灯人回到旧港。'});const root='/projects/'+p.id
 const {page,unexpectedConsole,failedRequests}=await openPage(browser,{viewport:{width:1000,height:800}});const button=n=>page.getByRole('button',{name:n,exact:true}).first();const requests=[],refs=[]
 page.on('request',req=>{if(req.method()==='POST'&&/candidates:generate|content:generate/.test(req.url()))(requests.push(req.url()),refs.push(req.postDataJSON()?.settings?.reference_text??null))})
 const fragment='匿名未完成首段：灯光停在窗前。';const path='**/content:generate:stream';
 await page.route(path,route=>route.fulfill({status:200,contentType:'text/event-stream',body:'data: '+JSON.stringify({type:'delta',text:fragment})+'\n\n'}));
 await page.goto(base+root+'/tree',{waitUntil:'networkidle'});await button('AI 写作设置').click();const settings=page.getByRole('dialog',{name:'AI 写作设置'});await settings.getByRole('button',{name:'仅本次',exact:true}).click();await settings.getByRole('button',{name:'添加',exact:true}).click();await settings.getByLabel('参考文字').fill('INTERRUPT_ONLY');await settings.getByRole('button',{name:'应用本次',exact:true}).click();await settings.waitFor({state:'hidden'});await button('直接写开篇').click();const incomplete=page.getByLabel('恢复的未完成试稿');await incomplete.waitFor({timeout:30000});check('断开的流保存只读未完成片段',(await incomplete.inputValue())===fragment);check('未收到done不自动发同步重复请求',requests.length===2&&!requests.some(u=>u.endsWith('/content:generate')));check('中断本轮的候选和正文均领取其临时参考',refs.length===2&&refs.every(x=>x==='INTERRUPT_ONLY'));check('不会把未完成片段当正式可采用稿',await button('采用并保存').count()===0&&!(await api(root+'/tree')).body.nodes[0].content);
 await page.goto(base+root+'/manuscript',{waitUntil:'networkidle'});await button('继续试写本章').click();await incomplete.waitFor({timeout:30000});check('同标签重新打开恢复未完成片段且不重复请求',(await incomplete.inputValue())===fragment&&requests.length===2);
 await page.unroute(path);await button('重新生成完整试稿').click();const preview=page.getByLabel('AI 新稿，可编辑');await preview.waitFor({timeout:30000});check('只有主动重新生成才调用完整模型',requests.length===3&&requests.at(-1).endsWith('/content:generate:stream'));check('退出中断轮后明确重新生成不携带旧一次参考',refs.at(-1)===null);await button('采用并保存').click();await button('接着写').waitFor({timeout:30000});check('完整稿正式保存、不会保存旧中断片段',(await api(root+'/tree')).body.nodes[0].content!==fragment&&!!(await api(root+'/tree')).body.nodes[0].content);
 check('无异常网络和控制台',!unexpectedConsole().length&&!failedRequests.length,[...unexpectedConsole(),...failedRequests].join(' | '))
})
