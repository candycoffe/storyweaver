/**
 * 12.14 大纲：生成 → 逐条勾选 → 应用 → 保存 → 编辑 → 归属。
 *
 * 这条链路容易出错的地方不在「AI 写得对不对」，而在**草稿与落库的边界**：
 * 预览阶段一条都不能写库，应用之后也必须等作者点保存。所以断言主要围绕
 * 「接口里到底有没有」展开，而不是看界面长得对不对。
 */
'use strict'

const { runSpec, openPage } = require('../lib/harness.cjs')

runSpec('outline', async ({ base, api, browser, checks }) => {
  const { check } = checks

  const project = await api.json('/projects', 'POST', {
    title: 'E2E 大纲',
    inspiration: '修表匠发现父亲的表慢了七分钟，镇上的失踪案和这七分钟有关。',
  })
  if (project.status !== 201) throw new Error(`建项目失败 ${JSON.stringify(project)}`)
  const projectId = project.body.id

  const page = await openPage(browser)
  const ui = page.page

  /** 下一次原生确认框按 accept/dismiss 处理，并返回是否真的弹了框。 */
  async function nextConfirm(action) {
    let shown = false
    ui.once('dialog', async (dialog) => {
      shown = true
      if (action === 'dismiss') await dialog.dismiss()
      else await dialog.accept()
    })
    return () => shown
  }

  const row = (n) => ui.getByLabel(`第 ${n} 条大纲`)
  const saveButton = () => ui.getByRole('button', { name: '保存', exact: true })
  const outlineTotal = async () => (await api(`/projects/${projectId}/outline`)).body.total

  // 1. 空态 → AI 生成大纲（Brief → 预览 → 应用 → 保存）
  await ui.goto(`${base}/projects/${projectId}/outline`, { waitUntil: 'networkidle' })
  await ui.getByText('还没有大纲').first().waitFor({ timeout: 20000 })
  // 步骤条是「编号 + label」两个相邻文本节点，没有点号；v1.11.0 起为 10 步（新增故事线）。
  check('步骤条显示大纲步骤', await ui.getByRole('link', { name: /大纲/ }).first().isVisible())
  check(
    '步骤条共有 10 步',
    (await ui.locator('nav[aria-label="项目步骤"] a').count()) === 10,
  )

  await ui.getByRole('button', { name: '生成要求', exact:true }).first().click()
  await ui.getByLabel('内容边界').fill('不要新增主要人物')
  await ui.getByRole('button', { name: '开始生成' }).click()
  // 用 h3 定位标题而不是 getByRole('dialog')：原生 <dialog> 有隐式 role，
  // 但页面上另有 Agent 面板等容器，role 选择器在多处会命中同一个祖先。
  await ui.locator('h3', { hasText: 'AI 新大纲（14/14）' }).waitFor({ timeout: 30000 })
  const dialog = ui.locator('dialog[open]').first()
  check(
    '预览显示 14 条 AI 大纲',
    (await dialog.getByRole('checkbox', { name: /采用第/ }).count()) === 14,
  )
  check('预览期间没有落库', (await outlineTotal()) === 0)

  await dialog.getByLabel('采用第 14 条').uncheck()
  await dialog.getByRole('button', { name: '应用所选（13/14）' }).click()
  await dialog.waitFor({ state: 'detached', timeout: 15000 })
  check('应用后草稿 13 条', (await ui.getByLabel(/条大纲/).count()) === 13)
  check('应用后仍未落库', (await outlineTotal()) === 0)
  check('显示未保存标记', await ui.getByText('未保存', { exact: true }).first().isVisible())

  await saveButton().click()
  await ui.getByRole('status').filter({ hasText: '大纲已保存' }).waitFor({ timeout: 15000 })
  check('保存后接口返回 13 条', (await outlineTotal()) === 13, `total=${await outlineTotal()}`)
  check('保存按钮在无修改时禁用', await saveButton().isDisabled())

  // 2. 刷新持久化；编辑 / 上移 / 删除 / 新增
  await ui.reload({ waitUntil: 'networkidle' })
  await row(1).waitFor({ timeout: 20000 })
  check('刷新后仍是 13 条', (await ui.getByLabel(/条大纲/).count()) === 13)

  const thirdText = await row(3).inputValue()
  await row(1).fill('修表，发现表慢那天有人失踪')
  await ui.getByRole('button', { name: '上移第 3 条' }).click()
  check('上移后原第 3 条到了第 2 条', (await row(2).inputValue()) === thirdText)

  await ui.getByRole('button', { name: '删除第 13 条' }).click()
  check('删除后 12 条', (await ui.getByLabel(/条大纲/).count()) === 12)
  await ui.getByRole('button', { name: '加一条' }).click()
  await row(13).fill('真相：把表修好的人会消失')
  await saveButton().click()
  await ui.getByText('未保存', { exact: true }).first().waitFor({ state: 'detached', timeout: 15000 })

  const afterEdit = await api(`/projects/${projectId}/outline`)
  check(
    '编辑保存后第 1 条是手改内容',
    afterEdit.body.items[0].text === '修表，发现表慢那天有人失踪',
    afterEdit.body.items[0].text,
  )
  check(
    '最后一条是新增内容',
    afterEdit.body.items[12].text === '真相：把表修好的人会消失',
    afterEdit.body.items[12]?.text,
  )

  // 3. 未保存离开拦截
  await row(1).fill('临时改动')
  const firstConfirm = await nextConfirm('dismiss')
  await ui.getByRole('link', { name: /故事树/ }).first().click()
  await ui.waitForTimeout(400)
  check('未保存时点其他步骤弹确认框', firstConfirm())
  check('点取消后仍留在大纲页', ui.url().endsWith('/outline'))

  const secondConfirm = await nextConfirm('accept')
  await ui.getByRole('link', { name: /故事树/ }).first().click()
  await ui.getByText('还没有根节点').first().waitFor({ timeout: 20000 })
  check('确认离开后进入故事树', secondConfirm() && ui.url().endsWith('/tree'))

  // 4. 开篇候选 → 第一条；选中后根节点归属第一条
  await ui.getByRole('button', { name: 'AI 生成开篇' }).first().click()
  await ui.getByRole('dialog').getByRole('button', { name: '生成', exact: true }).click()
  await ui.getByText(/开篇对应大纲第 1 条/).waitFor({ timeout: 30000 })
  check('开篇区显示对应大纲第一条', (await ui.getByText(/开篇对应大纲第 1 条/).count()) === 1)

  // 不按候选标题文字过滤：标题是模型给的，措辞随 provider/提示词变化。
  // 位置更稳——候选卡就是页面上唯一的 article 组。
  const openingCandidates = ui.locator('article')
  await openingCandidates.first().getByRole('button', { name: '选中' }).click()
  await ui.locator('#node-title').waitFor({ timeout: 20000 })
  const outlineSelect = ui.getByLabel('所属大纲')
  const savedOutline = await api(`/projects/${projectId}/outline`)
  check('根节点归属第一条', (await outlineSelect.inputValue()) === savedOutline.body.items[0].id)

  // 5. 从此分支 → 候选卡报数 → 选中 advance 候选 → 归属第二条
  await ui.getByRole('button', { name: '从此分支' }).click()
  // 徽标文案是「进入第 N 条」，中间有空格（旧文案无空格）。
  await ui.getByText(/进入\s*第\s*2\s*条/).waitFor({ timeout: 30000 })
  check('候选卡标出「进入第 2 条」', (await ui.getByText(/进入\s*第\s*2\s*条/).count()) >= 1)
  check('候选卡标出「第 1 条」', (await ui.getByText(/第\s*1\s*条/).count()) >= 2)

  const advanceCard = ui.locator('article').filter({ hasText: /进入\s*第\s*2\s*条/ })
  await advanceCard.getByRole('button', { name: '选中' }).click()
  await ui.waitForFunction(
    (expected) => document.querySelector('#node-outline')?.value === expected,
    savedOutline.body.items[1].id,
    { timeout: 20000 },
  )
  check(
    '选中的 advance 候选归属第二条',
    (await outlineSelect.inputValue()) === savedOutline.body.items[1].id,
  )

  // 6. 回到大纲页看进度；点节点名跳到故事树
  await ui.goto(`${base}/projects/${projectId}/outline`, { waitUntil: 'networkidle' })
  await row(1).waitFor({ timeout: 20000 })
  check(
    '第一条下有 1 个节点',
    (await row(1).locator('xpath=../..').getByText(/已写 1 个节点/).count()) === 1,
  )
  const secondRow = ui.locator('li').filter({ has: ui.getByLabel('第 2 条大纲') })
  check('第二条下有 1 个节点', (await secondRow.getByText(/已写 1 个节点/).count()) === 1)

  await secondRow.getByRole('link').first().click()
  await ui.locator('#node-title').waitFor({ timeout: 20000 })
  check('点节点名跳到故事树并带上 node 参数', ui.url().includes('/tree?node='))
  check(
    '故事树里选中了该节点',
    (await ui.locator('#node-title').inputValue()).length > 0,
  )

  // 7. 节点详情里手动改归属
  await outlineSelect.selectOption(savedOutline.body.items[2].id)
  await ui.waitForFunction(
    (expected) => document.querySelector('#node-outline')?.value === expected,
    savedOutline.body.items[2].id,
    { timeout: 20000 },
  )
  await ui.waitForTimeout(300)
  const third = await api(`/projects/${projectId}/outline`)
  check(
    '手动改归属后第三条有节点',
    third.body.items[2].nodes.length === 1,
    JSON.stringify(third.body.items[2].nodes),
  )
  check('第二条下不再有该节点', third.body.items[1].nodes.length === 0)

  check('无异常 console 错误', page.unexpectedConsole().length === 0, page.unexpectedConsole().join(' | '))
})