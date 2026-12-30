/** Additional unmocked U/W/V: locatable permitted history, updated ledger and explicit save. */
'use strict'
const assert=require('node:assert/strict'),fs=require('node:fs'),os=require('node:os'),path=require('node:path'),crypto=require('node:crypto')
const {runSpec,openPage}=require('../lib/harness.cjs')
const temporary=fs.mkdtempSync(path.join(os.tmpdir(),'sw-completeness-ui-')),trace=path.join(temporary,'wire.jsonl')
const wire=()=>fs.existsSync(trace)?fs.readFileSync(trace,'utf8').trim().split(/\r?\n/).filter(Boolean).map(JSON.parse):[]
const sha=row=>crypto.createHash('sha256').update(row.system+'\n'+row.user).digest('hex').slice(0,16)
const timeout=45000
runSpec('completeness-source-notes',async({base,api,browser,checks:{check}})=>{
 const r=await api.json('/projects','POST',{title:'合成河港表铺'});assert.equal(r.status,201)
 const project=r.body.id,root='/projects/'+project,nodes=[]
 const anchor='魏禾把刻着雨纹的铜怀表交给姐姐辛茵保管。'
 const oldColor='深绯色',newColor='釉青色',other='另一条岔路的鹤纹夹签'
 for(const [title,summary,content] of [
  ['收盒','收拾柜台',anchor],['晨雾','街道','湿布搭在空椅上。'],
  ['溪石','过河','溪边没人说话。'],['短笛','听曲','风停了，桥下响起曲子。'],
  ['午后集市','魏禾去午后集市。','这是旧稿。'],
 ]){
   const q=await api.json(root+'/nodes','POST',{title,summary,core:summary,content,parent_id:nodes.at(-1)?.id??null});assert.equal(q.status,201);nodes.push(q.body)
 }
 const first=nodes[0],target=nodes.at(-1)
 assert.equal((await api.json(root+'/nodes','POST',{title:other,summary:'另一支路',core:'记录',content:other,parent_id:first.id})).status,201)
 assert.equal((await api.json('/nodes/'+target.id+'/select','POST',{})).status,200)
 const added=await api.json(root+'/ledger:update','POST',{kind:'fact',node_id:first.id,
   data:{subject_type:'prop',subject_name:'铜怀表',predicate:'颜色',value:oldColor}})
 assert.equal(added.status,200)
 const {page}=await openPage(browser)
 const button=name=>page.getByRole('button',{name,exact:true}).filter({visible:true}).last()
 const text=page.getByLabel('AI 新稿，可编辑')
 const direction='延续魏禾的视角，先写他停在台阶前。'
 const edited='魏禾从衣袋里掏出刻着雨纹的铜怀表，抬起手腕，低头看表。'
 const url=base+root+'/manuscript?node='+target.id
 async function gen(){
   await page.goto(url,{waitUntil:'networkidle'})
   await page.locator('#chapter-'+target.id).getByRole('button',{name:'AI 重写本章'}).click({timeout})
   await page.locator('#content-direction').fill(direction)
   const r=page.waitForResponse(resp=>resp.url().includes('/content:generate:stream'),{timeout}),n=wire().length
   await button('生成预览').click({timeout});const reply=await r
   await text.waitFor({timeout});assert.equal(reply.status(),200)
   const input=reply.request().postDataJSON(),w=wire().slice(n).filter(x=>x.task==='writer')
   check('原作者方向进入本次生成请求及真正写作消息',input.direction===direction&&w.some(x=>x.user.includes(direction)||x.system.includes(direction)),JSON.stringify(w.map(sha)))
 }
 async function review(expected,prior){
   const start=wire().length,receive=page.waitForResponse(resp=>resp.url().includes('/content:audit'),{timeout})
   await text.fill(edited);await button('重新检查冲突').click()
   const response=await receive,body=response.request().postDataJSON(),q=(await response.json()).quality
   assert.equal(response.status(),200)
   const v=wire().slice(start).filter(x=>x.task==='semantic_audit')
   assert.equal(v.length,1)
   check('手改稿复检独立携带原方向，实际 V 获得远章原句和当时生效事实',
      body.direction===direction&&v[0].user.includes(anchor)&&v[0].user.includes(expected)&&!v[0].user.includes(prior)&&!v[0].user.includes(other),
      JSON.stringify({expected,previous:prior,version:sha(v[0]),hasAnchor:v[0].user.includes(anchor),hasFact:v[0].user.includes(expected),hasPrevious:v[0].user.includes(prior)}))
   const note=q.notes.find(x=>x.includes(anchor)&&x.includes('收盒'))
   check('依据可定位的疑点不阻断作者保存',Boolean(note)&&!q.blocked&&q.notes.filter(x=>x===note).length===1,JSON.stringify({notes:q.notes,blocked:q.blocked}))
   if(note){
     const panel=page.locator('details').filter({has:page.getByText('查看本稿核对说明',{exact:true})}).last()
     if(await panel.getAttribute('open')===null)await panel.locator('summary').first().click()
     check('只展示作者可见来源，不暗示其他分支条目',await panel.getByText(note,{exact:true}).isVisible()&&!(await page.getByRole('dialog').innerText()).includes(other))
   }
 }
 await gen();await review(oldColor,newColor);await button('取消').click()
 await page.goto(base+root+'/ledger',{waitUntil:'networkidle'})
 await page.getByText('铜怀表 · 颜色',{exact:true}).click({timeout})
 await page.locator('#ledger-fact-value').fill(newColor)
 const stored=page.waitForResponse(resp=>resp.url().includes('/ledger:update')&&resp.request().method()==='POST',{timeout})
 await button('保存').click();assert.equal((await stored).status(),200)
 await gen();await review(newColor,oldColor)
 await button('替换到正文').click();const chapter=page.locator('#chapter-'+target.id)
 check('只有采用没有确认保存仍不写库',(await api('/nodes/'+target.id)).body.content===target.content)
 const saved=page.waitForResponse(resp=>resp.url().endsWith('/nodes/'+target.id)&&resp.request().method()==='PATCH',{timeout})
 await chapter.getByRole('button',{name:/保存并同步台账|保存本章/}).click()
 const confirm=page.getByRole('dialog').getByRole('button',{name:'保存并同步台账',exact:true})
 if(await confirm.isVisible())await confirm.click()
 assert.equal((await saved).status(),200)
 check('重新打开后采用及明确保存的是最后审核的手改稿',(await api('/nodes/'+target.id)).body.content===edited)
},{env:{STORYWEAVER_CONTINUATION_STRATEGY:'candidate',STORYWEAVER_CONTINUATION_CHECKS:'true',SW_COMPLETENESS_UI_TRACE:trace,
 PYTHONPATH:[path.resolve(__dirname,'probes/completeness-scope'),path.resolve(__dirname,'../../backend'),process.env.PYTHONPATH].filter(Boolean).join(path.delimiter)}})
.finally(()=>{if(fs.existsSync(trace))fs.unlinkSync(trace);fs.rmdirSync(temporary)})
