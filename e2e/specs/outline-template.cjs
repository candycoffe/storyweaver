/**
 * 3.3 可选大纲模板：选模板 → 看到条目 → 改/删 → 填入草稿 → 保存。
 *
 * 这条 spec 守的不是「模板文案好不好」，而是三条边界：
 *
 * 1. **不选模板完全可行**：模板是入口之一，不是必经步骤。全程不碰模板也能
 *    把大纲写完并保存。
 * 2. **填入不等于落库**：无论用模板还是 AI，都要等作者点保存。所以断言查的
 *    是接口里的条数，而不是界面上的行数。
 * 3. **已有大纲不被覆盖**：已有内容时只追加。方案验收原文是「已有大纲/节点
 *    归属不被覆盖」，所以这条要在有节点归属的情况下验，而不只是验条数。
 */
'use strict'

const { runSpec, openPage } = require('../lib/harness.cjs')

runSpec('outline-template', async ({ base, api, browser, checks }) => {
  const { check } = checks

  const project = await api.json('/projects', 'POST', {
    title: 'E2E 模板',
    inspiration: '灯塔看守人每天记录一艘不存在的船的航向。',
  })
  if (project.status !== 201) throw new Error(`建项目失败 ${JSON.stringify(project)}`)
  const projectId = project.body.id

  const page = await openPage(browser)
  const ui = page.page

  const row = (n) => ui.getByLabel(`第 ${n} 条大纲`)
  const templateRow = (n) => ui.getByLabel(`模板第 ${n} 条`)
  const saveButton = () => ui.getByRole('button', { name: '保存', exact: true })
  const outlineRows = async () =>
    (await api(`/projects/${projectId}/outline`)).body.items

  await ui.goto(`${base}/projects/${projectId}/outline`, { waitUntil: 'networkidle' })
  await ui.getByText('还没有大纲').first().waitFor({ timeout: 20000 })

  // —— 1. 空态也能不用模板：先确认「自己写一条」这条路仍然在 ——
  check(
    '空态仍提供自己写一条',
    await ui.getByRole('button', { name: '自己写一条' }).isVisible(),
  )
  check(
    '空态提供用模板入口',
    await ui.getByRole('button', { name: '用模板' }).first().isVisible(),
  )

  // —— 2. 打开模板弹窗，四个模板都在 ——
  await ui.getByRole('button', { name: '用模板' }).first().click()
  const dialog = ui.locator('dialog[open]').first()
  await dialog.waitFor({ timeout: 10000 })
  check(
    '四个模板都在',
    (await dialog.getByRole('button', { pressed: true }).count()) === 1 &&
      (await dialog.getByRole('button', { pressed: false }).count()) >= 3,
  )
  // 用「模板卡片按钮」的可访问名判断，而不是 getByText：标签与图标、徽标在
  // 同一个 span 里，精确文本匹配会因为空白与嵌套节点而抖。
  const templateCard = (name) =>
    dialog.getByRole('button', { name: new RegExp(name) })
  check('有短篇模板', (await templateCard('短篇一条线').count()) === 1)
  check('有三幕模板', (await templateCard('三幕结构').count()) === 1)
  check('有悬疑模板', (await templateCard('悬疑 / 揭示').count()) === 1)
  check('有连载模板', (await templateCard('连载阶段').count()) === 1)

  // 默认选中第一个模板，条目已经渲染出来（可编辑，不是纯预览）。
  check(
    '默认模板显示 6 条（短篇）',
    (await dialog.getByLabel(/模板第 \d+ 条/).count()) === 6,
  )

  // —— 3. 切换模板：条目随之替换 ——
  await templateCard('三幕结构').click()
  check(
    '切到三幕后 10 条',
    (await dialog.getByLabel(/模板第 \d+ 条/).count()) === 10,
  )

  // —— 4. 条目可改、可删 ——
  await templateRow(1).fill('日常：灯塔的作息，与那本航海日志')
  await dialog.getByRole('button', { name: '移除第 10 条' }).click()
  check(
    '删一条后 9 条',
    (await dialog.getByLabel(/模板第 \d+ 条/).count()) === 9,
  )

  // —— 5. 填入草稿，但**不落库** ——
  await dialog.getByRole('button', { name: /填入这些条目/ }).click()
  await ui.waitForTimeout(150)
  check('填入后草稿 9 条', (await ui.getByLabel(/条大纲/).count()) === 9)
  check('填入后仍未落库', (await outlineRows()).length === 0)
  check('显示未保存标记', await ui.getByText('未保存', { exact: true }).first().isVisible())
  check(
    '有模板使用提示',
    await ui.getByText(/已按「三幕结构」填入草稿/).isVisible(),
  )
  check('第 1 条是改过的文案', (await row(1).inputValue()).startsWith('日常：灯塔的作息'))

  // —— 6. 保存 ——
  await saveButton().click()
  await ui.waitForTimeout(400)
  const saved = await outlineRows()
  check('保存后落库 9 条', saved.length === 9, `实际 ${saved.length}`)
  check(
    '落库文案是编辑后的版本',
    saved[0].text === '日常：灯塔的作息，与那本航海日志',
  )
  check('保存后未保存标记消失', (await ui.getByText('未保存', { exact: true }).count()) === 0)
  check('保存后模板提示自动收起', (await ui.getByText(/已按「/).count()) === 0)

  // —— 7. 已有大纲时用模板：只追加，不覆盖 ——
  // 先给第一条挂一个节点，验证归属不会被模板动到。
  const root = await api.json(`/projects/${projectId}/nodes`, 'POST', {
    parent_id: null,
    title: '第一章 灯塔',
    summary: '她把那本日志翻到最后一页，航向栏是空的。',
  })
  if (root.status !== 201) throw new Error(`建节点失败 ${JSON.stringify(root)}`)
  const nodeId = root.body.id
  const firstItemId = saved[0].id
  const linked = await api.json(`/projects/${projectId}/outline`, 'PUT', {
    items: saved.map((item, index) => ({
      id: item.id,
      text: item.text,
      node_ids: index === 0 ? [nodeId] : [],
    })),
  })
  if (linked.status !== 200) throw new Error(`挂节点失败 ${JSON.stringify(linked)}`)

  await ui.reload({ waitUntil: 'networkidle' })
  await ui.getByLabel('第 1 条大纲').waitFor({ timeout: 20000 })

  await ui.getByRole('button', { name: '用模板' }).click()
  const dialog2 = ui.locator('dialog[open]').first()
  await dialog2.waitFor({ timeout: 10000 })
  check(
    '已有大纲时提示是追加',
    (await dialog2.getByText(/会追加在后面，不会覆盖已有内容/).count()) === 1,
  )
  await dialog2.getByRole('button', { name: /短篇一条线/ }).click()
  await dialog2.getByRole('button', { name: /填入这些条目/ }).click()
  await ui.waitForTimeout(150)
  check('追加后草稿 15 条', (await ui.getByLabel(/条大纲/).count()) === 15)
  check('追加后仍未落库（仍 9 条）', (await outlineRows()).length === 9)

  await saveButton().click()
  await ui.waitForTimeout(400)
  const merged = await outlineRows()
  check('保存后 15 条', merged.length === 15, `实际 ${merged.length}`)
  check('原有第 1 条还在原位', merged[0].id === firstItemId)
  check(
    '原有第 1 条的节点归属没被覆盖',
    (merged[0].nodes ?? []).some((node) => node.id === nodeId),
    JSON.stringify(merged[0].nodes),
  )
  check(
    '追加的条目排在后面',
    merged.slice(9).every((item) => (item.nodes ?? []).length === 0),
  )

  // —— 8. 刷新后模板提示不再出现（它只是本次操作的即时说明） ——
  await ui.reload({ waitUntil: 'networkidle' })
  await ui.getByLabel('第 1 条大纲').waitFor({ timeout: 20000 })
  check(
    '刷新后不再显示模板提示',
    (await ui.getByText(/已按「/).count()) === 0,
  )

  check(
    '无异常 console 错误',
    page.unexpectedConsole().length === 0,
    page.unexpectedConsole().join(' | '),
  )
})