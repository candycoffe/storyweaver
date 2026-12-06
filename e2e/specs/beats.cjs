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
  await ui.getByPlaceholder('补充（可选）').fill('两人隔雨对望')
  await ui.getByRole('button', { name: '添加' }).click()
  await ui.getByText('钟楼下的对质').waitFor({ timeout: 15000 })

  const listed = await beats()
  check('接口里有一张卡', listed.total === 1, `total=${listed.total}`)
  check('卡挂在当前节点上', listed.items[0].node_id === nodeId)
  check('默认状态是计划', listed.items[0].status === 'planned')
  check('默认来源是作者', listed.items[0].source === 'human')
  check('补充一并存下', listed.items[0].detail === '两人隔雨对望', listed.items[0].detail)
  check('界面显示这张卡', await ui.getByText('钟楼下的对质').isVisible())
  check('界面显示补充', await ui.getByText('两人隔雨对望').isVisible())

  await ui.getByLabel('钟楼下的对质 的状态').selectOption('done')
  const updated = await pollUntil(
    () => beats(),
    (body) => body.items[0] && body.items[0].status === 'done',
  )
  check('改状态后接口是已写', updated.items[0] && updated.items[0].status === 'done')

  // 编辑：改标题与补充
  await ui.getByRole('button', { name: '编辑节拍卡 钟楼下的对质' }).click()
  await ui.getByLabel('节拍标题').fill('钟楼下的对峙')
  await ui.getByLabel('节拍补充').fill('雨越下越大')
  // 页面里还有节点详情的「保存修改」，这里要精确匹配节拍卡的「保存」。
  await ui.getByRole('button', { name: '保存', exact: true }).click()
  const edited = await pollUntil(
    () => beats(),
    (body) => body.items[0] && body.items[0].title === '钟楼下的对峙',
  )
  check('编辑后标题已更新', edited.items[0] && edited.items[0].title === '钟楼下的对峙')
  check('编辑后补充已更新', edited.items[0] && edited.items[0].detail === '雨越下越大')

  await openNodeDetail()
  check('刷新后卡还在', await ui.getByText('钟楼下的对峙').waitFor({ timeout: 20000 }).then(() => true))

  // 侧栏最窄 280px：节拍卡的标题要能读全、操作行要换行，不能撑出横向滚动
  await ui.evaluate(() => {
    window.localStorage.setItem(
      'storyweaver.tree.inspector',
      JSON.stringify({ width: 280, hidden: false, canvasHidden: false }),
    )
  })
  await openNodeDetail()
  check(
    '侧栏按 280px 生效',
    (await ui
      .getByRole('separator', { name: '调整右侧栏宽度' })
      .getAttribute('aria-valuenow')) === '280',
  )
  const overflow = await ui.evaluate(() => {
    const result = []
    for (const el of Array.from(document.querySelectorAll('*'))) {
      // 画布本来就比视口宽，不算溢出。
      if (el.closest('.react-flow')) continue
      if (el.scrollWidth <= el.clientWidth + 2) continue
      if (el.clientWidth === 0) continue
      result.push({
        tag: el.tagName,
        cls: el.className.toString().slice(0, 40),
        scroll: el.scrollWidth,
        client: el.clientWidth,
      })
      if (result.length >= 5) break
    }
    return result
  })
  check('窄侧栏没有横向溢出', overflow.length === 0, JSON.stringify(overflow))
  check(
    '窄侧栏下节拍卡标题完整',
    await ui.getByText('钟楼下的对峙', { exact: true }).isVisible(),
  )

  // 恢复默认宽度，后面的断言按常规布局跑。
  await ui.evaluate(() => {
    window.localStorage.setItem(
      'storyweaver.tree.inspector',
      JSON.stringify({ width: 360, hidden: false, canvasHidden: false }),
    )
  })
  await openNodeDetail()

  // 顺序：新建一张卡，再把它移到最前
  await ui.getByPlaceholder('这一段要发生什么').fill('第二张卡')
  await ui.getByRole('button', { name: '添加' }).click()
  await pollUntil(() => beats(), (body) => body.total === 2)
  await ui.getByRole('button', { name: '下移节拍卡 钟楼下的对峙' }).click()
  const reordered = await pollUntil(
    () => beats(),
    (body) => body.items[0] && body.items[0].title === '第二张卡',
  )
  check(
    '下移后顺序变了',
    reordered.items.map((item) => item.title).join('|') === '第二张卡|钟楼下的对峙',
    reordered.items.map((item) => item.title).join('|'),
  )
  check(
    '顺序归一化为 0..n-1',
    reordered.items.every((item, index) => item.order_index === index),
    reordered.items.map((item) => item.order_index).join(','),
  )
  // 等界面真的按新顺序重排完再断言按钮状态：接口顺序变了不代表 DOM 已更新，
  // 直接 isDisabled() 会读到重排前那一刻。
  const firstDisabled = await ui
    .waitForFunction(
      () => {
        const button = Array.from(document.querySelectorAll('button')).find((item) =>
          (item.getAttribute('aria-label') || '').includes('上移节拍卡 第二张卡'),
        )
        return button ? button.disabled : false
      },
      { timeout: 15000 },
    )
    .then(() => true, () => false)
  check('重排后首张卡的上移按钮禁用', firstDisabled)
  // 还原顺序，后面的删除与生成断言按原顺序跑
  await ui.getByRole('button', { name: '上移节拍卡 钟楼下的对峙' }).click()
  await pollUntil(() => beats(), (body) => body.items[0] && body.items[0].title === '钟楼下的对峙')
  await ui.getByRole('button', { name: '删除节拍卡 第二张卡' }).click()
  await pollUntil(() => beats(), (body) => body.total === 1)

  // 导出预览里要能看到节拍卡（方案 §3.3「支持导出」）
  const preview = await api(`/projects/${projectId}/export/preview`)
  check(
    '导出预览含节拍卡标题',
    String(preview.body || '').includes('钟楼下的对峙'),
    String(preview.body || '').slice(0, 120),
  )

  await ui.getByRole('button', { name: '删除节拍卡 钟楼下的对峙' }).click()
  const emptied = await pollUntil(() => beats(), (body) => body.total === 0)
  check('删除后接口清空', emptied.total === 0, `total=${emptied.total}`)
  // 列表是查询驱动的：接口清空后界面要等一次失效重取，这里等它而不是假设同步。
  const backToEmpty = await ui
    .getByText('还没有节拍卡')
    .waitFor({ timeout: 15000 })
    .then(() => true, () => false)
  check('删除后回到空态', backToEmpty)

  // AI 生成：先预览、再勾选、再落库（生成本身一条都不写库）
  await ui.getByRole('button', { name: 'AI 生成' }).click()
  const dialog = ui.locator('dialog[open]').first()
  await dialog.getByRole('button', { name: '生成节拍' }).click()
  const pickers = dialog.getByRole('checkbox', { name: /采用第/ })
  await pickers.first().waitFor({ timeout: 20000 })
  check('生成给出 4 条待选', (await pickers.count()) === 4)
  check('生成期间不落库', (await beats()).total === 0)

  await dialog.getByLabel('采用第 1 条').uncheck()
  check(
    '取消一条后按钮显示选中数',
    await dialog.getByRole('button', { name: '应用所选（3）' }).isVisible(),
  )
  await dialog.getByRole('button', { name: '应用所选（3）' }).click()
  const applied = await pollUntil(() => beats(), (body) => body.total === 3)
  check('应用后落库 3 张', applied.total === 3, `total=${applied.total}`)
  check(
    'AI 生成的卡来源是 ai',
    applied.items.every((item) => item.source === 'ai'),
    applied.items.map((item) => item.source).join(','),
  )

  check('非预期 console 错误为 0', unexpectedConsole().length === 0, unexpectedConsole().join(' | '))
  check('失败请求为 0', failedRequests.length === 0, failedRequests.join(' | '))
})
