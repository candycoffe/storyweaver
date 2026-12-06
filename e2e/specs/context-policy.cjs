/**
 * C1：作者排除的来源必须真的不进 prompt。
 *
 * 这条验的是「控制面与执行面一致」——界面勾掉「前几章全文」之后，
 * 清单里是「作者排除」，接口里的块也是 dropped，而不是只灰了个按钮。
 */
'use strict'

const { runSpec, openPage } = require('../lib/harness.cjs')

runSpec('context-policy', async ({ base, api, browser, checks }) => {
  const { check } = checks

  const project = await api.json('/projects', 'POST', { title: '上下文策略 E2E' })
  if (project.status !== 201) throw new Error('建项目失败 ' + JSON.stringify(project))
  const projectId = project.body.id

  let parentId = null
  let nodeId = null
  for (let index = 1; index <= 5; index += 1) {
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
  await ui.goto(base + '/projects/' + projectId + '/tree', { waitUntil: 'networkidle' })
  const flowNode = ui.locator('.react-flow__node').last()
  await flowNode.waitFor({ timeout: 20000 })

  await ui.getByRole('button', { name: '打开创作 Agent' }).click()
  const goalInput = ui.getByPlaceholder(/例如：按当前大纲续写第一章/)
  await goalInput.waitFor({ timeout: 15000 })

  // 展开「本次读取范围」，勾掉「前几章全文」。
  await ui.getByText('本次读取范围').click()
  await ui.getByRole('button', { name: '排除 前几章全文' }).click()
  // aria-label 固定写成「排除 X」（给读屏与测试一个稳定名字），
  // 状态变化体现在可见文案上，所以这里按文本断言。
  check(
    '排除按钮变成已排除',
    (await ui.getByText('已排除 前几章全文').count()) === 1,
  )

  await goalInput.fill('续写第五章')
  await ui.getByRole('button', { name: '开始任务' }).click()
  await ui.getByText('已完成', { exact: true }).first().waitFor({ timeout: 60000 })
  check('任务完成', true)

  // --- 清单：标记为作者排除 ---
  await ui.getByRole('button', { name: /上下文检查/ }).click()
  await ui.getByText('作者排除').first().waitFor({ timeout: 20000 })
  check('清单里标成作者排除', true)

  // --- 接口：块确实被丢，正文不在提示里 ---
  const conversations = await api('/projects/' + projectId + '/agent/conversations')
  const conversationId = conversations.body.items[0].id
  const detail = await api(
    '/projects/' + projectId + '/agent/conversations/' + conversationId,
  )
  const runId = detail.body.runs[detail.body.runs.length - 1].id
  const context = await api('/projects/' + projectId + '/agent/runs/' + runId + '/context')
  const blocks = context.body.items[0].blocks
  const adjacent = blocks.find((block) => block.id === 'adjacent_chapters')
  check('接口里相邻章节块被排除', Boolean(adjacent) && adjacent.dropped === true)
  check(
    '排除原因是作者排除',
    Boolean(adjacent) && adjacent.reason === 'excluded_by_author',
    adjacent ? String(adjacent.reason) : 'missing',
  )

  check('非预期 console 错误为 0', unexpectedConsole().length === 0, unexpectedConsole().join(' | '))
  check('失败请求为 0', failedRequests.length === 0, failedRequests.join(' | '))
})
