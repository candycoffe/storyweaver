/**
 * I05/S06: Authored old-scope reconciliation via the actual ledger page.
 * The migration result is injected into THIS harness-created scratch SQLite
 * database only; migrations themselves have separate v8/v10 startup tests.
 */
'use strict'
const assert = require('node:assert/strict')
const fs = require('node:fs')
const os = require('node:os')
const path = require('node:path')
const { spawnSync } = require('node:child_process')
const { BACKEND_DIR, startServer, launchBrowser, createApi, createChecks, openPage } = require('../lib/harness.cjs')

async function main() {
  const { check, summarize } = createChecks()
  let server, browser
  try {
    server = await startServer()
    const { base, dataDir } = server
    const api = createApi(base)
    const p = await api.json('/projects', 'POST', { title: '旧台账来源审核（独立合成）' })
    assert.equal(p.status, 201)
    const pid = p.body.id
    const root = await api.json(`/projects/${pid}/nodes`, 'POST', { title: '根章', summary: '序场', content: '晨雾覆盖湖面。' })
    assert.equal(root.status, 201)
    const child = await api.json(`/projects/${pid}/nodes`, 'POST', { title: '目标章', summary: '续场', content: '她走向湖边。', parent_id: root.body.id })
    assert.equal(child.status, 201)
    assert.equal((await api.json(`/nodes/${child.body.id}/select`, 'POST', {})).status, 200)
    const add = async (subject_name, value) => {
      const res = await api.json(`/projects/${pid}/ledger:update`, 'POST', {
        kind: 'fact', data: { subject_type: 'world', subject_name, predicate: '规则', value, valid_from_node: null }
      })
      assert.equal(res.status, 200, JSON.stringify(res.body))
      const row = res.body.facts.find(f => f.subject_name === subject_name && f.value === value)
      assert.ok(row)
      return row.id
    }
    const confirmed = await add('已证实全局规则', '旧书只可借阅')
    const pendingHere = await add('待核章节规则', '夜间不通航')
    const pendingGlobal = await add('待核全局规则', '灯塔一直开放')
    // The startServer() handle is the ONLY permitted DB location. Never accept
    // a user or env DB path, and verify the unique scratch directory first.
    const realDir = fs.realpathSync(dataDir)
    const tmpReal = fs.realpathSync(os.tmpdir())
    assert.equal(path.dirname(realDir).toLowerCase(), tmpReal.toLowerCase())
    assert.ok(path.basename(realDir).startsWith('sw-e2e-'))
    const dbPath = fs.realpathSync(path.join(realDir, 'e2e.db'))
    assert.equal(path.dirname(dbPath).toLowerCase(), realDir.toLowerCase())
    const fixture = String.raw`
import json, sqlite3, sys
db,pid,*ids=sys.argv[1:]
with sqlite3.connect(db) as con:
    for entry_id in ids:
        row=con.execute('SELECT seq,snapshot_json FROM ledger_state_changes WHERE project_id=? AND entry_id=? AND kind=?', (pid,entry_id,"fact")).fetchone()
        assert row is not None
        seq,payload=row
        snapshot=json.loads(payload)
        assert snapshot.pop('_scope_explicit',None) is True
        count=con.execute('UPDATE ledger_state_changes SET snapshot_json=?,quarantine_reason=? WHERE seq=? AND project_id=?',(json.dumps(snapshot,ensure_ascii=False),'legacy_ambiguous_author_scope',seq,pid)).rowcount
        assert count==1
    assert con.execute("PRAGMA foreign_key_check").fetchall()==[]
`
    const injected = spawnSync(process.platform === 'win32' ? 'uv.exe' : 'uv',
      ['run','--frozen','python','-B','-X','utf8','-c',fixture,dbPath,pid,pendingHere,pendingGlobal],
      {cwd:BACKEND_DIR, env:{...process.env,STORYWEAVER_DATABASE_URL:`sqlite:///${dbPath.replace(/\\/g,'/')}`,STORYWEAVER_LLM_PROVIDER:'fake',STORYWEAVER_DEEPSEEK_API_KEY:''}, encoding:'utf8', windowsHide:true})
    assert.equal(injected.status,0,injected.stderr)
    const ledgerAt = async (node) => (await api(`/projects/${pid}/ledger?node_id=${node}`)).body
    const before=await ledgerAt(child.body.id)
    check('旧待核数据未进入有效状态',before.pending_review.length===2 && before.facts.length===1 && before.facts[0].id===confirmed)
    browser=await launchBrowser()
    const { page:ui, failedRequests, unexpectedConsole }=await openPage(browser)
    await ui.goto(`${base}/projects/${pid}/ledger`, {waitUntil:'networkidle'})
    const timeout=30000
    await ui.getByText('旧台账待核（2）',{exact:true}).waitFor({timeout})
    check('真实台账面板显示待核数量与原因',await ui.getByText('原作者条目缺失可证明的生效章节').count()===2)
    const row=(subject)=>ui.locator('div.rounded-md.border').filter({hasText:subject})
    const here=row('待核章节规则')
    // Cancellation is a UI confirmation, not a network action to the ledger.
    ui.once('dialog',dialog=>dialog.dismiss())
    await here.getByRole('button',{name:'确认从当前章生效'}).click()
    const afterCancel=await ledgerAt(child.body.id)
    check('取消认领后重读仍为待核',afterCancel.pending_review.length===2 && !afterCancel.facts.some(f=>f.id===pendingHere))
    ui.once('dialog',dialog=>dialog.accept())
    const [confirmedHere]=await Promise.all([
      ui.waitForResponse(r=>r.url().includes('/ledger:resolve') && r.request().method()==='POST',{timeout}),
      here.getByRole('button',{name:'确认从当前章生效'}).click(),
    ])
    check('通过真实按钮认领目标章节',confirmedHere.status()===200)
    await ui.getByText('旧台账待核（1）',{exact:true}).waitFor({timeout})
    const global=row('待核全局规则')
    ui.once('dialog',dialog=>dialog.accept())
    const [confirmedGlobal]=await Promise.all([
      ui.waitForResponse(r=>r.url().includes('/ledger:resolve') && r.request().method()==='POST',{timeout}),
      global.getByRole('button',{name:'确认全局有效'}).click(),
    ])
    check('通过真实按钮明确认领全局',confirmedGlobal.status()===200)
    await ui.reload({waitUntil:'networkidle'})
    check('重新打开待核列表已清空',await ui.getByText(/旧台账待核（/).count()===0)
    const old=await ledgerAt(root.body.id), current=await ledgerAt(child.body.id)
    check('历史根章只看到两项全局值',old.facts.length===2 && [confirmed,pendingGlobal].every(id=>old.facts.some(f=>f.id===id)))
    check('目标章看到三项事实且生效范围正确',current.facts.length===3 && current.facts.find(f=>f.id===pendingHere)?.valid_from_node===child.body.id && current.pending_review.length===0)
    const proof=spawnSync(process.platform === 'win32' ? 'uv.exe' : 'uv',[
      'run','--frozen','python','-B','-c',
      'import sqlite3,sys; c=sqlite3.connect(sys.argv[1]); assert c.execute("SELECT count(*) FROM ledger_state_changes WHERE project_id=? AND quarantine_reason=?", (sys.argv[2],"legacy_ambiguous_author_scope")).fetchone()[0]==2',
      dbPath,pid],{cwd:BACKEND_DIR,env:{...process.env,STORYWEAVER_LLM_PROVIDER:'fake',STORYWEAVER_DEEPSEEK_API_KEY:''},encoding:'utf8',windowsHide:true})
    check('两条原始隔离版本仍保留在独立事务',proof.status===0,proof.stderr)
    check('未产生异常浏览器请求或错误',failedRequests.length===0 && unexpectedConsole().length===0)
  } finally {
    if (browser) await browser.close()
    if (server) await server.stop()
  }
  summarize()
}
main().catch(error=>{console.error(error);process.exitCode=1})
