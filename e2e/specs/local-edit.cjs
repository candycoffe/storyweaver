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

  // --- 有未保存修改时不开局部编辑 ------------------------------------------
  await textarea.fill(CONTENT + '（未保存的新一句）')
  await textarea.evaluate((el) => {
    el.focus()
    el.setSelectionRange(0, 8)
  })
  await ui.getByRole('button', { name: '改选中段' }).click()
  check(
    '有未保存修改时要求先保存',
    await ui.getByText(/局部编辑基于已保存的正文/).first().isVisible(),
  )
  check(
    '有未保存修改时不弹窗',
    (await ui.locator('dialog[open]').count()) === 0,
  )
  // 还原：重新载入页面，回到已保存的正文
  await ui.reload({ waitUntil: 'networkidle' })
  await textarea.waitFor({ timeout: 20000 })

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


  // --- 逐段采纳：两段选区能配对，单段选区只能整段替换 ---
  const segProject = await api.json('/projects', 'POST', {
    title: '逐段采纳 E2E',
  })
  const twoParagraphs =
    '第一段：他推开窗，雨声很大。\n\n第二段：他站着没动，听着楼上的脚步声。'
  const segNode = await api.json(`/projects/${segProject.body.id}/nodes`, 'POST', {
    title: '第一章',
    summary: '试逐段',
    core: '试逐段',
    content: twoParagraphs,
  })
  const segNodeId = segNode.body.id
  const segResult = await api.json(`/nodes/${segNodeId}/content:local-edit`, 'POST', {
    selection_start: 0,
    selection_end: twoParagraphs.length,
    intent: 'polish',
  })
  check(
    '两段选区拿到逐段配对',
    (segResult.body.segments || []).length === 2,
    JSON.stringify((segResult.body.segments || []).length),
  )
  // 重拼靠这对偏移。真正要守的是「选区外一字不改」：造一个只选中间两段的
  // 选区，重拼后必须以原文的开头结尾收束。
  const framed = '开头一句。\n\n中间一。\n\n中间二。\n\n结尾一句。'
  const framedNode = await api.json(
    `/projects/${segProject.body.id}/nodes`,
    'POST',
    {
      title: '第三章',
      summary: '带上下文',
      core: '带上下文',
      content: framed,
      parent_id: segNodeId,
    },
  )
  // 局部编辑要求节点在当前路径上：先把这一章选中。
  await api.json(`/nodes/${framedNode.body.id}/select`, 'POST', {})
  const framedStart = framed.indexOf('中间一')
  const framedEnd = framed.indexOf('结尾一句')
  const framedResult = await api.json(
    `/nodes/${framedNode.body.id}/content:local-edit`,
    'POST',
    {
      selection_start: framedStart,
      selection_end: framedEnd,
      intent: 'polish',
    },
  )
  check(
    '带上下文的选区能改动',
    framedResult.status === 200,
    `${framedResult.status} ${JSON.stringify(framedResult.body).slice(0, 120)}`,
  )
  const pieced =
    framedResult.body.content.slice(0, framedResult.body.selection_start) +
    framedResult.body.suggestion +
    framedResult.body.content.slice(framedResult.body.selection_end)
  check(
    '重拼后仍以原文开头开始',
    pieced.startsWith('开头一句。'),
    pieced.slice(0, 12),
  )
  check(
    '重拼后仍以原文结尾结束',
    pieced.endsWith('结尾一句。'),
    pieced.slice(-12),
  )
  check(
    '配对里每段都有原文与建议',
    (segResult.body.segments || []).every(
      (item) => item.original && item.suggestion,
    ),
  )

  const singleLine = '第一句。第二句。'
  const singleNode = await api.json(
    `/projects/${segProject.body.id}/nodes`,
    'POST',
    {
      title: '第二章',
      summary: '单行',
      core: '单行',
      content: singleLine,
      parent_id: segNodeId,
    },
  )
  const noSeg = await api.json(
    `/nodes/${singleNode.body.id}/content:local-edit`,
    'POST',
    {
      selection_start: 0,
      selection_end: singleLine.length,
      intent: 'polish',
    },
  )
  check(
    '单段选区不给逐段（只能整段替换）',
    (noSeg.body.segments || []).length === 0,
    JSON.stringify((noSeg.body.segments || []).length),
  )


  // --- UI：勾掉第 2 段后采纳，编辑器里保留原文 ------------------------------
  const uiProject = await api.json('/projects', 'POST', { title: '逐段 UI E2E' })
  const uiPid = uiProject.body.id
  // 两段都含 fake 会替换的词（站着→立着），否则「有改动」不成立、采纳按钮会禁用。
  const uiText = '第一段：他站着看雨。\n\n第二段：他站着没动，听着脚步声。'
  const uiNode = await api.json(`/projects/${uiPid}/nodes`, 'POST', {
    title: '第一章',
    summary: '逐段',
    core: '逐段',
    content: uiText,
  })
  await api.json(`/nodes/${uiNode.body.id}/select`, 'POST', {})
  const segPage = await openPage(browser)
  const segUi = segPage.page
  await segUi.goto(`${base}/projects/${uiPid}/tree?node=${uiNode.body.id}`, {
    waitUntil: 'networkidle',
  })
  const segArea = segUi.locator('#node-content')
  await segArea.waitFor({ timeout: 20000 })
  await segArea.evaluate((el) => {
    el.focus()
    el.setSelectionRange(0, el.value.length)
  })
  await segUi.getByRole('button', { name: '改选中段' }).click()
  const segDialog = segUi.locator('dialog[open]').first()
  await segDialog.getByRole('button', { name: '生成建议' }).click()
  await segDialog.getByText(/逐段采纳/).first().waitFor({ timeout: 30000 })
  check('弹窗里出现逐段列表', (await segDialog.getByRole('checkbox', { name: /段采用建议/ }).count()) === 2)
  await segDialog.getByRole('checkbox', { name: '第 2 段采用建议' }).uncheck()
  check(
    '计数随勾选变化',
    (await segDialog.getByText(/1\/2 段用建议/).count()) >= 1,
  )
  await segDialog.getByRole('button', { name: '采纳并回到编辑器' }).click()
  await segDialog.waitFor({ state: 'detached', timeout: 15000 })
  const adopted = await segArea.inputValue()
  check('第 1 段用了建议', adopted.includes('立着看雨'), adopted.slice(0, 30))
  check(
    '第 2 段保留原文',
    adopted.includes('第二段：他站着没动'),
    adopted.slice(-24),
  )

  // 逐段采纳要真正落库：保存后再从服务端读回，确认两段各按所选写入。
  await segUi.getByRole('button', { name: '保存修改' }).click()
  let savedNode = null
  for (let attempt = 0; attempt < 40; attempt += 1) {
    const tree = await api(`/projects/${uiPid}/tree`)
    const row = (tree.body?.nodes || []).find(
      (item) => item.id === uiNode.body.id,
    )
    if (row && row.content && row.content.includes('立着看雨')) {
      savedNode = row
      break
    }
    await new Promise((resolve) => setTimeout(resolve, 200))
  }
  check('保存后服务端有第 1 段的建议', Boolean(savedNode), savedNode ? 'ok' : 'timeout')
  check(
    '保存后第 2 段仍是原文',
    Boolean(savedNode) && savedNode.content.includes('第二段：他站着没动'),
    savedNode ? savedNode.content.slice(-24) : '',
  )
  check(
    '保存后两段都在（没有丢段）',
    Boolean(savedNode) &&
      savedNode.content.includes('第一段') &&
      savedNode.content.trim().split(/\n\s*\n/).length === 2,
    savedNode ? String(savedNode.content.trim().split(/\n\s*\n/).length) : '',
  )


  // --- UI：段数不符时明确说只能整段替换 ------------------------------------
  const oneLine = '他站着看雨，没动。'
  const oneNode = await api.json(`/projects/${uiPid}/nodes`, 'POST', {
    title: '第二章',
    summary: '单段',
    core: '单段',
    content: oneLine,
    parent_id: uiNode.body.id,
  })
  await api.json(`/nodes/${oneNode.body.id}/select`, 'POST', {})
  await segUi.goto(`${base}/projects/${uiPid}/tree?node=${oneNode.body.id}`, {
    waitUntil: 'networkidle',
  })
  const oneArea = segUi.locator('#node-content')
  await oneArea.waitFor({ timeout: 20000 })
  await oneArea.evaluate((el) => {
    el.focus()
    el.setSelectionRange(0, el.value.length)
  })
  await segUi.getByRole('button', { name: '改选中段' }).click()
  const oneDialog = segUi.locator('dialog[open]').first()
  await oneDialog.getByRole('button', { name: '生成建议' }).click()
  await oneDialog.getByText(/只能整段替换/).waitFor({ timeout: 30000 })
  check(
    '单段时写明只能整段替换',
    (await oneDialog.getByRole('checkbox', { name: /段采用建议/ }).count()) === 0,
  )

  check('无异常 console 错误', page.unexpectedConsole().length === 0, page.unexpectedConsole().join(' | '))
})