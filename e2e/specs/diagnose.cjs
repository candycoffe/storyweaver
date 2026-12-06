/**
 * §3.9 诊断模式：选中一段，只拿意见，正文一个字都不变。
 *
 * 验四件事：
 *   1. 弹窗里能切「诊断」，说明文案写清不改正文；
 *   2. 意见带引用（指回原文的那句）与具体建议；
 *   3. 诊断模式下没有「采纳」入口——没有可采纳的东西；
 *   4. 切回「改写」后旧诊断清空，不会和改写结果混着显示。
 */
'use strict'

const { runSpec, openPage } = require('../lib/harness.cjs')

const CONTENT =
  '他推开门，雨声灌了进来。屋里没有开灯，桌上放着半杯冷掉的茶。' +
  '他站着没动，听着楼上的脚步声。那声音很轻，像是怕被他听见。'
const SELECTED = '屋里没有开灯，桌上放着半杯冷掉的茶。他站着没动，听着楼上的脚步声。'

runSpec('diagnose', async ({ base, api, browser, checks }) => {
  const { check } = checks

  const project = await api.json('/projects', 'POST', { title: '诊断 E2E' })
  if (project.status !== 201) throw new Error('建项目失败 ' + JSON.stringify(project))
  const projectId = project.body.id

  const node = await api.json('/projects/' + projectId + '/nodes', 'POST', {
    title: '第一章',
    summary: '雨夜',
    core: '主角在雨夜回到空屋',
    parent_id: null,
  })
  if (node.status !== 201) throw new Error('建节点失败 ' + JSON.stringify(node))
  const nodeId = node.body.id

  const saved = await api('/nodes/' + nodeId, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ content: CONTENT }),
  })
  if (saved.status !== 200) throw new Error('写入正文失败 ' + String(saved.status))

  const { page, failedRequests, unexpectedConsole } = await openPage(browser)
  const ui = page
  await ui.goto(base + '/projects/' + projectId + '/tree', { waitUntil: 'networkidle' })

  const flowNode = ui.locator('.react-flow__node').first()
  await flowNode.waitFor({ timeout: 20000 })
  await flowNode.click()

  const textarea = ui.locator('#node-content')
  await textarea.waitFor({ timeout: 20000 })
  check('详情面板载入正文', (await textarea.inputValue()) === CONTENT)

  const start = CONTENT.indexOf('屋里没有开灯')
  const end = start + SELECTED.length
  await textarea.click()
  await textarea.evaluate(
    (el, [s, e]) => {
      el.focus()
      el.setSelectionRange(s, e)
    },
    [start, end],
  )
  await ui.getByRole('button', { name: '改选中段' }).click()
  const dialog = ui.locator('dialog[open]').first()
  await dialog.waitFor({ timeout: 10000 })

  // --- 切到诊断 ------------------------------------------------------------
  await dialog.getByRole('button', { name: '诊断', exact: true }).click()
  check(
    '诊断模式说明不改正文',
    (await dialog.getByText('只给意见，不改正文').count()) >= 1,
  )

  await dialog.getByRole('button', { name: '生成诊断' }).click()
  await dialog.getByText(/假诊断/).first().waitFor({ timeout: 30000 })
  check('生成诊断意见', true)
  check(
    '意见带上问题类型标签',
    (await dialog.getByText('节奏', { exact: true }).count()) >= 1,
  )
  check(
    '意见引用了原文',
    (await dialog.getByText(/屋里没有开灯/).count()) >= 1,
  )
  check(
    '意见带怎么改',
    (await dialog.getByText(/怎么改/).count()) >= 2,
  )
  check(
    '引用能对上原文时不标「引用没对上原文」',
    (await dialog.getByText('引用没对上原文').count()) === 0,
  )
  check(
    '诊断模式下没有采纳入口',
    (await dialog.getByRole('button', { name: '采纳并回到编辑器' }).count()) === 0,
  )

  // 正文一个字没变：诊断不写库，也不回填编辑器。
  check('正文没有被改动', (await textarea.inputValue()) === CONTENT)

  // --- 切回改写：旧诊断清空 ------------------------------------------------
  await dialog.getByRole('button', { name: '改写', exact: true }).click()
  check(
    '切回改写后诊断结果清空',
    (await dialog.getByText(/假诊断/).count()) === 0,
  )
  check(
    '切回改写后出现生成建议',
    (await dialog.getByRole('button', { name: '生成建议' }).count()) === 1,
  )

  check('非预期 console 错误为 0', unexpectedConsole().length === 0, unexpectedConsole().join(' | '))
  check('失败请求为 0', failedRequests.length === 0, failedRequests.join(' | '))
})
