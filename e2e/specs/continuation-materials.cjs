/**
 * I05: real UI source check, exclude, regenerate, cancel, reopen, adopt and save.
 * Uses only harness' headless browser and temporary fake backend, seeded synthetic project.
 */
'use strict'
const { runSpec, openPage } = require('../lib/harness.cjs')
const assert = require('node:assert/strict')
const strategy = process.env.SW_CONTINUATION_UI_CASE === 'legacy' ? 'legacy' : 'candidate'

runSpec('continuation-materials', async ({ base, api, browser, checks }) => {
  const { check } = checks
  const projectResponse = await api.json('/projects','POST',{title:'续写资料验收（隔离）'})
  assert.equal(projectResponse.status,201)
  const project = projectResponse.body.id
  const nodes = []
  for (let index=1;index<=5;index++) {
    const content = index === 1
      ? '铁盒里的银哨属于渡口守夜人。\n' + '石板被雨打湿。'.repeat(1200)
      : index === 5 ? '待续正文：渡口的银哨。' : ('第' + index + '章：夜里渡口没有客人。').repeat(260)
    const result = await api.json('/projects/'+project+'/nodes','POST',{
      title:'测试第'+index+'章', summary:index===5?'继续寻找渡口的银哨':'渡口的夜晚',
      core:'寻找银哨', content, parent_id:nodes.at(-1)?.id ?? null
    })
    assert.equal(result.status,201)
    nodes.push(result.body)
  }
  const target=nodes.at(-1), first=nodes[0], older='待核对旧位置', corrected='纠正后新位置'
  const selected = await api.json('/nodes/'+target.id+'/select','POST',{})
  assert.equal(selected.status,200,'Explicitly select the target branch before interacting with manuscript')
  const factResult=await api.json('/projects/'+project+'/ledger:update','POST',{
    kind:'fact',node_id:first.id,data:{subject_type:'prop',subject_name:'银哨',predicate:'位置',value:older}
  })
  assert.equal(factResult.status,200)
  const fact=factResult.body.facts.find(x=>x.subject_name==='银哨'&&x.value===older)
  assert.ok(fact,'synthetic author fact was seeded')
  const {page,failedRequests,unexpectedConsole}=await openPage(browser)
  const ui=page
  const timeout=60000
  const url=base+'/projects/'+project+'/manuscript?node='+target.id
  const read=async()=>(await api('/nodes/'+target.id)).body
  ui.on('response', async r=>{
    if(r.url().endsWith('/api/v1/nodes/'+target.id)&&r.request().method()==='PATCH'){
      const b=await r.json().catch(()=>({}))
      console.log('SAVE RESPONSE', r.status(), JSON.stringify({chars:[...(b.content??b.node?.content??'')].length,hash:b.content_hash??b.node?.content_hash}))
    }
  })
  const block=(id)=>ui.locator('[data-context-block="'+id+'"]').first()
  async function enter() {
    await ui.goto(url,{waitUntil:'networkidle'})
    await ui.locator('#chapter-'+target.id).getByRole('button',{name:'AI 重写本章'}).click({timeout})
    const direct=ui.getByRole('button',{name:'直接起草'})
    await direct.waitFor({state:'visible',timeout})
    const stream = ui.waitForResponse(r=>r.url().includes('/content:generate:stream')&&r.request().method()==='POST',{timeout})
    await direct.click({timeout})
    await ui.getByText('AI 新稿（可编辑）').waitFor({timeout})
    const streamResponse=await stream
    const wire=await streamResponse.text()
    const events=wire.split(/\r?\n/).filter(line=>line.startsWith('data: ')).map(line=>JSON.parse(line.slice(6)))
    const done=events.find(e=>e.type==='done')
    assert.ok(done,'real SSE done event')
    const blocks=done.result.context_manifest || []
    const budget=blocks.find(b=>b.id==='current_node')?.source_refs?.find(r=>r.type==='input_budget')
    check('实际SSE请求报告服务端选材策略',budget?.strategy===strategy,
      JSON.stringify({expected:strategy,actual:budget?.strategy,input_chars:budget?.input_chars}))
    const adjacentRefs=blocks.find(b=>b.id==='adjacent_chapters')?.source_refs || []
    if (strategy === 'candidate') {
      // 第五章的相邻章只有二至四章。每次预览都核对首章原句的唯一归属。
      const far = blocks.find(b => b.id === 'related_memory' && !b.dropped)
      const matches = (far?.source_refs || []).filter(r => r.node_id === first.id &&
        Number.isInteger(r.start) && Number.isInteger(r.end) &&
        r.start >= 0 && r.start < r.end && r.end <= first.content.length &&
        first.content.slice(r.start, r.end).includes('铁盒里的银哨属于渡口守夜人。'))
      check('候选真实选材包含远章独立来源', matches.length === 1 &&
        !adjacentRefs.some(r => r.node_id === first.id), JSON.stringify({matches, adjacentRefs}))
    }
    const details=ui.locator('details').filter({has:ui.locator('summary',{hasText:'上下文清单'})}).first()
    await details.waitFor({timeout})
    if (!(await details.getAttribute('open'))) {
      if ((await details.getAttribute('open')) === null) await details.locator('summary').click()
    }
    return details
  }
  async function showRow(id) {
    const row=block(id)
    await row.waitFor({timeout})
    const expand=row.getByRole('button',{name:'展开详情'})
    if(await expand.count()) await expand.click()
    return row
  }
  let details=await enter()
  await details.getByLabel('显示来源').check()
  const current = await showRow('current_node')
  const expectedLabel = strategy === 'legacy' ? '旧版选材' : '新版按需检索'
  check('清单显示实际选材策略', (await current.innerText()).includes(expectedLabel))
  const initialLedger=await showRow('ledger_facts')
  const beforeLedgerHash=await initialLedger.getByText(/内容 hash：/).innerText()
  check('首次材料指向已确认事实',await initialLedger.getByText(fact.id,{exact:false}).count()>0)
  const adjacent=await showRow('adjacent_chapters')
  check('材料显示章节来源',await adjacent.getByText(/节点「测试第/).count()>0,await adjacent.innerText())
  // New selector must send real range refs. It is a deliberate failure on the old implementation.
  const hasRange=await details.getByText(/正文第 \d+–\d+ 字/).count()>0
  check('未排除材料正文区间可追踪',hasRange,'server strategy='+strategy+', passage range='+hasRange)
  await adjacent.getByRole('button',{name:'排除'}).click()
  check('排除待下次生效',await details.getByText(/已排除 1 块/).count()>0)
  const [request]=await Promise.all([
    ui.waitForRequest(r=>r.url().includes('/content:generate')&&(r.postData()||'').includes('author_excludes'),{timeout}),
    ui.getByRole('button',{name:'按当前排除重新生成'}).click()
  ])
  assert.ok((request.postData()||'').includes('adjacent_chapters'))
  await block('adjacent_chapters').getByText('作者排除',{exact:true}).waitFor({timeout})
  check('后端重新生成确认作者排除',true)
  await ui.getByRole('button',{name:'取消',exact:true}).click()
  await ui.getByText('AI 新稿（可编辑）').waitFor({state:'hidden',timeout})
  check('取消未保存正文',(await read()).content===target.content)

  // Author actually edits the ledger in the UI before opening the draft anew.
  await ui.goto(base+'/projects/'+project+'/ledger',{waitUntil:'networkidle'})
  await ui.getByText('银哨 · 位置',{exact:true}).click({timeout})
  await ui.locator('#ledger-fact-value').fill(corrected)
  const [saveFact]=await Promise.all([
    ui.waitForResponse(r=>r.url().includes('/ledger:update')&&r.request().method()==='POST',{timeout}),
    ui.getByRole('button',{name:'保存',exact:true}).click()
  ])
  check('台账作者纠错成功',saveFact.status()===200)
  const ledgerResponse=await api('/projects/'+project+'/ledger')
  check('台账读回新值',ledgerResponse.body.facts.some(x=>x.id===fact.id&&x.value===corrected))

  details=await enter()
  await details.getByLabel('显示来源').check()
  const ledgerRow=await showRow('ledger_facts')
  const afterLedgerHash=await ledgerRow.getByText(/内容 hash：/).innerText()
  // Preview manifests deliberately expose source identity/hash, not private full ledger text.
  check('重新打开后已重新读取同一事实的新版本',beforeLedgerHash!==afterLedgerHash&&await ledgerRow.getByText(fact.id,{exact:false}).count()>0,
    beforeLedgerHash+' → '+afterLedgerHash)
  check('新材料不显示过期事实值',!(await ledgerRow.innerText()).includes(older))
  const replace=ui.getByRole('button',{name:'替换到正文'})
  await replace.click({timeout})
  await ui.getByText('AI 新稿（可编辑）').waitFor({state:'hidden',timeout})
  check('采纳先写编辑草稿、未提前落库',(await read()).content===target.content)
  const save=ui.locator('#chapter-'+target.id).getByRole('button',{name:/保存并同步台账|保存本章/})
  const firstSave=ui.waitForResponse(r=>r.url().endsWith('/api/v1/nodes/'+target.id)&&r.request().method()==='PATCH',{timeout})
  await save.click({timeout})
  const confirm=ui.getByRole('dialog').getByRole('button',{name:'保存并同步台账',exact:true})
  if(await confirm.isVisible()) await confirm.click({timeout})
  check('第一次保存接口成功',(await firstSave).status()===200)
  await ui.locator('#chapter-'+target.id).getByRole('button',{name:/保存并同步台账|保存本章/}).waitFor({state:'hidden',timeout})
  await ui.waitForFunction(async ({node,old})=>{
    const r=await fetch('/api/v1/nodes/'+node,{cache:'no-store'})
    const body=await r.json()
    return r.ok&&typeof body.content==='string'&&body.content!==old
  },{node:target.id,old:target.content},{timeout})
  check('明确保存后正文变更',(await read()).content!==target.content,JSON.stringify({beforeChars:target.content.length,afterChars:(await read()).content.length}))

  // Restore the original content via the real revision endpoint; verify re-open uses restored current node.
  const revs=await api('/nodes/'+target.id+'/revisions')
  const previous=revs.body.revisions.find(x=>x.content===target.content)
  assert.ok(previous,'original revision exists')
  const restored=await api.json('/nodes/'+target.id+'/revisions/'+previous.id+':restore','POST',{idempotency_key:'e2e-continuation-restore'})
  check('恢复原稿版本',restored.status===200&&restored.body.content===target.content)
  details=await enter()
  await ui.getByRole('button',{name:'替换到正文'}).click({timeout})
  await ui.getByText('AI 新稿（可编辑）').waitFor({state:'hidden',timeout})
  const secondSave=ui.waitForResponse(r=>r.url().endsWith('/api/v1/nodes/'+target.id)&&r.request().method()==='PATCH',{timeout})
  await ui.locator('#chapter-'+target.id).getByRole('button',{name:/保存并同步台账|保存本章/}).click({timeout})
  if(await confirm.isVisible()) await confirm.click({timeout})
  check('回退后保存接口成功',(await secondSave).status()===200)
  await ui.locator('#chapter-'+target.id).getByRole('button',{name:/保存并同步台账|保存本章/}).waitFor({state:'hidden',timeout})
  await ui.waitForFunction(async ({node,old})=>{
    const r=await fetch('/api/v1/nodes/'+node,{cache:'no-store'})
    const body=await r.json()
    return r.ok&&typeof body.content==='string'&&body.content!==old
  },{node:target.id,old:target.content},{timeout})
  check('回退后重新生成并明确保存',(await read()).content!==target.content,JSON.stringify({beforeChars:target.content.length,afterChars:(await read()).content.length}))
  check('浏览器无非预期 console error',unexpectedConsole().length===0,unexpectedConsole().join(' | '))
  check('浏览器请求无非预期失败',failedRequests.length===0,failedRequests.join(' | '))
},{env:process.env.SW_CONTINUATION_UI_CASE === 'default' ? {} : {STORYWEAVER_CONTINUATION_STRATEGY:strategy}})

