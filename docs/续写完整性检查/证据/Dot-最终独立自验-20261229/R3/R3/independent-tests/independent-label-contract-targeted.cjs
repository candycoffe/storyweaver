"use strict"
const assert=require('node:assert/strict')
const {runSpec,openPage}=require('../lib/harness.cjs')
const strategy=process.env.STORYWEAVER_CONTINUATION_STRATEGY||'candidate'
runSpec('independent-label-contract-targeted',async({base,api,browser,checks})=>{
  const p=await api.json('/projects','POST',{title:'正文策略 E2E'})
  assert.equal(p.status,201)
  const nodes=[]
  for(let i=1;i<=3;i++) {
    const n=await api.json('/projects/'+p.body.id+'/nodes','POST',{
      title:'第'+i+'章',summary:'事件'+i,core:'核心'+i,
      content:('第'+i+'章正文标记。').repeat(30),parent_id:nodes.at(-1)?.id??null
    })
    assert.equal(n.status,201);nodes.push(n.body)
  }
  const target=nodes.at(-1),{page}=await openPage(browser)
  assert.equal((await api.json('/nodes/'+target.id+'/select','POST',{})).status,200)
  await page.goto(base+'/projects/'+p.body.id+'/manuscript?node='+target.id,{waitUntil:'networkidle'})
  await page.locator('#chapter-'+target.id).getByRole('button',{name:'AI 重写本章'}).click({timeout:60000})
  const direct=page.getByRole('button',{name:'直接起草'})
  await direct.waitFor({timeout:60000})
  const response=page.waitForResponse(r=>r.url().includes('/content:generate')&&r.request().method()==='POST',{timeout:60000})
  await direct.click({timeout:60000})
  await page.getByText('AI 新稿（可编辑）').waitFor({timeout:60000})
  const wire=await (await response).text()
  const done=wire.split(/\r?\n/).filter(x=>x.startsWith('data: ')).map(x=>JSON.parse(x.slice(6))).find(x=>x.type==='done')
  assert.ok(done)
  const block=done.result.context_manifest.find(x=>x.id==='adjacent_chapters')
  console.log('LABEL_ACTUAL',JSON.stringify({strategy,block}));assert.ok(block&&!block.dropped&&block.source_refs.some(x=>x.node_id===nodes[0].id||x.node_id===nodes[1].id))
  const expected=strategy==='candidate'?'近期原文与节选':'前 3 章全文'
  assert.equal(block.label,expected)
  await page.getByText('上下文清单',{exact:true}).click()
  const row=page.locator('[data-context-block="adjacent_chapters"]').first()
  await row.waitFor({timeout:60000});assert.ok((await row.innerText()).includes(expected))
  checks.check('真实SSE/DOM标题符合实际策略',true,JSON.stringify({strategy,expected,actual:block.label}))
  await row.getByRole('button',{name:'排除'}).click()
  const request=page.waitForRequest(r=>r.url().includes('/content:generate')&&(r.postData()||'').includes('author_excludes'),{timeout:60000})
  await page.getByRole('button',{name:'按当前排除重新生成'}).click()
  assert.ok((await request).postData().includes('adjacent_chapters'))
  await row.getByText('作者排除',{exact:true}).waitFor({timeout:60000})
  checks.check('原排除行为真实SSE请求与新界面一致',true)
  await page.getByRole('button',{name:'取消',exact:true}).click()
  assert.equal((await api('/nodes/'+target.id)).body.content,target.content)
  checks.check('未落库',true)
},{env:{STORYWEAVER_CONTINUATION_STRATEGY:strategy}})

