/**
 * §3.5 正文草稿自动恢复。
 *
 * 要验的是方案的四条验收，而不是「草稿功能看起来在」：
 *   1. **浏览器重启后**可恢复最后一次落盘草稿（不是刷新页面——刷新时
 *      sessionStorage 还在，草稿仍算「本标签页的」，那是更容易通过的路）；
 *   2. 正文已变化时不覆盖：恢复只填编辑器，且「草稿基于更早版本」必须让作者
 *      明确知道并二次确认；
 *   3. 多标签 / 多项目草稿互不串用，冲突时都保留；
 *   4. 删除项目后清理孤儿草稿，且**不能**顺手删掉别的项目的草稿。
 *
 * 为什么用持久化上下文：`browser.newPage()` 给的是临时上下文，关掉就没了，
 * 验不了重启。`launchPersistentContext(profileDir)` 关掉再开同一个目录，
 * IndexedDB 会留着而 sessionStorage 会清空——正好是真实重启的语义。
 */
'use strict'

const fs = require('node:fs')
const os = require('node:os')
const path = require('node:path')

const { runSpec, openPage } = require('../lib/harness.cjs')

const OFFICIAL = '他推开门，雨声灌了进来。屋里没有开灯。'
const DRAFT_AFTER_RESTART = OFFICIAL + '楼下有人在喊他的名字。'
const TAB1_TEXT = DRAFT_AFTER_RESTART + '他把伞靠在门边。'
const TAB2_TEXT = DRAFT_AFTER_RESTART + '楼道的灯忽明忽暗。'
const STALE_TEXT = DRAFT_AFTER_RESTART + '桌上的茶还冒着热气。'
const NEWER_OFFICIAL = '他推开门，屋里灯火通明，桌上放着一封拆开的信。'
const PROJECT_B_OFFICIAL = '另一个项目的正文，与草稿隔离无关。'
const PROJECT_B_DRAFT = PROJECT_B_OFFICIAL + '（B 的本地草稿）'

/**
 * 读当前页面里 IndexedDB 的全部草稿记录。
 *
 * `onupgradeneeded` 必须建**与应用完全相同**的结构：测试若抢在应用之前
 * 打开这个库，就会留下一个没有 drafts 表的 v1 库，而应用的 `openDb()` 只在
 * `onupgradeneeded` 里建表——同版本再打开不会触发升级，草稿会永久写不进去。
 * 这一点踩过：症状是「草稿 0 条 + 恢复提示永不出现」，看起来像产品缺陷。
 */
async function readDrafts(ui) {
  return ui.evaluate(async () => {
    const me=await (await fetch('/api/v1/auth/me')).json()
    if(!me.storage_instance||!me.user?.id)return []
    const scope=JSON.stringify([me.auth_mode,me.storage_instance,'/api/v1',me.user.id]);const name='storyweaver-drafts-v2:'+scope
    const db = await new Promise((resolve, reject) => {
      const request = indexedDB.open(name, 1)
      request.onupgradeneeded = () => {
        const database = request.result
        if (!database.objectStoreNames.contains('drafts')) {
          const store = database.createObjectStore('drafts', { keyPath: 'key' })
          store.createIndex('byNode', ['projectId', 'nodeId'], { unique: false })
          store.createIndex('byProject', 'projectId', { unique: false })
        }
      }
      request.onsuccess = () => resolve(request.result)
      request.onerror = () => reject(request.error)
      request.onblocked = () => reject(new Error('db blocked'))
    })
    const rows = await new Promise((resolve, reject) => {
      const tx = db.transaction('drafts', 'readonly')
      const query = tx.objectStore('drafts').getAll()
      query.onsuccess = () => resolve(query.result || [])
      query.onerror = () => reject(query.error)
    })
    db.close()
    return rows.map((row) => ({
      key: row.key,
      projectId: row.projectId,
      nodeId: row.nodeId,
      tabSessionId: row.tabSessionId,
      content: row.content,
      baseContentHash: row.baseContentHash ?? null,
    }))
  })
}

/** 按条件轮询，不靠固定 sleep；超时把最后一次结果打出来。 */
async function pollUntil(probe, predicate, timeout = 20000, interval = 200) {
  const deadline = Date.now() + timeout
  let last = null
  while (Date.now() < deadline) {
    last = await probe()
    if (predicate(last)) return last
    await new Promise((resolve) => setTimeout(resolve, interval))
  }
  throw new Error('等待超时，最后一次结果：' + JSON.stringify(last))
}

const waitForDraftCount = (ui, expected, timeout) =>
  pollUntil(() => readDrafts(ui), (rows) => rows.length === expected, timeout)

const waitForDraftContent = (ui, content, timeout) =>
  pollUntil(
    () => readDrafts(ui),
    (rows) => rows.some((row) => row.content === content),
    timeout,
  )

const waitForNoDraftForTab = (ui, tabId, timeout) =>
  pollUntil(
    () => readDrafts(ui),
    (rows) => !rows.some((row) => row.tabSessionId === tabId),
    timeout,
  )

function currentTabId(ui) {
  return ui.evaluate(() => window.sessionStorage.getItem('storyweaver-tab-session'))
}

/** 打开树页并选中唯一节点，等详情面板的正文框出现。 */
async function openNodeDetail(ui, base, projectId) {
  await ui.goto(base + '/projects/' + projectId + '/tree', { waitUntil: 'networkidle' })
  const flowNode = ui.locator('.react-flow__node').first()
  await flowNode.waitFor({ timeout: 20000 })
  await flowNode.click()
  const textarea = ui.locator('#node-content')
  await textarea.waitFor({ timeout: 20000 })
  return textarea
}

/** 读服务端正式正文。没有 GET /nodes/{id}，走树接口按 id 找。 */
async function serverContent(api, projectId, nodeId) {
  const tree = await api('/projects/' + projectId + '/tree')
  const node = (tree.body?.nodes || []).find((item) => item.id === nodeId)
  return node?.content ?? null
}

async function clickSave(ui) {
  const saveBtn = ui.getByRole('button', { name: '保存修改' })
  await saveBtn.waitFor({ state: 'visible', timeout: 15000 })
  await ui.waitForFunction(
    () => {
      const target = Array.from(document.querySelectorAll('button')).find(
        (b) => (b.textContent || '').trim() === '保存修改',
      )
      return Boolean(target) && !target.disabled
    },
    { timeout: 20000 },
  )
  await saveBtn.click()
  await ui.getByText(/正文已保存|正文与台账已同步/).first().waitFor({ timeout: 30000 })
}

/** 点按钮并等原生确认框被处理完，避免用固定 sleep 猜时序。 */
async function clickWithDialog(ui, locator, action) {
  const handled = new Promise((resolve) => {
    ui.once('dialog', async (dialog) => {
      if (action === 'accept') await dialog.accept()
      else await dialog.dismiss()
      resolve()
    })
  })
  await locator.click()
  await handled
}

runSpec('draft-recovery', async ({ base, api, browser, checks }) => {
  const { check } = checks

  // --- 造数据：两个项目，各一个节点 ----------------------------------------
  const projectA = await api.json('/projects', 'POST', { title: '草稿恢复 A' })
  check('创建项目 A', projectA.status === 201, String(projectA.status))
  const projectAId = projectA.body.id
  const nodeA = await api.json('/projects/' + projectAId + '/nodes', 'POST', {
    title: '第一章',
    summary: '雨夜',
    core: '主角回到空屋',
    parent_id: null,
  })
  check('创建节点 A', nodeA.status === 201, String(nodeA.status))
  const nodeAId = nodeA.body.id
  const seedA = await api.json('/nodes/' + nodeAId, 'PATCH', { content: OFFICIAL })
  check('写入 A 的正式正文', seedA.status === 200, String(seedA.status))

  const projectB = await api.json('/projects', 'POST', { title: '草稿恢复 B' })
  const projectBId = projectB.body.id
  const nodeB = await api.json('/projects/' + projectBId + '/nodes', 'POST', {
    title: '第一章',
    summary: '另一条线',
    core: '与 A 无关',
    parent_id: null,
  })
  const nodeBId = nodeB.body.id
  await api.json('/nodes/' + nodeBId, 'PATCH', { content: PROJECT_B_OFFICIAL })
  check('创建项目 B 与节点 B', nodeB.status === 201, String(nodeB.status))

  // --- 1. 浏览器重启后可恢复 ----------------------------------------------
  const profileDir = fs.mkdtempSync(path.join(os.tmpdir(), 'sw-e2e-profile-'))
  const browserType = browser.browserType()
  const launchProfile = async () => {
    const attempts = [
      { headless: true },
      { channel: 'msedge', headless: true },
      { channel: 'chrome', headless: true },
    ]
    let lastError = null
    for (const options of attempts) {
      try {
        return await browserType.launchPersistentContext(profileDir, options)
      } catch (error) {
        lastError = error
      }
    }
    throw new Error('起不了持久化上下文：' + (lastError?.message || '未知原因'))
  }

  let context = null
  try {
    context = await launchProfile()
    let tab = await openPage(context)
    let ui = tab.page
    let textarea = await openNodeDetail(ui, base, projectAId)
    check('编辑器载入正式正文', (await textarea.inputValue()) === OFFICIAL)

    await textarea.fill(DRAFT_AFTER_RESTART)
    await waitForDraftCount(ui, 1)
    const firstDrafts = await readDrafts(ui)
    check('停顿后写入本地草稿', firstDrafts.length === 1, firstDrafts.length + ' 条')
    check('草稿内容是最后一次输入', firstDrafts[0]?.content === DRAFT_AFTER_RESTART)
    check(
      '草稿记下写入时的正文 hash',
      Boolean(firstDrafts[0]?.baseContentHash),
      firstDrafts[0]?.baseContentHash || 'null',
    )
    check('写草稿不改服务端正文', (await serverContent(api, projectAId, nodeAId)) === OFFICIAL)

    // 真重启：整个上下文关掉，再用同一个 profile 目录开起来。
    await context.close()
    context = await launchProfile()
    tab = await openPage(context)
    ui = tab.page
    textarea = await openNodeDetail(ui, base, projectAId)

    check(
      '重启后编辑器仍是正式正文（草稿没有自动覆盖）',
      (await textarea.inputValue()) === OFFICIAL,
    )
    await ui.getByText('发现本地草稿').first().waitFor({ timeout: 20000 })
    check('重启后出现草稿提示', true)
    check(
      '重启后旧标签页草稿落到「另一个标签页」栏',
      (await ui.getByText(/另一个标签页也在这章留下了草稿（1 份）/).count()) === 1,
    )
    check(
      '重启后本标签页没有自己的草稿',
      await ui.getByRole('button', { name: '恢复草稿', exact: true }).isDisabled(),
      '「恢复草稿」应为禁用',
    )
    await ui.getByRole('button', { name: '恢复到编辑器' }).first().click()
    check(
      '从另一标签页恢复后编辑器是草稿内容',
      (await textarea.inputValue()) === DRAFT_AFTER_RESTART,
    )
    check('恢复不写库', (await serverContent(api, projectAId, nodeAId)) === OFFICIAL)

    await clickSave(ui)
    check(
      '保存后写入草稿正文',
      (await serverContent(api, projectAId, nodeAId)) === DRAFT_AFTER_RESTART,
    )
    const tabIdAfterRestart = await currentTabId(ui)
    await waitForNoDraftForTab(ui, tabIdAfterRestart)
    const afterSave = await readDrafts(ui)
    check(
      '保存后只清本标签页草稿，旧标签页那份仍保留',
      afterSave.length === 1 && afterSave[0].tabSessionId !== tabIdAfterRestart,
      afterSave.length + ' 条',
    )

    // --- 3. 多标签隔离（放在「正文已变化」之前，草稿状态更干净）-----------
    await textarea.fill(TAB1_TEXT)
    await waitForDraftCount(ui, 2)
    const tab1Id = await currentTabId(ui)
    const twoDrafts = await readDrafts(ui)
    check(
      '两个标签页各有一份草稿',
      new Set(twoDrafts.map((item) => item.tabSessionId)).size === 2,
      twoDrafts.length + ' 条 / ' + new Set(twoDrafts.map((i) => i.tabSessionId)).size + ' 个标签页',
    )
    check(
      '本标签页草稿是自己写的内容',
      twoDrafts.find((item) => item.tabSessionId === tab1Id)?.content === TAB1_TEXT,
    )

    const tab2 = await openPage(context)
    const ui2 = tab2.page
    const textarea2 = await openNodeDetail(ui2, base, projectAId)
    check(
      '第二个标签页没有自己的草稿',
      await ui2.getByRole('button', { name: '恢复草稿', exact: true }).isDisabled(),
    )
    check(
      '第二个标签页能看到别人的两份草稿',
      (await ui2.getByText(/另一个标签页也在这章留下了草稿（2 份）/).count()) === 1,
    )
    await textarea2.fill(TAB2_TEXT)
    await waitForDraftCount(ui2, 3)
    const tab2Id = await currentTabId(ui2)
    const threeDrafts = await readDrafts(ui2)
    check(
      '三个标签页三份草稿，互不覆盖',
      new Set(threeDrafts.map((item) => item.tabSessionId)).size === 3,
      threeDrafts.length + ' 条',
    )
    check(
      '各标签页草稿内容互不串用',
      threeDrafts.find((item) => item.tabSessionId === tab1Id)?.content === TAB1_TEXT &&
        threeDrafts.find((item) => item.tabSessionId === tab2Id)?.content === TAB2_TEXT,
    )

    // --- 2. 正文已变化时不覆盖 --------------------------------------------
    await textarea.fill(STALE_TEXT)
    await waitForDraftContent(ui, STALE_TEXT)

    // 模拟「别处把正文改了」：另一台设备或另一个窗口保存了更新的版本。
    const newer = await api.json('/nodes/' + nodeAId, 'PATCH', { content: NEWER_OFFICIAL })
    check('别处保存了更新的正文', newer.status === 200, String(newer.status))

    textarea = await openNodeDetail(ui, base, projectAId)
    check(
      '刷新后编辑器是较新的正式正文，不是草稿',
      (await textarea.inputValue()) === NEWER_OFFICIAL,
    )
    check('草稿没有覆盖服务端', (await serverContent(api, projectAId, nodeAId)) === NEWER_OFFICIAL)
    check(
      '界面写明草稿基于更早的版本',
      (await ui.getByText(/正式正文在这份草稿之后被修改过/).count()) >= 1,
    )

    // 第一次点「恢复草稿」：取消确认 → 编辑器不动，草稿也不丢。
    await clickWithDialog(
      ui,
      ui.getByRole('button', { name: '恢复草稿', exact: true }),
      'dismiss',
    )
    check(
      '取消确认后编辑器仍是较新正文',
      (await textarea.inputValue()) === NEWER_OFFICIAL,
    )
    check(
      '取消确认后草稿仍在',
      (await readDrafts(ui)).some((item) => item.content === STALE_TEXT),
    )

    // 第二次：确认 → 填回编辑器。
    await clickWithDialog(
      ui,
      ui.getByRole('button', { name: '恢复草稿', exact: true }),
      'accept',
    )
    await ui.waitForFunction(
      (want) => {
        const el = document.querySelector('#node-content')
        return Boolean(el) && el.value === want
      },
      STALE_TEXT,
      { timeout: 15000 },
    )
    check('确认后草稿填回编辑器', true)
    check('填回编辑器仍不写库', (await serverContent(api, projectAId, nodeAId)) === NEWER_OFFICIAL)

    await clickSave(ui)
    check('保存后写入草稿正文', (await serverContent(api, projectAId, nodeAId)) === STALE_TEXT)
    const revisions = await api('/nodes/' + nodeAId + '/revisions')
    const revisionContents = (revisions.body?.revisions || []).map((item) => item.content)
    check(
      '被覆盖的较新版本仍在版本历史里',
      revisionContents.includes(NEWER_OFFICIAL),
      revisionContents.length + ' 个版本',
    )

    // --- 4. 多项目不串用 + 删除后清理孤儿 ---------------------------------
    await ui2.goto(base + '/projects/' + projectBId + '/tree', { waitUntil: 'networkidle' })
    const flowNodeB = ui2.locator('.react-flow__node').first()
    await flowNodeB.waitFor({ timeout: 20000 })
    await flowNodeB.click()
    const textareaB = ui2.locator('#node-content')
    await textareaB.waitFor({ timeout: 20000 })
    await textareaB.fill(PROJECT_B_DRAFT)
    await waitForDraftCount(ui2, 3)
    const withB = await readDrafts(ui2)
    check(
      'B 项目有自己的草稿',
      withB.some((item) => item.projectId === projectBId && item.content === PROJECT_B_DRAFT),
      withB.length + ' 条',
    )
    await ui2.close()

    // 打开 A 的树页会触发孤儿清理；B 还活着，它的草稿必须留着。
    await openNodeDetail(ui, base, projectAId)
    await waitForDraftCount(ui, 3)
    const afterPruneLive = await readDrafts(ui)
    check(
      '打开 A 的树页不会删掉 B 的草稿',
      afterPruneLive.some((item) => item.projectId === projectBId),
      afterPruneLive.length + ' 条',
    )

    // 仅明确验证作者本人确认删除才清理；列表缺席可能只是权限变化，不能自动推断。
    await ui.goto(base,{waitUntil:'networkidle'})
    const card=ui.locator('[data-slot="card"]').filter({hasText:'草稿恢复 B'}).first()
    await card.getByRole('button',{name:'删除'}).click()
    const deleteDialog=ui.getByRole('dialog');await deleteDialog.getByLabel(/输入项目标题/).fill('草稿恢复 B')
    await deleteDialog.getByRole('button',{name:'确认永久删除'}).click();await deleteDialog.waitFor({state:'hidden'})
    check('删除项目 B',(await api('/projects/'+projectBId)).status===404)

    await openNodeDetail(ui, base, projectAId)
    await waitForDraftCount(ui, 2)
    const afterPrune = await readDrafts(ui)
    check(
      '删除项目后它的草稿被清理',
      !afterPrune.some((item) => item.projectId === projectBId),
      afterPrune.length + ' 条',
    )
    check(
      'A 的草稿一条不少',
      afterPrune.filter((item) => item.projectId === projectAId).length === 2,
      afterPrune.length + ' 条',
    )

    check(
      '无异常 console 错误',
      tab.unexpectedConsole().length === 0,
      tab.unexpectedConsole().join(' | '),
    )
    check('无失败请求', tab.failedRequests.length === 0, tab.failedRequests.join(' | '))
  } finally {
    // 任何一步失败都必须关掉持久化上下文：留着它 node 进程不会退出，
    // run-all 的 spawnSync 会一直等下去——表现是「测试挂了」而不是
    // 「测试失败」，比断言失败难查得多。
    if (context) await context.close().catch(() => {})
    fs.rmSync(profileDir, { recursive: true, force: true })
  }
})
