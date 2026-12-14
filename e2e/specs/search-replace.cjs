/**
 * §3.7 全文搜索与安全替换。
 *
 * 验的是「替换会不会悄悄改错东西」：
 *   1. 中文专名能搜到，结果带章节与片段；
 *   2. 替换必须先预览，预览阶段不写库；
 *   3. 应用后按节点逐条保存，留下可撤销的批次；
 *   4. 撤销通过共享保存服务再写一版，不删历史。
 */
'use strict'

const { runSpec, openPage } = require('../lib/harness.cjs')

const CH1 = '雨夜，铜铃响了一声。\n她抬头，铜铃又响了。'
const CH2 = '信里提到铜铃。\n他把铜铃收进抽屉。'

runSpec('search-replace', async ({ base, api, browser, checks }) => {
  const { check } = checks

  const project = await api.json('/projects', 'POST', { title: 'E2E 搜索替换' })
  check('创建项目', project.status === 201, String(project.status))
  const projectId = project.body.id

  const ch1 = await api.json(`/projects/${projectId}/nodes`, 'POST', {
    title: '第一章 铜铃',
    summary: '开场',
    core: '建立',
    parent_id: null,
    content: CH1,
  })
  const ch2 = await api.json(`/projects/${projectId}/nodes`, 'POST', {
    title: '第二章 旧信',
    summary: '推进',
    core: '转折',
    parent_id: ch1.body.id,
    content: CH2,
  })
  check('建两章正文', ch1.status === 201 && ch2.status === 201)
  await api(`/nodes/${ch1.body.id}/select`, { method: 'POST' })
  await api(`/nodes/${ch2.body.id}/select`, { method: 'POST' })

  const page = await openPage(browser)
  const ui = page.page

  // 正文从树接口读：没有 GET /nodes/{id}，正文只在树里。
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

  await ui.goto(`${base}/projects/${projectId}/search`, { waitUntil: 'networkidle' })
  check('搜索页可打开', await ui.getByText('全文搜索').first().isVisible())

  await ui.getByLabel('关键词').fill('铜铃')
  await ui.getByRole('button', { name: '搜索' }).click()
  const summary = ui.getByText(/共 \d+ 处/).first()
  await summary.waitFor({ timeout: 10000 })
  const summaryText = await summary.textContent()
  check('搜索出结果', Boolean(summaryText && !summaryText.includes('共 0 处')), summaryText || '')
  check('结果列出章节', await ui.getByText('第一章 铜铃').first().isVisible())

  check('原文字自动带入搜索关键词', await ui.getByLabel('要替换').inputValue() === '铜铃')
  await ui.getByLabel('要替换').fill('铜铃')
  await ui.getByLabel('替换为').fill('风铃')
  await ui.getByRole('button', { name: '预览' }).click()
  await ui.getByText(/共 \d+ 章、\d+ 处/).first().waitFor({ timeout: 10000 })
  check('预览显示章节数与处数', true, (await ui.getByText(/共 \d+ 章、\d+ 处/).first().textContent()) || '')
  check('预览显示差异', await ui.getByText('新增', { exact: false }).first().isVisible())
  check('差异带前后标签', await ui.getByText('替换前', { exact: false }).first().isVisible())

  const apply = ui.getByRole('button', { name: /应用替换/ })
  await ui.getByLabel('替换为').fill('门铃')
  check('改写目标文字后不能应用旧预览', await apply.count() === 0)
  await ui.getByLabel('替换为').fill('风铃')
  await ui.getByRole('button', { name: '预览' }).click()
  await apply.waitFor()
  await ui.getByLabel('范围', { exact: true }).selectOption('all')
  check('切换搜索范围后不能应用旧预览', await apply.count() === 0)
  await ui.getByLabel('范围', { exact: true }).selectOption('path')
  await ui.getByRole('button', { name: '预览' }).click()
  await apply.waitFor()
  await ui.getByLabel('关键词').fill('另一个关键词')
  check('新关键词提交前清除旧搜索结果与预览', await apply.count() === 0 && await summary.count() === 0)
  await ui.getByLabel('关键词').fill('铜铃')
  await ui.getByRole('button', { name: '搜索' }).click()
  await ui.getByRole('button', { name: '预览' }).click()
  await apply.waitFor()

  const beforeNode = await nodeContent(ch1.body.id)
  check('预览不写库', beforeNode.includes('铜铃'), beforeNode)

  await ui.getByRole('button', { name: /应用替换/ }).click()
  await ui.getByText(/已替换 \d+ 章/).first().waitFor({ timeout: 15000 })
  check('应用后提示成功', true)

  const afterNode = await nodeContent(ch1.body.id)
  check(
    '正文已替换',
    afterNode.includes('风铃') && !afterNode.includes('铜铃'),
    afterNode,
  )

  await ui.getByText('最近的替换').first().waitFor({ timeout: 10000 })
  check('列出替换批次', true)
  await ui.getByRole('button', { name: '撤销这批' }).first().click()
  await ui.getByText(/已撤销 \d+ 章/).first().waitFor({ timeout: 15000 })
  check('撤销后提示', true)

  const reverted = await nodeContent(ch1.body.id)
  check('正文已恢复', reverted.includes('铜铃'), reverted)

  const revisions = await api(`/nodes/${ch1.body.id}/revisions`)
  check(
    '撤销留下新版本而非删历史',
    revisions.body.revisions.length >= 2,
    `revisions=${revisions.body.revisions.length}`,
  )

  check('无异常 console 错误', page.unexpectedConsole().length === 0, page.unexpectedConsole().join(' | '))
  check('无非预期失败请求', page.failedRequests.length === 0, page.failedRequests.join(' | '))
})