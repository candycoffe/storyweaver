/**
 * §3.9 收尾：待确认的 Agent 提案在节点详情里可见、可直接应用。
 *
 * 为什么单独一条 spec：提案过去只在 Agent 面板里够得着，作者在写的那一页
 * 看不到它。这条验的就是「回到写东西的地方，提案还在不在、能不能应用」。
 */
'use strict'

const { runSpec, openPage } = require('../lib/harness.cjs')

const CONTENT = '雨从钟楼落下。他站在门口很久。'

runSpec('node-proposals', async ({ base, api, browser, checks }) => {
  const { check } = checks

  const project = await api.json('/projects', 'POST', { title: '节点提案 E2E' })
  if (project.status !== 201) throw new Error('建项目失败 ' + JSON.stringify(project))
  const projectId = project.body.id

  const node = await api.json('/projects/' + projectId + '/nodes', 'POST', {
    title: '第一章',
    summary: '开端',
    core: '推进',
    content: CONTENT,
  })
  if (node.status !== 201) throw new Error('建节点失败 ' + JSON.stringify(node))
  const nodeId = node.body.id

  // 造一个真实的 Agent 任务（fake provider 内联执行），拿到一份待确认提案。
  const conversation = await api.json(
    '/projects/' + projectId + '/agent/conversations',
    'POST',
    { title: '提案对话' },
  )
  const turn = await api.json(
    '/projects/' + projectId + '/agent/conversations/' + conversation.body.id + '/turns',
    'POST',
    { goal: '续写第一章', node_id: nodeId },
  )
  check('Agent 任务已启动', turn.status === 202, String(turn.status))

  const proposals = await api(
    '/projects/' + projectId + '/agent/proposals?status=proposed&node_id=' + nodeId,
  )
  check('接口里有待确认提案', proposals.body.items.length === 1, String(proposals.body.items.length))
  check('提案依据有效', proposals.body.items[0].stale === false)

  const { page, failedRequests, unexpectedConsole } = await openPage(browser)
  const ui = page
  await ui.goto(base + '/projects/' + projectId + '/tree', { waitUntil: 'networkidle' })

  const flowNode = ui.locator('.react-flow__node').first()
  await flowNode.waitFor({ timeout: 20000 })
  await flowNode.click()
  await ui.locator('#node-content').waitFor({ timeout: 20000 })

  const card = ui.getByText(/待确认提案（1）/).first()
  await card.waitFor({ timeout: 20000 })
  check('节点详情显示待确认提案', true)
  check(
    '没有误标「依据已变化」',
    (await ui.getByText('依据已变化').count()) === 0,
  )

  // --- 直接在节点详情里应用 -------------------------------------------------
  // 先把 apply 的 HTTP 响应抓住：失败时日志里要能看到状态码与响应体，
  // 否则只能看到「卡片消失了但正文没变」，猜不出是过期还是别的 409。
  const beforeApply = await api(
    `/projects/${projectId}/agent/proposals?status=all&node_id=${nodeId}`,
  )
  const applyResponsePromise = ui.waitForResponse(
    (response) => response.url().includes(':apply') && response.request().method() === 'POST',
    { timeout: 20000 },
  )
  await ui.getByRole('button', { name: '确认并保存' }).click()
  let applyResponse
  try {
    applyResponse = await applyResponsePromise
  } catch (error) {
    throw new Error(
      '没有发出 apply 请求；应用前提案=' +
        JSON.stringify(beforeApply.body && beforeApply.body.items) +
        '；' +
        error.message,
    )
  }
  const applyBody = await applyResponse.text()
  console.log('APPLY_BODY ' + applyBody.slice(0, 300))
  if (applyResponse.status() !== 200) {
    throw new Error('apply 返回 HTTP ' + applyResponse.status() + '：' + applyBody)
  }
  await ui
    .getByText(/待确认提案（1）/)
    .first()
    .waitFor({ state: 'hidden', timeout: 20000 })
  check('应用后提案从详情里消失', true)

  const tree = await api('/projects/' + projectId + '/tree')
  const applied = tree.body.nodes.find((item) => item.id === nodeId)
  console.log(
    'TREE_AFTER ' +
      JSON.stringify({
        nodeId,
        nodes: tree.body.nodes.length,
        content: String(applied && applied.content).slice(0, 40),
      }),
  )
  const wrote = Boolean(applied) && /假模型/.test(String(applied && applied.content))
  if (!wrote) {
    const after = await api(
      `/projects/${projectId}/agent/proposals?status=all&node_id=${nodeId}`,
    )
    const fakeNodes = tree.body.nodes.filter((item) =>
      /假模型/.test(String(item.content || '')),
    )
    throw new Error(
      'apply 后正文未变；提案=' +
        JSON.stringify(
          (after.body.items || []).map((item) => ({
            id: item.id,
            target: item.target_id,
            status: item.status,
            payload: String(JSON.stringify(item.payload)).slice(0, 200),
          })),
        ) +
        '；含假模型的节点=' +
        JSON.stringify(fakeNodes.map((item) => ({ id: item.id, title: item.title }))) +
        '；目标节点正文=' +
        String(applied && applied.content).slice(0, 60),
    )
  }
  check('正文已写入提案内容', wrote)

  // 提案列表先失效、树数据后到：编辑器更新是异步的，直接读值会偶发拿到旧文本。
  // 这里等「编辑器里真的出现新正文」，再断言——否则测的是竞态，不是功能。
  await ui.waitForFunction(
    () => {
      const el = document.querySelector('#node-content')
      return el instanceof HTMLTextAreaElement && /假模型/.test(el.value)
    },
    undefined,
    { timeout: 20000 },
  )
  const editorValue = await ui.locator('#node-content').inputValue()
  check('编辑器拿到新正文', /假模型/.test(editorValue), editorValue.slice(0, 24))

  check('非预期 console 错误为 0', unexpectedConsole().length === 0, unexpectedConsole().join(' | '))
  check('失败请求为 0', failedRequests.length === 0, failedRequests.join(' | '))
})
