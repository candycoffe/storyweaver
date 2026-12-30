'use strict'
const {runSpec,openPage}=require('./lib/harness.cjs')
const assert=require('node:assert/strict')
runSpec('check-adopt',async({base,api,browser,checks:{check}})=>{
 const {body:project}=await api.json('/projects','POST',{title:'隔离验收新章',inspiration:'一个人走进车站。'})
 const root='/projects/'+project.id
 const {page}=await openPage(browser)
 const btn=name=>page.getByRole('button',{name,exact:true}).filter({visible:true}).last()
 const draft=page.getByLabel('AI 新稿，可编辑')
 const timeout=35000
 await page.goto(base+root+'/tree',{waitUntil:'networkidle'})
 await btn('直接写开篇').click()
 await draft.waitFor({timeout})
 await btn('采用并保存').click()
 await btn('接着写').waitFor({timeout})
 const prior=(await api(root+'/tree')).body.active_node_id
 await btn('接着写').click()
 await draft.waitFor({timeout})
 const target=(await api(root+'/tree')).body.active_node_id
 assert.notEqual(target,prior)
 const content='老周推门进来，站在柜台后面。'
 await draft.fill(content)
 const rechecked=page.waitForResponse(r=>r.url().includes('/content:audit'),{timeout})
 await btn('重新检查冲突').click()
 const ok=await (await rechecked).json()
 assert.equal(ok.quality.blocked,false)
 const changed=await api.json(root+'/ledger:update','POST',{kind:'fact',node_id:prior,data:{subject_type:'character',subject_name:'老周',predicate:'状态',value:'已死亡',confidence:'fact'}})
 assert.equal(changed.status,200)
 const now=await api.json('/nodes/'+target+'/content:audit','POST',{content})
 assert.equal(now.body.quality.blocked,true)
 console.log('AUDIT',ok.quality.blocked,now.body.quality.blocked,JSON.stringify(now.body.conflicts))
 const adopt=btn('采用并保存')
 if(await adopt.isDisabled()){check('台账改变后禁止采用',true);return}
 const reply=page.waitForResponse(r=>r.request().method()==='PATCH'&&r.url().endsWith('/nodes/'+target),{timeout})
 await adopt.click()
 const saved=await reply
 const node=(await api('/nodes/'+target)).body
 console.log('SAVE',saved.status(),JSON.stringify(saved.request().postDataJSON()),'STORED',node.content)
 check('台账更新后不应保存含死亡冲突的稿件',node.content!==content)
},{env:{STORYWEAVER_CONTINUATION_STRATEGY:'candidate',STORYWEAVER_CONTINUATION_CHECKS:'true'}})
