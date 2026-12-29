/** Actual browser story facts adoption; only Fake and anonymous fixture. */
'use strict'
const {runSpec,openPage}=require('../lib/harness.cjs')
runSpec('story-adoption',async({base,api,browser,checks:{check}})=>{
  const {body:p}=await api.json('/projects','POST',{title:'匿名故事事实测试',inspiration:'旧港寻找遗失收据',story_bible:{logline:'作者原有事实',extra:'手工保留字段'}})
  const {page,unexpectedConsole,failedRequests}=await openPage(browser)
  const button=n=>page.getByRole('button',{name:n,exact:true}).first(), root='/projects/'+p.id
  const read=async()=>(await api(root)).body
  const seed=await api.json(root,'PATCH',{story_bible:{logline:'作者原有事实',extra:'手工保留字段'}})
  if(seed.status!==200||seed.body.story_bible.extra!=='手工保留字段')throw Error('fixture patch failed')
  await page.goto(base+root+'/setup',{waitUntil:'networkidle'})
  await button('生成故事事实').click();const preview=page.getByRole('dialog',{name:'生成故事事实'});await preview.waitFor({timeout:30000})
  const before=await read(), old=JSON.stringify(before.story_bible), field=preview.getByLabel('一句话梗概 AI 新内容')
  const newText=await field.inputValue();check('生成的事实尚未落库', before.story_bible.logline==='作者原有事实' && newText!==before.story_bible.logline,JSON.stringify({before:before.story_bible,newText}))
  await preview.getByRole('button',{name:'采用并保存',exact:true}).click();await preview.waitFor({state:'hidden'});await button('撤销上次故事事实采用').waitFor({timeout:30000})
  const adopted=await read();check('一次采用直接保存并保留非AI字段',adopted.story_bible.logline===newText&&adopted.story_bible.extra==='手工保留字段',JSON.stringify(adopted.story_bible))
  await button('撤销上次故事事实采用').click();await button('撤销上次故事事实采用').waitFor({state:'hidden',timeout:30000});check('撤销精确恢复采用前的故事事实',JSON.stringify((await read()).story_bible)===old)
  await button('生成故事事实').click();await preview.waitFor({timeout:30000});const prior=JSON.stringify((await read()).story_bible);await preview.getByRole('button',{name:'取消',exact:true}).click();await preview.waitFor({state:'hidden'});check('预览取消不改变正式事实',JSON.stringify((await read()).story_bible)===prior)
  check('无异常网络和控制台',!unexpectedConsole().length&&!failedRequests.length,[...unexpectedConsole(),...failedRequests].join(' | '))
})
