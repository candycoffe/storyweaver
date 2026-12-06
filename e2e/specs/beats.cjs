/**
 * 3.3 节拍卡：加 → 改状态 → 刷新仍在 → 删。
 *
 * 节拍卡只规划、不驱动生成，所以这里断言的是「作者的清单能存住、能改、能删」，
 * 而不是任何生成结果——它不进正文 prompt，也没有生成入口。
 */
'use strict'

const { runSpec, openPage } = require('../lib/harness.cjs')

/** 轮询到条件成立为止；界面上的请求是异步的，不能靠固定等待。 */
async function pollUntil(fn, predicate, timeout = 15000) {
  const deadline = Date.now() + timeout
  let last = null
  while (Date.now() < deadline) {
    last = await fn()
    if (predicate(last)) return last
    await new Promise((resolve) => setTimeout(resolve, 200))
  }
  return last
}

runSpec('beats', async ({ base, api, browser, checks }) => {
  const { check } = checks

  const project = await api.json('/projects', 'POST', {
    title: 'E2E 节拍卡',
    inspiration: '雨夜，两个旧识在钟楼下面重逢。',
  })
  if (project.status !== 201) throw new Error(`建项目失败 ${JSON.stringify(project)}`)
  const projectId = project.body.id

  const node = await api.json(`/projects/${projectId}/nodes`, 'POST', {
    title: '第一章',
    summary: '重逢',
    core: '旧识对质',
    content: '雨从钟楼落下。',
    writing_mode: 'human',
  })
  if (node.status !== 201) throw new Error(`建节点失败 ${JSON.stringify(node)}`)
  const nodeId = node.body.id

  const { page, failedRequests, unexpectedConsole } = await openPage(browser)
  const ui = page

  const beats = async () =>
    (await api(`/projects/${projectId}/nodes/${nodeId}/beats`)).body || { items: [], total: 0 }

  /** 打开树页并选中节点，等详情面板的正文框出现。 */
  async function openNodeDetail() {
    await ui.goto(`${base}/projects/${projectId}/tree`, { waitUntil: 'networkidle' })
    const flowNode = ui.locator('.react-flow__node').first()
    await flowNode.waitFor({ timeout: 20000 })
    await flowNode.click()
    await ui.locator('#node-content').waitFor({ timeout: 20000 })
  }

  await openNodeDetail()

  check('节点详情里有节拍卡区块', await ui.getByText('节拍卡', { exact: true }).isVisible())
  check('初始显示空态', await ui.getByText('还没有节拍卡').isVisible())

  await ui.getByPlaceholder('这一段要发生什么').fill('钟楼下的对质')
  await ui.getByRole('button', { name: '添加' }).click()
  await ui.getByText('钟楼下的对质').waitFor({ timeout: 15000 })

  const listed = await beats()
  check('接口里有一张卡', listed.total === 1, `total=${listed.total}`)
  check('卡挂在当前节点上', listed.items[0].node_id === nodeId)
  check('默认状态是计划', listed.items[0].status === 'planned')
  check('默认来源是作者', listed.items[0].source === 'human')
  check('界面显示这张卡', await ui.getByText('钟楼下的对质').isVisible())

  await ui.getByLabel('钟楼下的对质 的状态').selectOption('done')
  const updated = await pollUntil(
    () => beats(),
    (body) => body.items[0] && body.items[0].status === 'done',
  )
  check('改状态后接口是已写', updated.items[0] && updated.items[0].status === 'done')

  await openNodeDetail()
  check('刷新后卡还在', await ui.getByText('钟楼下的对质').waitFor({ timeout: 20000 }).then(() => true))

  await ui.getByRole('button', { name: '删除节拍卡 钟楼下的对质' }).click()
  const emptied = await pollUntil(() => beats(), (body) => body.total === 0)
  check('删除后接口清空', emptied.total === 0, `total=${emptied.total}`)
  // 列表是查询驱动的：接口清空后界面要等一次失效重取，这里等它而不是假设同步。
  const backToEmpty = await ui
    .getByText('还没有节拍卡')
    .waitFor({ timeout: 15000 })
    .then(() => true, () => false)
  check('删除后回到空态', backToEmpty)

  check('非预期 console 错误为 0', unexpectedConsole().length === 0, unexpectedConsole().join(' | '))
  check('失败请求为 0', failedRequests.length === 0, failedRequests.join(' | '))
})
