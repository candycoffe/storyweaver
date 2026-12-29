/** Actual anonymous Fake narration editor: proposal, save and guarded undo. */
'use strict'
const {runSpec,openPage}=require('../lib/harness.cjs')
runSpec('narration-adoption',async({base,api,browser,checks:{check}})=>{
 const {body:p}=await api.json('/projects','POST',{title:'匿名旁白测试'});const root='/projects/'+p.id
 const n=(await api.json(root+'/nodes','POST',{title:'开端',summary:'测试',content:'旧港风停了。'})).body;await api('/nodes/'+n.id+'/select',{method:'POST'})
 const old=(await api.json(root+'/shots','POST',{node_id:n.id,narration:'作者原旁白'})).body
 const read=async()=>((await api(root+'/shots')).body.items.find(x=>x.id===old.id)).narration
 const {page,unexpectedConsole,failedRequests}=await openPage(browser);const button=name=>page.getByRole('button',{name,exact:true}).first()
 await page.goto(base+root+'/shots',{waitUntil:'networkidle'});await button('AI 改写').click();const dialog=page.getByRole('dialog',{name:'AI 旁白预览'});await dialog.waitFor({timeout:30000});check('旁白生成仅预览',await read()==='作者原旁白');await dialog.getByRole('button',{name:'取消',exact:true}).click();await dialog.waitFor({state:'hidden'});check('取消没有覆盖原旁白',await read()==='作者原旁白')
 await button('AI 改写').click();await dialog.waitFor({timeout:30000});await page.getByLabel('AI 旁白新稿').fill('作者修订后的旁白');await dialog.getByRole('button',{name:'采用并保存旁白'}).click();await button('撤销本次旁白采用').waitFor();check('作者可编辑后一次采用保存',await read()==='作者修订后的旁白');await button('撤销本次旁白采用').click();await button('撤销本次旁白采用').waitFor({state:'hidden'});check('撤销恢复原旁白',await read()==='作者原旁白');check('无异常请求和控制台',!unexpectedConsole().length&&!failedRequests.length)
})
