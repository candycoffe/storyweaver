/**
 * 3.11 外部稿件导入：预览不落库 → 改标题/取消勾选 → 应用 → 树里按顺序读到。
 *
 * 关键不变量：预览阶段一个节点都不写；应用后才出现章节链，且活动路径切到新链末端。
 */
'use strict'

const { runSpec, openPage } = require('../lib/harness.cjs')
const fs = require('node:fs')
const os = require('node:os')
const path = require('node:path')

runSpec('text-import', async ({ base, api, browser, checks }) => {
  const { check } = checks

  const project = await api.json('/projects', 'POST', { title: 'E2E 导入' })
  if (project.status !== 201) throw new Error(`建项目失败 ${JSON.stringify(project)}`)
  const projectId = project.body.id

  const root = await api.json(`/projects/${projectId}/nodes`, 'POST', {
    title: '序章',
    summary: '起点',
    core: '起点',
    content: '起点正文',
  })
  if (root.status !== 201) throw new Error(`建根失败 ${JSON.stringify(root)}`)

  const nodeCount = async () => (await api(`/projects/${projectId}/tree`)).body.nodes.length
  const before = await nodeCount()

  const { page, failedRequests, unexpectedConsole } = await openPage(browser)
  const ui = page
  await ui.goto(`${base}/projects/${projectId}/export`, { waitUntil: 'networkidle' })
  await ui.getByText('导入外部稿件（TXT / Markdown）').waitFor({ timeout: 20000 })

  // 造一个两章的 Markdown 文件（+ 一章用来取消勾选）
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'sw-import-'))
  const filePath = path.join(dir, 'draft.md')
  fs.writeFileSync(
    filePath,
    ['# 第一章 雨夜', '雨下了一夜。', '', '# 第二章 旧照片', '照片从口袋里掉出来。', '', '# 第三章 不要', '这一章不导入。'].join('\n'),
    'utf8',
  )

  await ui.getByLabel('选择稿件文件').setInputFiles(filePath)
  await ui.getByText(/共 3 章/).waitFor({ timeout: 20000 })
  check('预览列出 3 章', (await ui.getByRole('checkbox', { name: /导入第 \d+ 章/ }).count()) === 3)
  check('切章方式写清楚了', (await ui.getByText(/切章方式：Markdown 标题/).count()) >= 1)
  check('预览阶段不落库', (await nodeCount()) === before, `nodes=${await nodeCount()}`)

  // 改第一章标题，并取消第三章
  await ui.getByLabel('第 1 章标题').fill('第一章 雨夜（导入）')
  await ui.getByLabel('导入第 3 章').uncheck()
  check('按钮显示所选章数', await ui.getByRole('button', { name: '导入所选（2）' }).isVisible())

  await ui.getByRole('button', { name: '导入所选（2）' }).click()
  await ui.getByText(/已导入 2 章/).waitFor({ timeout: 30000 })
  check(
    '导入后提示未写版本与台账',
    (await ui.getByText(/没有写历史版本，也没有纳入台账/).count()) >= 1,
  )
  check(
    '导入后停在「要不要纳入台账」',
    (await ui.getByRole('button', { name: /现在纳入台账/ }).count()) === 1,
  )

  const tree = await api(`/projects/${projectId}/tree`)
  const titles = tree.body.nodes.map((item) => item.title)
  check('树里有改过标题的第一章', titles.includes('第一章 雨夜（导入）'), titles.join('|'))
  check('第二章也在', titles.includes('第二章 旧照片'))
  check('取消勾选的第三章没进来', !titles.includes('第三章 不要'), titles.join('|'))
  check('节点数 +2', tree.body.nodes.length === before + 2, `nodes=${tree.body.nodes.length}`)

  const first = tree.body.nodes.find((item) => item.title === '第一章 雨夜（导入）')
  const second = tree.body.nodes.find((item) => item.title === '第二章 旧照片')
  check('第一章挂在根下', first && first.parent_id === root.body.id)
  check('第二章挂第一章下', second && second.parent_id === first.id)
  check(
    '活动路径切到新链末端',
    tree.body.active_path[tree.body.active_path.length - 1] === second.id,
    tree.body.active_path.join(','),
  )

  // --- §3.11 最后一块：把导入的章节纳入台账 --------------------------------
  await ui.getByRole('button', { name: /现在纳入台账/ }).click()
  await ui.getByText(/已排入 2 章/).waitFor({ timeout: 30000 })
  check('排队后给出章数与调用数', true)

  const ledger = await api('/projects/' + projectId + '/ledger')
  check(
    '台账里出现导入章节的提取结果',
    ledger.status === 200 && JSON.stringify(ledger.body).includes('假模型提取'),
    String(ledger.status),
  )

  // 空文件给明确错误
  const emptyPath = path.join(dir, 'empty.txt')
  fs.writeFileSync(emptyPath, '   \n\n  ', 'utf8')
  await ui.getByLabel('选择稿件文件').setInputFiles(emptyPath)
  await ui.getByText(/文件是空的/).waitFor({ timeout: 15000 })
  check('空文件报错', true)

  check('非预期 console 错误为 0', unexpectedConsole().length === 0, unexpectedConsole().join(' | '))
  check('失败请求为 0', failedRequests.length === 0, failedRequests.join(' | '))

  fs.rmSync(dir, { recursive: true, force: true })
})
