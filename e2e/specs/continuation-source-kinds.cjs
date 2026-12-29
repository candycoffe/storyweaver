/**
 * 独立验证 P02/C04 的实发内容与清单，原分类断言已归档到二验目录。
 * Same five-chapter synthetic seed, inspected on actual SSE and visible browser UI.
 */
'use strict'
const assert = require('node:assert/strict')
const os=require('node:os'),fs=require('node:fs'),path=require('node:path'),crypto=require('node:crypto')
const traceDir=fs.mkdtempSync(path.join(os.tmpdir(),'sw-source-e2e-'))
const traceFile=path.join(traceDir,'writer.jsonl'),idFile=path.join(traceDir,'node-ids.json')
const readLog=()=>!fs.existsSync(traceFile)?[]:fs.readFileSync(traceFile,'utf8').trim().split(/\r?\n/).filter(Boolean).map(JSON.parse)
const { runSpec, openPage } = require('../lib/harness.cjs')

runSpec('continuation-source-kinds', async ({base,api,browser,checks}) => {
  const p=await api.json('/projects','POST',{title:'续写资料验收（隔离）'})
  assert.equal(p.status,201)
  const nodes=[], byId=new Map()
  for(let index=1;index<=5;index++) {
    const content=index===1 ? '铁盒里的银哨属于渡口守夜人。\n'+'石板被雨打湿。'.repeat(1200)
      : index===5 ? '待续正文：渡口的银哨。' : ('第'+index+'章：夜里渡口没有客人。').repeat(260)
    const res=await api.json('/projects/'+p.body.id+'/nodes','POST',{
      title:'测试第'+index+'章',summary:index===5?'继续寻找渡口的银哨':'渡口的夜晚',
      core:'寻找银哨',content,parent_id:nodes.at(-1)?.id??null})
    assert.equal(res.status,201)
    nodes.push(res.body); byId.set(res.body.id,content)
  }
  const first=nodes[0], previous=nodes.at(-2), target=nodes.at(-1)
  fs.writeFileSync(idFile,JSON.stringify([first.id,previous.id]),'utf8')
  assert.equal((await api.json('/nodes/'+target.id+'/select','POST',{})).status,200)
  assert.equal((await api.json('/projects/'+p.body.id+'/ledger:update','POST',{
    kind:'fact',node_id:first.id,data:{subject_type:'prop',subject_name:'银哨',predicate:'位置',value:'待核对旧位置'}})).status,200)
  const {page}=await openPage(browser),timeout=60000
  const row=id=>page.locator('[data-context-block="'+id+'"]').first()
  const doneAfter=async fn=>{
    const before=readLog().length
    const reply=page.waitForResponse(r=>r.url().includes('/content:generate')&&r.request().method()==='POST',{timeout})
    await fn()
    const res=await reply
    assert.equal(res.status(),200)
    const text=await res.text()
    const done=text.split(/\r?\n/).filter(l=>l.startsWith('data: ')).map(l=>JSON.parse(l.slice(6))).find(e=>e.type==='done')
    const result=done?.result??(!text.includes('data: ')?JSON.parse(text):null)
    assert.ok(result?.context_manifest,'must receive the real material manifest')
    const writes=readLog().slice(before);assert.equal(writes.length,1,'one real outer Fake draft call')
    return [result.context_manifest,writes[0]]
  }
  const assertSource=([blocks,wire],excluded)=>{
    const block=id=>blocks.find(b=>b.id===id)
    const near=block('adjacent_chapters'),far=block('related_memory')
    const refs=b=>b&&!b.dropped?(b.source_refs??[]).filter(r=>r.type==='node'):[]
    const n=refs(near),f=refs(far)
    const farRef=f.find(r=>r.node_id===first.id&&Number.isInteger(r.start)&&Number.isInteger(r.end)
        && r.start>=0 && r.end<=byId.get(first.id).length && r.start<r.end
        && byId.get(first.id).slice(r.start,r.end).includes('铁盒里的银哨属于渡口守夜人。'))
    assert.ok(farRef,'distant evidence must point to the actual original sentence')
    const rawHash=require('node:crypto').createHash('sha256').update(byId.get(first.id),'utf8').digest('hex')
    assert.equal(farRef.content_hash,rawHash,'origin hash must match the complete unmodified seeded text')
    assert.equal(String(farRef.revision),String(wire.versions[first.id]),'manifest revision must equal the confirmed DB generation at the Fake call')
    const text=wire.system+'\n'+wire.user
    const count=part=>text.split(part).length-1
    const farSlice=byId.get(first.id).slice(farRef.start,farRef.end)
    assert.equal(count(farSlice),1,'actual complete Fake input must contain the declared far passage exactly once')
    const ending=byId.get(previous.id).slice(-180)
    if(excluded) assert.equal(count(ending),0,'excluding near text must remove it from the actual input')
    else {
      const nearRef=n.find(r=>r.node_id===previous.id&&r.end===byId.get(previous.id).length)
      assert.ok(nearRef);assert.equal(String(nearRef.revision),String(wire.versions[previous.id]))
      assert.equal(nearRef.content_hash,crypto.createHash('sha256').update(byId.get(previous.id),'utf8').digest('hex'))
      assert.equal(count(byId.get(previous.id).slice(nearRef.start,nearRef.end)),1,'near range present exactly once')
    }
    console.log('WIRE_PROOF '+JSON.stringify({excluded,farGen:farRef.revision,farRange:[farRef.start,farRef.end],farHash:rawHash,farCopies:count(farSlice),inputChars:text.length,inputHash:crypto.createHash('sha256').update(text,'utf8').digest('hex')}))
    assert.ok(!n.some(r=>r.node_id===first.id),'distant excerpt must not be mislabeled adjacent')
    assert.ok(!f.some(r=>r.node_id===previous.id),'recent ending must not be mislabeled distant')
    if(excluded) {
      assert.ok(near?.dropped||!near,'explicitly removed nearby context must not be sent')
      assert.equal(n.length,0)
    } else {
      assert.ok(n.some(r=>r.node_id===previous.id && r.end===byId.get(previous.id).length),'recent ending must survive')
    }
    checks.check(excluded?'真实再生成：排除近期正文不删除远章原句，也不伪造近期来源':'真实首稿：近章结尾和远章原句分列，各区间取自正确原稿',true)
  }
  await page.goto(base+'/projects/'+p.body.id+'/manuscript?node='+target.id,{waitUntil:'networkidle'})
  await page.locator('#chapter-'+target.id).getByRole('button',{name:'AI 重写本章'}).click({timeout})
  const manifest=await doneAfter(()=>page.getByRole('button',{name:'直接起草'}).click({timeout}))
  assertSource(manifest,false)
  const details=page.locator('details').filter({has:page.locator('summary',{hasText:'上下文清单'})}).first()
  await details.waitFor({timeout});if(await details.getAttribute('open')===null)await details.locator('summary').click()
  await details.getByLabel('显示来源').check()
  const near=row('adjacent_chapters');await near.waitFor({timeout})
  const expand=near.getByRole('button',{name:'展开详情'});if(await expand.count())await expand.click()
  await near.getByRole('button',{name:'排除'}).click()
  const again=await doneAfter(()=>page.getByRole('button',{name:'按当前排除重新生成'}).click({timeout}))
  assertSource(again,true)
  await row('adjacent_chapters').getByText('作者排除',{exact:true}).waitFor({timeout})
  await page.getByRole('button',{name:'取消',exact:true}).click()
  assert.equal((await api('/nodes/'+target.id)).body.content,byId.get(target.id))
  checks.check('取消不改变正文',true)
},{env:{STORYWEAVER_CONTINUATION_STRATEGY:'candidate',SW_SOURCE_TEST_TRACE:traceFile,
  PYTHONPATH:[path.resolve(__dirname,'../lib/source-probe'),path.resolve(__dirname,'../../backend'),process.env.PYTHONPATH].filter(Boolean).join(path.delimiter)}})
.finally(()=>{for(const f of [traceFile,idFile]) if(fs.existsSync(f))fs.unlinkSync(f);fs.rmdirSync(traceDir)})
