/**
 * §3.8 专注模式与参考栏。
 *
 * 验的是方案里那四条验收，其中最容易做错的是**「参考栏不能误改 Canon」**：
 * 参考栏一旦出现输入框或保存按钮，它就变成第二份需要同步的故事事实，
 * 而项目已明确「设定只有一份，在设置页」。所以这里不只验「看得见」，
 * 还要验「改不动」。
 *
 *   1. 键盘可进入 / 退出专注（Ctrl/Cmd+Shift+F、Esc）；
 *   2. 专注下保存状态与字数始终可见（隐藏它会让作者误以为已保存）；
 *   3. 编辑 / 切章 / 保存行为不变（专注只是换布局，不是换流程）；
 *   4. 参考栏只读：没有输入框、没有保存按钮，切走再回来故事事实一字未改；
 *   5. 窄屏切成抽屉。
 */
'use strict'

const { runSpec, openPage } = require('../lib/harness.cjs')

const CH1 = '雨夜，铜铃响了一声。她把伞收在门边。'
const CH2 = '他翻开旧信，纸角已经发脆。'
const CH3 = '窗外的雨小了，街上有人推车经过。'

runSpec('focus-mode', async ({ base, api, browser, checks }) => {
  const { check } = checks

  // --- 造数据 ---------------------------------------------------------------
  const project = await api.json('/projects', 'POST', {
    title: 'E2E 专注模式',
    inspiration: '一家只在雨夜开门的旧书店',
  })
  check('创建项目', project.status === 201, String(project.status))
  const projectId = project.body.id

  // 故事事实：参考栏要展示它，并且**不能被参考栏改掉**。
  const bible = {
    logline: '一个只在雨夜开门的旧书店',
    characters: '店主：四十岁，话少\n来客：抱着旧信',
    world: '南方小城，梅雨季',
    tone: '克制的怀念',
    rules: '书店只在雨夜开门',
    ending_direction: '开放',
  }
  const saved = await api.json(`/projects/${projectId}`, 'PATCH', {
    story_bible: bible,
  })
  check('写入故事事实', saved.status === 200, String(saved.status))

  // 三条大纲，用来验「本章在大纲里的位置」。
  const outline = await api.json(`/projects/${projectId}/outline`, 'PUT', {
    items: [
      { text: '雨夜推开旧书店的门' },
      { text: '发现一封没有寄出的信' },
      { text: '决定把信交出去' },
    ],
  })
  check('写入三条大纲', (outline.body.items || []).length === 3)
  const outlineItems = outline.body.items || []

  const ch1 = await api.json(`/projects/${projectId}/nodes`, 'POST', {
    title: '第一章 铜铃',
    summary: '开场',
    core: '建立',
    parent_id: null,
    content: CH1,
    outline_item_id: outlineItems[0].id,
  })
  const ch2 = await api.json(`/projects/${projectId}/nodes`, 'POST', {
    title: '第二章 旧信',
    summary: '推进',
    core: '转折',
    parent_id: ch1.body.id,
    content: CH2,
    outline_item_id: outlineItems[1].id,
  })
  const ch3 = await api.json(`/projects/${projectId}/nodes`, 'POST', {
    title: '第三章 交信',
    summary: '收束',
    core: '变化',
    parent_id: ch2.body.id,
    content: CH3,
    outline_item_id: outlineItems[2].id,
  })
  check(
    '建三章并挂到大纲',
    ch1.status === 201 && ch2.status === 201 && ch3.status === 201,
  )
  await api(`/nodes/${ch1.body.id}/select`, { method: 'POST' })
  await api(`/nodes/${ch2.body.id}/select`, { method: 'POST' })
  await api(`/nodes/${ch3.body.id}/select`, { method: 'POST' })

  const page = await openPage(browser)
  const ui = page.page

  /** 正文只在树接口里，没有 GET /nodes/{id}。 */
  async function nodeContent(nodeId) {
    const tree = await api(`/projects/${projectId}/tree`)
    const find = (items) => {
      for (const item of items) {
        if (item.id === nodeId) return item.content || ''
        const nested = item.children ? find(item.children) : ''
        if (nested) return nested
      }
      return ''
    }
    return find(tree.body.nodes || tree.body.roots || [])
  }

  await ui.goto(`${base}/projects/${projectId}/manuscript`, { waitUntil: 'networkidle' })
  await ui.getByRole('heading', { name: '正文' }).waitFor({ timeout: 15000 })

  // --- 1. 键盘进入专注 ------------------------------------------------------
  // 目录用 `hidden` 隐藏而非卸载（保留 DOM 给滚动监听查 id），所以不能用
  // count()===0 判断，只能看可见性。
  function chapterNav() {
    return ui.locator('aside').filter({ hasText: '目录' }).first()
  }
  check('普通模式有目录', await chapterNav().isVisible())
  check(
    '普通模式有「专注」按钮',
    await ui.getByRole('button', { name: '专注' }).isVisible(),
  )

  await ui.keyboard.press('Control+Shift+F')
  // 项目标题自身也带“专注”，聚焦状态必须以正文里的专注标记为准。
  const focusBadge = ui.locator('main').getByText('专注', { exact: true })
  await focusBadge.waitFor({ timeout: 8000 })
  check('快捷键进入专注', await focusBadge.isVisible())
  check('专注时收起项目导航', !await ui.getByRole('navigation', { name: '项目步骤' }).isVisible())
  check('专注下目录被隐藏', !(await chapterNav().isVisible()))
  check(
    '专注下仍有退出入口',
    await ui.getByRole('button', { name: '退出专注模式' }).isVisible(),
  )
  check(
    '专注下保存状态可见',
    (await ui.getByText(/未进入编辑|已保存|未保存的草稿/).count()) > 0,
  )

  // --- 2. 专注下编辑 / 保存行为不变 -----------------------------------------
  await ui.getByRole('button', { name: '编辑' }).first().click()
  const editor = ui.getByLabel('第一章 铜铃正文')
  await editor.waitFor({ timeout: 10000 })
  check('专注下可进入编辑', await editor.isVisible())

  await editor.fill(`${CH1}\n她抬头看了看挂在门上的铜铃。`)
  const wordsBadge = ui.getByText(/\d+ 字/).first()
  check('专注下显示字数', await wordsBadge.isVisible())

  await ui.keyboard.press('Control+s')
  await ui.waitForTimeout(1200)

  const afterSave = await nodeContent(ch1.body.id)
  check(
    'Ctrl+S 保存生效',
    afterSave.includes('她抬头看了看挂在门上的铜铃。'),
    afterSave.slice(0, 40),
  )
  check(
    '保存后回到已保存状态',
    (await ui.getByText('已保存').count()) > 0 || (await ui.getByText('未进入编辑').count()) > 0,
  )

  // --- 3. 参考栏：可打开、内容正确、只读 ------------------------------------
  await ui.getByRole('button', { name: '打开参考栏' }).click()
  const reference = ui.getByRole('complementary', { name: '参考栏' })
  // 窄屏走抽屉（role 不是 complementary），这里宽屏 1280×800 走侧栏。
  await reference.waitFor({ timeout: 10000 })
  check('参考栏可打开', await reference.isVisible())
  check(
    '参考栏标明只读',
    await reference.getByText(/参考（只读）/).isVisible(),
  )

  check('参考栏显示大纲位置', await reference.getByText('大纲位置').isVisible())
  // 参考栏的数据是异步取的：打开面板那一刻还没回来，取瞬时可见性会在
  // 慢机器上偶发 false。这里等它出现再断言。
  await reference.getByText('发现一封没有寄出的信').waitFor({ timeout: 10000 })
  check('参考栏显示本章所属大纲', true)
  await reference.getByText('故事事实').waitFor({ timeout: 10000 })
  check('参考栏显示故事事实', true)
  await reference.getByText(/店主：四十岁/).waitFor({ timeout: 10000 })
  check('参考栏显示人物', true)

  // 只读的核心断言：栏内不得有任何可编辑控件。
  const editableInReference = await reference
    .locator('input, textarea, select, [contenteditable="true"]')
    .count()
  check(
    '参考栏内没有可编辑控件',
    editableInReference === 0,
    String(editableInReference),
  )
  const saveButtons = await reference.getByRole('button', { name: /保存/ }).count()
  check('参考栏内没有保存按钮', saveButtons === 0, String(saveButtons))

  // 故事事实经参考栏渲染后，接口读回来必须一字未改。
  const bibleAfter = await api(`/projects/${projectId}`)
  check(
    '故事事实未被参考栏改动',
    JSON.stringify(bibleAfter.body.story_bible) === JSON.stringify(bible),
    JSON.stringify(bibleAfter.body.story_bible).slice(0, 60),
  )

  // --- 4. 前情只到本章之前 --------------------------------------------------
  // 现在编辑的是第一章，参考栏应说「这是第一章」，不能剧透后面两章。
  check(
    '第一章不显示后文',
    await reference.getByText('这是第一章').isVisible(),
  )
  check(
    '参考栏不剧透后续章节标题',
    (await reference.getByText('第三章 交信').count()) === 0,
  )

  // --- 5. Esc 退出专注 ------------------------------------------------------
  // 有未保存修改时 Esc 不接管（交给确认弹窗），所以先确保已保存。
  const dirtyCheck = await ui.getByText('未保存的草稿').count()
  if (dirtyCheck > 0) {
    await ui.keyboard.press('Control+s')
    await ui.waitForTimeout(1200)
  }
  await ui.keyboard.press('Escape')
  await ui.waitForTimeout(600)
  check('Esc 退出专注', await chapterNav().isVisible())

  // --- 6. 刷新后偏好仍在 ----------------------------------------------------
  await ui.reload({ waitUntil: 'networkidle' })
  await ui.getByRole('heading', { name: '正文' }).waitFor({ timeout: 15000 })
  // 退出专注后 focus=false 已落 localStorage；刷新应保持普通模式。
  check('刷新后仍是非专注模式', await chapterNav().isVisible())
  check(
    '刷新后参考栏偏好保留',
    await reference.isVisible(),
  )

  // --- 7. 窄屏抽屉 ----------------------------------------------------------
  await ui.setViewportSize({ width: 480, height: 900 })
  await ui.waitForTimeout(700)
  // 480px 下侧栏被 `hidden lg:block` 收起，改为抽屉形态（带关闭按钮的全屏遮罩）。
  check(
    '窄屏参考栏切成抽屉',
    await ui.getByRole('button', { name: '关闭参考栏' }).isVisible(),
  )
  await ui.getByRole('button', { name: '关闭参考栏' }).click()
  await ui.waitForTimeout(600)
  check(
    '抽屉可关闭',
    (await ui.getByText('参考（只读）').count()) === 0,
  )

  // --- 控制台 ---------------------------------------------------------------
  const unexpected = page.unexpectedConsole()
  check('非预期 console 错误为 0', unexpected.length === 0, unexpected.join(' | '))
  check(
    '失败请求为 0',
    page.failedRequests.length === 0,
    page.failedRequests.join(' | '),
  )
})