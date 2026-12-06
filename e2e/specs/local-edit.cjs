/**
 * §3.9 局部 AI 编辑。
 *
 * 要验的不是「模型改得好不好」，而是几条工程约束：
 *   1. 有选区才能触发；没选区给提示而不是弹空窗；
 *   2. 弹窗里能选改法、拿到建议、双栏对照出原文与建议；
 *   3. 采纳后只回填编辑器，不自动落库；
 *   4. 保存后选区外的字符逐字不变——这是「局部」的全部意义；
 *   5. 后端拒绝非法选区时，界面把原因说出来。
 */
'use strict'

const { runSpec, openPage } = require('../lib/harness.cjs')

const CONTENT =
  '他推开门，雨声灌了进来。屋里没有开灯，桌上放着半杯冷掉的茶。' +
  '他站着没动，听着楼上的脚步声。那声音很轻，像是怕被他听见。'

const SELECTED = '屋里没有开灯，桌上放着半杯冷掉的茶。'

runSpec('local-edit', async ({ base, api, browser, checks }) => {
  const { check } = checks

  const project = await api.json('/projects', 'POST', { title: '局部编辑 E2E' })
  check('创建项目', project.status === 201, String(project.status))
  const projectId = project.body.id

  const node = await api.json(`/projects/${projectId}/nodes`, 'POST', {
    title: '第一章',
    summary: '雨夜',
    // core 是前端表单必填项；不填会在保存时被 zod 拦下，看起来像「保存没生效」。
    core: '主角在雨夜回到空屋',
    parent_id: null,
  })
  check('创建节点', node.status === 201, String(node.status))
  const nodeId = node.body.id

  const saved = await api(`/nodes/${nodeId}`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ content: CONTENT }),
  })
  check('写入正文', saved.status === 200, String(saved.status))

  const page = await openPage(browser)
  const ui = page.page
  await ui.goto(`${base}/projects/${projectId}/tree`, { waitUntil: 'networkidle' })

  // 树是 React Flow 画布，节点没有按钮语义。不用 getByText('第一章')：
  // 「当前目标：第一章」那句提示也含同样的字。
  const flowNode = ui.locator('.react-flow__node').first()
  await flowNode.waitFor({ timeout: 20000 })
  await flowNode.click()

  const textarea = ui.locator('#node-content')
  await textarea.waitFor({ timeout: 20000 })
  check('详情面板载入正文', (await textarea.inputValue()) === CONTENT, `${CONTENT.length} 字`)

  // --- 没选区时给提示 ------------------------------------------------------
  await ui.getByRole('button', { name: '改选中段' }).click()
  const hint = await ui.getByText('先在正文里选中要改的一段').first().textContent()
  check('没选区时提示先选中', Boolean(hint), hint || '')
  check(
    '没选区时不弹空窗',
    (await ui.locator('dialog[open]').count()) === 0,
    `打开着的 dialog: ${await ui.locator('dialog[open]').count()}`,
  )

  // --- 选中一段再打开 ------------------------------------------------------
  // 用 JS 设选区比鼠标拖拽稳定：拖拽会受换行与字宽影响。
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
  check('有选区时打开弹窗', true)
  check(
    '弹窗写明只改这一段',
    /只改这一段/.test((await dialog.textContent()) || ''),
  )

  // --- 生成建议 ------------------------------------------------------------
  // 弹窗默认就是「润色」；按钮限定在 dialog 内，否则会点到被遮住的详情面板。
  await dialog.getByRole('button', { name: '生成建议' }).click()
  await dialog.getByText('原文').first().waitFor({ timeout: 30000 })
  check('生成建议并显示双栏对照', true)
  check('建议栏存在', Boolean(await dialog.getByText('建议').first().textContent()))

  // --- 采纳回填 ------------------------------------------------------------
  // fake provider 对局部改写返回的是一句更紧的改写（「屋里没开灯，桌上搁着
  // 半杯凉透的茶。」），不是原样回显——这一点很重要：如果它原样回显，采纳
  // 按钮会因「没有改动」而正确禁用，测试就会在这一步莫名失败。断言改成
  // 「有内容且与原文不同」，而不是假定模型一定会改。
  const suggestion = (await ui.evaluate(() => {
    const nodes = Array.from(document.querySelectorAll('dialog[open] *'))
    const label = nodes.find((el) => el.textContent?.trim() === '建议')
    return label?.parentElement?.textContent?.trim() || ''
  })) || ''
  const adopt = dialog.getByRole('button', { name: '采纳并回到编辑器' })
  check(
    '有改动时可采纳',
    await adopt.isEnabled(),
    suggestion.slice(0, 40),
  )
  await adopt.click()
  await dialog.waitFor({ state: 'hidden', timeout: 10000 })

  const edited = await textarea.inputValue()
  check('采纳后编辑器正文已变', edited !== CONTENT, `${edited.length} 字`)
  // 选区外逐字不变——本次功能的核心不变量。
  check('选区之前的内容一字未改', edited.startsWith(CONTENT.slice(0, start)), edited.slice(0, start))
  check('选区之后的内容一字未改', edited.endsWith(CONTENT.slice(end)), edited.slice(start))

  check(
    '提示确认后需手动保存',
    Boolean(await ui.getByText(/局部改写已填回编辑器/).first().textContent()),
  )

  const beforeSave = await api(`/projects/${projectId}/tree`)
  const beforeNode = beforeSave.body.nodes.find((item) => item.id === nodeId)
  check('采纳后未自动写库', beforeNode.content === CONTENT, '仍是旧正文')

  // --- 保存 ----------------------------------------------------------------
  const saveBtn = ui.getByRole('button', { name: '保存修改' })
  await saveBtn.waitFor({ state: 'visible', timeout: 15000 })
  // 采纳后 isDirty 才变 true；等它可点再点，别用固定 sleep。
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

  const afterSave = await api(`/projects/${projectId}/tree`)
  const afterNode = afterSave.body.nodes.find((item) => item.id === nodeId)
  check('保存后写入新正文', afterNode.content === edited, `${afterNode.content.length} 字`)
  check(
    '保存后选区外仍然一字未改',
    afterNode.content.startsWith(CONTENT.slice(0, start)) &&
      afterNode.content.endsWith(CONTENT.slice(end)),
  )

  // --- 后端拒绝非法选区时界面说明原因 -------------------------------------
  const bad = await api.json(`/nodes/${nodeId}/content:local-edit`, 'POST', {
    selection_start: 0,
    selection_end: 99999,
    intent: 'polish',
  })
  check('非法选区被拒', bad.status === 422, String(bad.status))
  check(
    '拒绝原因写明范围',
    /范围/.test(bad.body?.error?.message || ''),
    bad.body?.error?.message || '',
  )

  check('无异常 console 错误', page.unexpectedConsole().length === 0, page.unexpectedConsole().join(' | '))
})