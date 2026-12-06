/**
 * C3：Agent 的上下文快照对比与交接单。
 *
 * 验三件事，每件都是「只有界面上做一次才会暴露」的：
 *   1. 只有一次快照时，界面说清楚为什么比不了，而不是给一份「没有变化」；
 *   2. 有上一轮后，能看到块级的增 / 删 / 改；
 *   3. 交接单生成 → 改 → 保存 → 改正文后立刻标「来源已变」。
 *
 * 全程 fake provider：要验的是「保存没保存、失效没失效」，不是文学质量。
 */
'use strict'

const { runSpec, openPage } = require('../lib/harness.cjs')

runSpec('agent-handoff', async ({ base, api, browser, checks }) => {
  const { check } = checks

  const project = await api.json('/projects', 'POST', { title: 'E2E 交接' })
  if (project.status !== 201) throw new Error('建项目失败 ' + JSON.stringify(project))
  const projectId = project.body.id

  const node = await api.json('/projects/' + projectId + '/nodes', 'POST', {
    title: '第一章',
    summary: '开端',
    core: '推进',
    content: '雨从钟楼落下。'.repeat(80),
  })
  if (node.status !== 201) throw new Error('建节点失败 ' + JSON.stringify(node))
  const nodeId = node.body.id

  const { page, failedRequests, unexpectedConsole } = await openPage(browser)
  const ui = page

  await ui.goto(base + '/projects/' + projectId + '/tree', { waitUntil: 'networkidle' })
  await ui.locator('.react-flow__node').first().waitFor({ timeout: 20000 })

  // --- 第一轮 ---
  await ui.getByRole('button', { name: '打开创作 Agent' }).click()
  const goalInput = ui.getByPlaceholder(/例如：按当前大纲续写第一章/)
  await goalInput.waitFor({ timeout: 15000 })
  await goalInput.fill('续写第一章，保留铜铃线索')
  await ui.getByRole('button', { name: '开始任务' }).click()
  await ui.getByText('已完成', { exact: true }).first().waitFor({ timeout: 60000 })
  check('第一轮任务完成', true)

  // --- 只有一份快照：说明比不了，而不是假装没变化 ---
  await ui.getByRole('button', { name: /上下文变化/ }).click()
  await ui.getByText(/第一次上下文快照/).first().waitFor({ timeout: 20000 })
  check('单次快照说明为什么不能比', true)

  // --- 第二轮：与上一轮对比 ---
  await ui.getByRole('button', { name: '新任务' }).click()
  await goalInput.waitFor({ timeout: 15000 })
  await goalInput.fill('再写一版，改成倒叙开头')
  await ui.getByRole('button', { name: '开始任务' }).click()
  await ui.getByText('已完成', { exact: true }).first().waitFor({ timeout: 60000 })
  check('第二轮任务完成', true)

  await ui.getByRole('button', { name: /上下文变化/ }).click()
  await ui.getByText('与上一轮任务对比').waitFor({ timeout: 20000 })
  check('有上一轮后给出对比', true)
  const stats = await ui
    .getByText(/新增 \d+ · 移除 \d+ · 变化 \d+ · 未变 \d+/)
    .first()
    .innerText()
  check('显示块级增减统计', stats.includes('新增'), stats)

  // --- 交接单：空态 → 不调模型生成 → 改 → 保存 ---
  await ui.getByRole('button', { name: '交接单' }).click()
  let dialog = ui.locator('dialog[open]')
  await dialog.getByText('还没有交接单').waitFor({ timeout: 15000 })
  check('未生成时显示空态', true)

  // 默认路径也要走一次：E2E 只点「不调模型」的话，模型那条分支在浏览器里
  // 从未被执行过（后端单测覆盖不到「按钮点了没反应」这类问题）。
  await dialog.getByRole('button', { name: '用模型整理' }).click()
  await dialog
    .getByText('已用一次模型调用整理出草稿；改完再保存。')
    .waitFor({ timeout: 20000 })
  check('默认路径可用（模型整理）', (await dialog.getByText('模型整理').count()) >= 1)

  await dialog.getByRole('button', { name: '不调模型，直接用执行记录' }).click()
  // 等「这次的」提示出现：占位符在模型草稿阶段就已经存在，等它等于没等，
  // 断言会跑在重新生成完成之前。
  await dialog
    .getByText('已用执行记录整理出草稿（没有调用模型）；改完再保存。')
    .waitFor({ timeout: 20000 })
  check('草稿标为执行记录整理', (await dialog.getByText('执行记录整理').count()) >= 1)
  const goalValue = await dialog.getByPlaceholder('这一轮要完成什么').inputValue()
  check('草稿带回本轮目标', goalValue.includes('倒叙'), goalValue)

  await dialog.getByPlaceholder('这一轮要完成什么').fill('交接：另一版开头')
  await dialog.getByRole('button', { name: '保存' }).click()
  await dialog
    .getByText('已保存。下一轮任务可以照这份交接继续。')
    .waitFor({ timeout: 20000 })
  check('保存成功', true)
  check('保存后来源仍有效', (await dialog.getByText('来源仍有效').count()) >= 1)

  // --- 关掉再开：读到保存过的版本，而不是重新生成的 ---
  await ui.keyboard.press('Escape')
  await ui.locator('dialog[open]').waitFor({ state: 'hidden', timeout: 15000 })
  await ui.getByRole('button', { name: '交接单' }).click()
  dialog = ui.locator('dialog[open]')
  await dialog.getByPlaceholder('这一轮要完成什么').waitFor({ timeout: 20000 })
  check(
    '重新打开读到保存版本',
    (await dialog.getByPlaceholder('这一轮要完成什么').inputValue()) === '交接：另一版开头',
  )

  // --- 改正文 → 来源已变 ---
  const patched = await api.json('/nodes/' + nodeId, 'PATCH', {
    content: '雨停了。'.repeat(60),
  })
  if (patched.status !== 200) throw new Error('改正文失败 ' + JSON.stringify(patched))

  await ui.keyboard.press('Escape')
  await ui.locator('dialog[open]').waitFor({ state: 'hidden', timeout: 15000 })
  await ui.getByRole('button', { name: '交接单' }).click()
  dialog = ui.locator('dialog[open]')
  await dialog.getByText('来源已变').waitFor({ timeout: 20000 })
  check('改正文后标来源已变', true)

  // 弹窗比视口高，操作行贴底：滚到底后最后一个字段必须完整可见、且不被
  // 操作行压住。只断言「按钮在」不够——被压住一半也算在。
  await dialog.evaluate((element) => {
    element.scrollTop = element.scrollHeight
  })
  const lastField = await dialog
    .getByPlaceholder('一行一条：下一轮的建议做法')
    .boundingBox()
  const footer = await dialog.getByRole('button', { name: '保存' }).boundingBox()
  check(
    '滚到底后最后一个字段完整可见',
    Boolean(lastField) && lastField.height > 30,
    JSON.stringify(lastField),
  )
  check(
    '最后一个字段没有被操作行压住',
    Boolean(lastField) && Boolean(footer) && lastField.y + lastField.height <= footer.y + 1,
    lastField && footer ? String(lastField.y + lastField.height) + ' vs ' + String(footer.y) : 'missing',
  )

  // --- C3：新任务引用上一轮交接 -------------------------------------------
  await ui.keyboard.press('Escape')
  await ui.locator('dialog[open]').waitFor({ state: 'hidden', timeout: 15000 })
  await ui.getByRole('button', { name: '新任务' }).click()
  const handoffSelect = ui.getByLabel('引用上一轮交接', { exact: true })
  await handoffSelect.waitFor({ timeout: 15000 })
  const handoffOptions = await handoffSelect.locator('option').count()
  check('新任务能选上一轮交接', handoffOptions >= 2, String(handoffOptions))
  await handoffSelect.selectOption({ index: 1 })
  await goalInput.fill('按交接继续写')
  await ui.getByRole('button', { name: '开始任务' }).click()
  await ui.getByText('已完成', { exact: true }).first().waitFor({ timeout: 60000 })
  await ui.getByRole('button', { name: /上下文检查/ }).click()
  await ui.getByText('上一轮交接').first().waitFor({ timeout: 20000 })
  check('草稿清单里有上一轮交接块', true)

  // --- 接口口径与界面一致 ---
  const conversations = await api('/projects/' + projectId + '/agent/conversations')
  const conversationId = conversations.body.items[0].id
  const detail = await api(
    '/projects/' + projectId + '/agent/conversations/' + conversationId,
  )
  const runs = detail.body.runs
  check('两轮 Run 都在', runs.length >= 2, String(runs.length))

  const latest =
    runs.find((run) => String(run.user_goal).includes('倒叙')) || runs[runs.length - 1]
  const handoff = await api(
    '/projects/' + projectId + '/agent/runs/' + latest.id + '/handoff',
  )
  check(
    '接口里交接已保存并判为失效',
    Boolean(handoff.body) && handoff.body.saved === true && handoff.body.stale === true,
    String(handoff.body && handoff.body.stale),
  )

  const diff = await api(
    '/projects/' + projectId + '/agent/runs/' + latest.id + '/snapshots/diff',
  )
  check('接口里对比是跨轮', Boolean(diff.body) && diff.body.scope === 'cross_run', String(diff.body && diff.body.scope))
  check(
    '接口里对比包含块级结果',
    Boolean(diff.body) && Array.isArray(diff.body.blocks) && diff.body.blocks.length > 0,
  )

  check('非预期 console 错误为 0', unexpectedConsole().length === 0, unexpectedConsole().join(' | '))
  check('失败请求为 0', failedRequests.length === 0, failedRequests.join(' | '))
})
