/**
 * F1：正文生成的上下文策略。
 *
 * 之前策略只接到 Agent 草稿：正文生成调 build_content_context 没传 policy，
 * 清单里点「排除」也不会改 prompt。这条从界面走完整链路——
 * 生成 → 排除一块 → 按当前排除重新生成 → 请求体带 author_excludes、
 * 新清单里该块标「作者排除」。
 */
'use strict'

const { runSpec, openPage } = require('../lib/harness.cjs')

runSpec('content-policy-preview', async ({ base, api, browser, checks }) => {
  const { check } = checks

  const project = await api.json('/projects', 'POST', { title: '正文策略 E2E' })
  if (project.status !== 201) throw new Error('建项目失败 ' + JSON.stringify(project))
  const projectId = project.body.id

  let parentId = null
  let nodeId = null
  for (let index = 1; index <= 3; index += 1) {
    const node = await api.json('/projects/' + projectId + '/nodes', 'POST', {
      title: '第' + index + '章',
      summary: '事件' + index,
      core: '核心' + index,
      content: ('第' + index + '章正文标记。').repeat(30),
      parent_id: parentId,
    })
    if (node.status !== 201) throw new Error('建节点失败 ' + JSON.stringify(node))
    parentId = node.body.id
    nodeId = node.body.id
  }

  const { page, failedRequests, unexpectedConsole } = await openPage(browser)
  const ui = page

  await ui.goto(base + '/projects/' + projectId + '/manuscript?node=' + nodeId, {
    waitUntil: 'networkidle',
  })

  await ui.getByRole('button', { name: 'AI 重写本章' }).first().click()

  // 方向弹窗挂载后要等它的数据就绪：全量跑时机器负载高，按钮会短暂 disabled。
  const direct = ui.getByRole('button', { name: '直接起草' })
  await direct.waitFor({ state: 'visible', timeout: 60000 })
  await ui.waitForFunction(
    () => {
      const target = [...document.querySelectorAll('button')].find((button) =>
        (button.textContent || '').includes('直接起草'),
      )
      return Boolean(target) && !target.disabled
    },
    { timeout: 60000 },
  )
  await direct.click({ timeout: 60000 })
  await ui.getByText('AI 新稿（可编辑）').waitFor({ timeout: 60000 })
  check('生成出预览', true)

  // 展开上下文清单，找到「前几章全文」那一行。
  await ui.getByText('上下文清单', { exact: true }).click()
  const strategy = process.env.STORYWEAVER_CONTINUATION_STRATEGY || 'candidate'
  const label = strategy === 'candidate' ? '近期原文与节选' : '前 3 章全文'
  const adjacentRow = ui.locator('li', { hasText: label }).first()
  await adjacentRow.waitFor({ timeout: 20000 })
  check('清单中的近期章节标签符合策略', (await adjacentRow.innerText()).includes(label))

  await adjacentRow.getByRole('button', { name: '排除' }).click()
  check(
    '排除后提示下次生效',
    (await ui.getByText(/已排除 1 块/).count()) >= 1,
  )

  const [request] = await Promise.all([
    ui.waitForRequest(
      (candidate) =>
        candidate.url().includes('/content:generate') &&
        (candidate.postData() || '').includes('author_excludes'),
      { timeout: 60000 },
    ),
    ui.getByRole('button', { name: '按当前排除重新生成' }).click(),
  ])
  const body = request.postData() || ''
  check(
    '请求带上 author_excludes',
    body.includes('author_excludes') && body.includes('adjacent_chapters'),
    body.slice(0, 200),
  )
  check(
    '起草走的是流式端点',
    request.url().includes('content:generate:stream'),
    request.url(),
  )

  // 重新生成后由后端的 reason 接管，标成「作者排除」。
  await ui.getByText('作者排除').first().waitFor({ timeout: 60000 })
  check('新清单里标成作者排除', true)

  check(
    '非预期 console 错误为 0',
    unexpectedConsole().length === 0,
    unexpectedConsole().join(' | '),
  )
  check('失败请求为 0', failedRequests.length === 0, failedRequests.join(' | '))
})
