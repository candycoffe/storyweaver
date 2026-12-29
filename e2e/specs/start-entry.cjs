/**
 * §3.1 起步入口：作品类型与创作经验。
 *
 * 这一节最容易做成「给用户贴标签」，所以验的重点不是「选项能选」，
 * 而是**选项不选也能一路走通**：
 *
 *   1. 两个选择器初始都是「未表态」，不选就提交，接口读回来是空串；
 *   2. 标准任务从首次进入到保存前提 ≤5 步（标题、灵感、两次「下一步」+ 一次打开）；
 *   3. 熟练作者可跳过向导 —— 选了「直接开始」和什么都没选，设置页都不出现提示；
 *   4. 只有明确选了「带我走一遍」才提示，并且提示能关掉；
 *   5. 短篇可以直接写一章正文并导出，不需要先搭多层大纲；
 *   6. 类型只是引导：改类型不改节点数，也不影响生成请求。
 */
'use strict'

const { runSpec, openPage } = require('../lib/harness.cjs')

const CH1 = '雨夜，她把伞收在门边。铜铃响了一声，没有人来。'

runSpec('start-entry', async ({ base, api, browser, checks }) => {
  const { check } = checks

  // --- 接口层：可跳过、可改、可清空 ----------------------------------------
  const plain = await api.json('/projects', 'POST', {
    title: '什么都没选的项目',
    inspiration: '一个不表态的作者写的',
  })
  check('不选类型也能建项目', plain.status === 201, String(plain.status))
  check(
    '未表态时两个字段都是空串',
    plain.body.work_type === '' && plain.body.guidance === '',
    `work_type=${JSON.stringify(plain.body.work_type)} guidance=${JSON.stringify(plain.body.guidance)}`,
  )

  const shortProject = await api.json('/projects', 'POST', {
    title: '短篇：铜铃',
    inspiration: '一家只在雨夜开门的旧书店',
    work_type: 'short',
    guidance: 'guided',
  })
  check('带类型创建', shortProject.status === 201, String(shortProject.status))
  check(
    '类型与经验按传入保存',
    shortProject.body.work_type === 'short' && shortProject.body.guidance === 'guided',
    `${shortProject.body.work_type} / ${shortProject.body.guidance}`,
  )

  const cleared = await api.json(`/projects/${shortProject.body.id}`, 'PATCH', {
    work_type: '',
    guidance: '',
  })
  check(
    '可以改回未表态',
    cleared.status === 200 && cleared.body.work_type === '' && cleared.body.guidance === '',
    `${cleared.status} ${cleared.body.work_type}`,
  )
  // 改回去之后还能再选上，否则「清空」就成了单向操作。
  const reset = await api.json(`/projects/${shortProject.body.id}`, 'PATCH', {
    work_type: 'short',
    guidance: 'guided',
  })
  check('清空后能重新选', reset.body.work_type === 'short')

  const bad = await api.json(`/projects/${shortProject.body.id}`, 'PATCH', {
    work_type: 'medium',
  })
  check('非法类型被拒', bad.status === 422, String(bad.status))

  // 类型不改底层数据：同一条项目改成长篇，节点数一字不动。
  const node = await api.json(`/projects/${shortProject.body.id}/nodes`, 'POST', {
    title: '第一章 铜铃',
    summary: '开场',
    core: '建立',
    parent_id: null,
    content: CH1,
  })
  check('建一章正文', node.status === 201, String(node.status))
  await api(`/nodes/${node.body.id}/select`, { method: 'POST' })

  const asLong = await api.json(`/projects/${shortProject.body.id}`, 'PATCH', {
    work_type: 'long',
  })
  const treeAfter = await api(`/projects/${shortProject.body.id}/tree`)
  check(
    '改类型不动节点',
    asLong.status === 200 && (treeAfter.body.nodes || []).length === 1,
    `${asLong.status} nodes=${(treeAfter.body.nodes || []).length}`,
  )
  await api.json(`/projects/${shortProject.body.id}`, 'PATCH', { work_type: 'short' })

  // 短篇可直接导出：一个节点、零分镜也不该被阻断。
  const exportCheck = await api(`/projects/${shortProject.body.id}/export/check`)
  check('单章短篇导出检查通过', exportCheck.status === 200, String(exportCheck.status))
  check(
    '单章短篇没有阻断项',
    (exportCheck.body.blocking_errors || []).length === 0,
    JSON.stringify(exportCheck.body.blocking_errors),
  )
  const exported = await api(`/projects/${shortProject.body.id}/export/preview`)
  check(
    '单章短篇能导出正文',
    exported.status === 200 && String(exported.body).includes('铜铃响了一声'),
    String(exported.status),
  )

  // --- 页面：新建弹窗里的两个选择器 ----------------------------------------
  const page = await openPage(browser)
  const ui = page.page

  await ui.goto(base, { waitUntil: 'networkidle' })
  await ui.getByRole('heading', { name: '故事编织机' }).waitFor({ timeout: 15000 })

  // 数点击次数：方案验收要求「首次进入到保存前提 ≤5 步」。
  let steps = 0
  const click = async (locator) => {
    steps += 1
    await locator.click()
  }

  await click(ui.getByRole('button', { name: /新建项目/ }))
  const dialog = ui.getByRole('dialog')
  await dialog.waitFor({ timeout: 10000 })

  const typeGroup = dialog.getByRole('group', { name: '作品类型' })
  const guideGroup = dialog.getByRole('group', { name: '创作经验' })
  check('主旨、作品类型和引导默认折叠', !(await typeGroup.isVisible()) && !(await guideGroup.isVisible()))
  check('空灵感不会误触 AI', await dialog.getByRole('button', { name: '直接写开篇' }).isDisabled())
  // 额外检查可选设置。正常创建无需展开，不计入最短步骤。
  await dialog.getByText(/更多设置 · 主旨/).click()
  check('弹窗有作品类型选择器', await typeGroup.isVisible())
  check('弹窗有创作经验选择器', await guideGroup.isVisible())
  check(
    '两个选择器初始都未选中',
    (await typeGroup.getByRole('button', { pressed: true }).count()) === 0 &&
      (await guideGroup.getByRole('button', { pressed: true }).count()) === 0,
  )
  check(
    '每个选择器都写明可跳过',
    (await dialog.getByText('可跳过').count()) >= 2,
    String(await dialog.getByText('可跳过').count()),
  )
  await dialog.getByText(/更多设置 · 主旨/).click()

  // 熟练作者路径：什么都不选，直接建。
  steps += 1
  await dialog.getByLabel('标题').fill('雨夜旧书店')
  steps += 1
  await dialog.getByLabel('灵感').fill('一家只在雨夜开门的旧书店')
  await click(dialog.getByRole('button', { name: '创建并进入设置' }))
  await ui.getByRole('heading', { name: '项目设置' }).waitFor({ timeout: 15000 })
  check(
    '未选任何分流也能进入项目设置',
    ui.url().includes('/setup'),
    ui.url(),
  )
  check(
    '未表态时不出现引导提示',
    (await ui.getByText(/先想清这三件事/).count()) === 0,
  )

  await click(ui.getByRole('button', { name: '保存并进入大纲' }))
  await ui.getByRole('heading', { name: '大纲' }).waitFor({ timeout: 20000 })
  check(
    `标准任务 ≤5 步（实际 ${steps} 步）`,
    steps <= 5,
    `${steps} 步`,
  )

  // --- 「带我走一遍」才提示，且提示能关 --------------------------------
  const guidedProject = await api.json('/projects', 'POST', {
    title: '向导：铜铃',
    inspiration: '一家只在雨夜开门的旧书店',
    work_type: 'short',
    guidance: 'guided',
  })
  const directProject = await api.json('/projects', 'POST', {
    title: '直开：铜铃',
    inspiration: '一家只在雨夜开门的旧书店',
    work_type: 'short',
    guidance: 'direct',
  })

  await ui.goto(`${base}/projects/${guidedProject.body.id}/setup`, {
    waitUntil: 'networkidle',
  })
  await ui.getByRole('heading', { name: '项目设置' }).waitFor({ timeout: 15000 })

  check('选了向导时出现提示', await ui.getByText(/先想清这三件事/).isVisible())
  check(
    '提示写明这是短篇',
    await ui.getByText(/这是一篇短篇/).isVisible(),
  )
  // 短篇提示的三件事必须与方案原文一致，不能顺手换成通用的「起承转合」。
  const guideBox = ui.locator('[data-slot="start-guide"]')
  check(
    '短篇提示核心人物',
    (await guideBox.getByText('核心人物').count()) > 0,
  )
  check(
    '短篇提示核心冲突',
    (await guideBox.getByText('核心冲突').count()) > 0,
  )
  check(
    '短篇提示变化或结尾',
    (await guideBox.getByText('变化或结尾').count()) > 0,
  )
  check(
    '提示可随时跳过',
    await ui.getByRole('button', { name: '关闭提示' }).isVisible(),
  )

  await ui.getByRole('button', { name: '关闭提示' }).click()
  await ui.waitForTimeout(300)
  check(
    '关闭后提示消失',
    (await ui.getByText(/先想清这三件事/).count()) === 0,
  )
  // 关闭是提示层面的「这次别烦我」，不该写进项目数据。
  const stillGuided = await api(`/projects/${guidedProject.body.id}`)
  check(
    '关闭提示不改项目设置',
    stillGuided.body.guidance === 'guided',
    stillGuided.body.guidance,
  )

  // 「直接开始」= 熟练作者，进来就该是熟悉的样子。
  await ui.goto(`${base}/projects/${directProject.body.id}/setup`, {
    waitUntil: 'networkidle',
  })
  await ui.getByRole('heading', { name: '项目设置' }).waitFor({ timeout: 15000 })
  check(
    '选了「直接开始」不出现提示',
    (await ui.getByText(/先想清这三件事/).count()) === 0,
  )

  // 长篇的提示词换成主线/阶段目标/支线。
  const longProject = await api.json('/projects', 'POST', {
    title: '连载：铜铃',
    inspiration: '一家只在雨夜开门的旧书店',
    work_type: 'long',
    guidance: 'guided',
  })
  await ui.goto(`${base}/projects/${longProject.body.id}/setup`, {
    waitUntil: 'networkidle',
  })
  await ui.getByRole('heading', { name: '项目设置' }).waitFor({ timeout: 15000 })
  check('长篇提示出现', await ui.getByText(/这是一篇长篇 \/ 连载/).isVisible())
  const longBox = ui.locator('[data-slot="start-guide"]')
  check('长篇提示主线', (await longBox.getByText('主线').count()) > 0)
  check('长篇提示阶段目标', (await longBox.getByText('阶段目标').count()) > 0)
  check('长篇提示支线', (await longBox.getByText('支线').count()) > 0)

  // --- 设置页可改类型；有正文后提示退场 --------------------------------
  await ui.getByText('篇幅与引导', { exact: true }).click()
  await ui.getByRole('group', { name: '作品类型' }).getByRole('button', { name: '短篇' }).click()
  await ui.getByRole('button', { name: '保存', exact: true }).click()
  await ui.waitForTimeout(1200)
  const switched = await api(`/projects/${longProject.body.id}`)
  check('设置页能改作品类型', switched.body.work_type === 'short', switched.body.work_type)

  // 有正文之后提示不该再出现——那时作者已经在写了。
  await api.json(`/projects/${guidedProject.body.id}/nodes`, 'POST', {
    title: '第一章 铜铃',
    summary: '开场',
    core: '建立',
    parent_id: null,
    content: CH1,
  })
  await ui.goto(`${base}/projects/${guidedProject.body.id}/setup`, {
    waitUntil: 'networkidle',
  })
  await ui.getByRole('heading', { name: '项目设置' }).waitFor({ timeout: 15000 })
  check(
    '有正文后提示自动退场',
    (await ui.getByText(/先想清这三件事/).count()) === 0,
  )

  // --- 控制台与失败请求 -----------------------------------------------------
  const unexpected = page.unexpectedConsole()
  check('非预期 console 错误为 0', unexpected.length === 0, unexpected.join(' | '))
  check(
    '失败请求为 0',
    page.failedRequests.length === 0,
    page.failedRequests.join(' | '),
  )
})
