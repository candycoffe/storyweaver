/**
 * C2 章节摘要：故事线的状态徽标 + 节点详情的生成入口。
 *
 * 三个状态各验一次：未生成 → 可用 → 正文变了变「已过期」。
 */
'use strict'

const { runSpec, openPage } = require('../lib/harness.cjs')

runSpec('summary', async ({ base, api, browser, checks }) => {
  const { check } = checks

  const project = await api.json('/projects', 'POST', { title: 'E2E 摘要' })
  if (project.status !== 201) throw new Error(`建项目失败 ${JSON.stringify(project)}`)
  const projectId = project.body.id

  const body = '雨从钟楼落下。'.repeat(40)
  const node = await api.json(`/projects/${projectId}/nodes`, 'POST', {
    title: '第一章',
    summary: '开端',
    core: '推进',
    content: body,
  })
  if (node.status !== 201) throw new Error(`建节点失败 ${JSON.stringify(node)}`)
  const nodeId = node.body.id

  const summary = async () => (await api(`/nodes/${nodeId}/summary`)).body

  const { page, failedRequests, unexpectedConsole } = await openPage(browser)
  const ui = page

  // --- 故事线：未生成 ---
  await ui.goto(`${base}/projects/${projectId}/storyline`, { waitUntil: 'networkidle' })
  await ui.getByText('当前分支').waitFor({ timeout: 20000 })
  check('未生成时显示徽标', (await ui.getByText('未生成摘要').count()) >= 1)

  // --- 节点详情里生成 ---
  await ui.goto(`${base}/projects/${projectId}/tree`, { waitUntil: 'networkidle' })
  const flowNode = ui.locator('.react-flow__node').first()
  await flowNode.waitFor({ timeout: 20000 })
  await flowNode.click()
  await ui.locator('#node-content').waitFor({ timeout: 20000 })
  await ui.getByText('章节摘要').first().waitFor({ timeout: 15000 })
  check('节点详情里有摘要区', await ui.getByText('未生成', { exact: true }).first().isVisible())

  await ui.getByRole('button', { name: '生成摘要' }).click()
  await ui.getByText(/假摘要/).waitFor({ timeout: 30000 })
  check('生成后显示摘要正文', (await ui.getByText(/假摘要/).count()) >= 1)
  check('生成后徽标变可用', (await ui.getByText('可用', { exact: true }).count()) >= 1)

  const generated = await summary()
  check('接口里有摘要', Boolean(generated) && generated.status === 'active')

  // 再点一次：同正文复用，不调模型
  await ui.getByRole('button', { name: '重新生成' }).click()
  await ui.getByText('正文没变，复用了已有摘要。').waitFor({ timeout: 20000 })
  check('同正文复用提示', true)

  // --- 故事线：可用 ---
  await ui.goto(`${base}/projects/${projectId}/storyline`, { waitUntil: 'networkidle' })
  await ui.getByText('当前分支').waitFor({ timeout: 20000 })
  check('故事线显示「摘要」徽标', (await ui.getByText('摘要', { exact: true }).count()) >= 1)
  check('故事线显示摘要正文', (await ui.getByText(/假摘要/).count()) >= 1)

  // --- 改正文 → 故事线显示已过期 ---
  const patched = await api.json(`/nodes/${nodeId}`, 'PATCH', {
    content: body + '又补了一句。',
  })
  if (patched.status !== 200) throw new Error(`改正文失败 ${JSON.stringify(patched)}`)

  await ui.reload({ waitUntil: 'networkidle' })
  await ui.getByText('当前分支').waitFor({ timeout: 20000 })
  check('正文变后显示已过期', (await ui.getByText('摘要已过期').count()) >= 1)

  const stale = await summary()
  check('接口里也是 stale', Boolean(stale) && stale.status === 'stale')

  // --- 检索带摘要 ---
  const searched = await api('/nodes/' + nodeId + '/summary')
  check('摘要接口仍可读（含 stale）', searched.status === 200)

  check('非预期 console 错误为 0', unexpectedConsole().length === 0, unexpectedConsole().join(' | '))
  check('失败请求为 0', failedRequests.length === 0, failedRequests.join(' | '))
})
