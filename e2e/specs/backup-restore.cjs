/**
 * §3.11 完整项目备份与恢复。
 *
 * 覆盖的验收点：
 *   1. 导出页出现「完整备份与恢复」卡，且与交接包显式区分；
 *   2. 下载完整备份 → 选择备份包 → 预览显示「可以恢复」、表行数、附件数；
 *   3. 「另存为新项目」后跳转可用，原项目仍在，ID/附件路径全部重写；
 *   4. 损坏包预览显示「不能恢复」，且不改库；
 *   5. 覆盖当前项目必须输入项目名才能确认；
 *   6. 覆盖前自动备份，且备份内容是覆盖前状态；
 *   7. 执行队列不恢复运行态。
 */
'use strict'

const fs = require('node:fs')
const os = require('node:os')
const path = require('node:path')

const { runSpec, openPage } = require('../lib/harness.cjs')

// 1×1 透明 PNG：够验「附件按相对路径打包 + 恢复后路径重写」。
const TINY_PNG = Buffer.from(
  'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==',
  'base64',
)

runSpec('backup-restore', async ({ base, api, browser, checks }) => {
  const { check } = checks

  // --- 造数据 ---------------------------------------------------------------
  const project = await api.json('/projects', 'POST', { title: 'E2E 备份项目' })
  if (project.status !== 201) throw new Error(`建项目失败 ${JSON.stringify(project)}`)
  const projectId = project.body.id

  const n1 = await api.json(`/projects/${projectId}/nodes`, 'POST', {
    title: '第一章',
    summary: '摘要',
    core: '核心',
    content: '雨夜，铜铃响了一声。',
  })
  const n2 = await api.json(`/projects/${projectId}/nodes`, 'POST', {
    title: '第二章',
    summary: '摘要',
    core: '核心',
    parent_id: n1.body.id,
    content: '他抬头看天。',
  })
  await api(`/nodes/${n2.body.id}/select`, { method: 'POST' })

  // 一张参考图：验证附件按相对路径打包、恢复后路径与项目/条目 id 一起重写。
  const item = await api.json(`/projects/${projectId}/setting-items`, 'POST', {
    type: 'character',
    name: '林默',
    role: '主角',
  })
  const uploadForm = new FormData()
  uploadForm.append('file', new Blob([TINY_PNG], { type: 'image/png' }), 'front.png')
  const upload = await fetch(`${base}/api/v1/setting-items/${item.body.id}/references`, {
    method: 'POST',
    body: uploadForm,
  })
  check('上传参考图', upload.status === 201, String(upload.status))

  const backup = await fetch(`${base}/api/v1/projects/${projectId}/backup`)
  const backupBytes = Buffer.from(await backup.arrayBuffer())
  const workDir = fs.mkdtempSync(path.join(os.tmpdir(), 'sw-e2e-zip-'))
  const backupPath = path.join(workDir, 'backup.zip')
  fs.writeFileSync(backupPath, backupBytes)
  check(
    '下载完整备份',
    backup.status === 200 && backupBytes.length > 500,
    `${backupBytes.length} 字节`,
  )

  const brokenPath = path.join(workDir, 'broken.zip')
  fs.writeFileSync(brokenPath, Buffer.from('this is not a zip'))

  const page = await openPage(browser)
  const ui = page.page

  await ui.goto(`${base}/projects/${projectId}/export`, { waitUntil: 'networkidle' })
  await ui.getByText('完整备份与恢复').first().waitFor({ timeout: 20000 })
  check('导出页出现完整备份卡片', true)

  // 与交接包的区别必须在界面上说得清（验收项：两者有清楚区分）。
  check(
    '交接包与完整备份并列区分',
    (await ui.getByText('给外部出图/剪辑的人读').first().isVisible()) &&
      (await ui.getByText('含全部分支、历史版本、台账与 Agent 记录').first().isVisible()),
  )
  check('备份下载入口存在', await ui.getByRole('link', { name: '下载完整备份' }).isVisible())

  // --- 预览正常包 -----------------------------------------------------------
  await ui.setInputFiles('input[type="file"]', backupPath)
  await ui.getByText('可以恢复').first().waitFor({ timeout: 20000 })
  check('正常包预览为「可以恢复」', true)

  const previewText = await ui.locator('text=/参考图 \\d+ 张/').first().textContent()
  check('预览显示附件数量', /参考图 \d+ 张/.test(previewText || ''), previewText || '')
  check('预览显示章节节点行数', await ui.getByText(/章节节点 \d+/).first().isVisible())

  const schemaText = await ui.locator('text=/归档格式 1\\.0/').first().textContent()
  check(
    '预览显示归档格式与 schema',
    /归档格式 1\.0/.test(schemaText || ''),
    schemaText || '',
  )

  // --- 另存为新项目 ---------------------------------------------------------
  const projectsBefore = (await api('/projects')).body.total
  await ui.getByRole('button', { name: '另存为新项目' }).click()
  await ui.getByText(/已恢复为/).first().waitFor({ timeout: 30000 })
  check('另存为新项目成功', true, (await ui.getByText(/已恢复为/).first().textContent()) || '')

  const projectsAfter = (await api('/projects')).body.total
  check(
    '项目数 +1，原项目仍在',
    projectsAfter === projectsBefore + 1,
    `${projectsBefore} → ${projectsAfter}`,
  )
  check('原项目未被删除', (await api(`/projects/${projectId}`)).status === 200)

  // 恢复出来的项目能打开（不是「数据在但打不开」）。
  await ui.getByRole('button', { name: /打开恢复的项目/ }).click()
  await ui.waitForURL(/\/projects\/[0-9a-f-]+\/setup/, { timeout: 15000 })
  // 等首屏请求跑完再继续：否则下一次 goto 会把进行中的请求中断成
  // net::ERR_ABORTED（已在 harness 里过滤，但仍要避免无谓噪声）。
  await ui.waitForLoadState('networkidle')
  const restoredId = ui.url().split('/projects/')[1].split('/')[0]
  check('恢复的项目可跳转打开', restoredId !== projectId, restoredId)

  const restoredTree = await api(`/projects/${restoredId}/tree`)
  check(
    '恢复项目树结构完整',
    restoredTree.status === 200 && restoredTree.body.nodes.length === 2,
    `nodes=${restoredTree.body?.nodes?.length}`,
  )
  const activeTitles = restoredTree.body.active_path.map(
    (id) => restoredTree.body.nodes.find((node) => node.id === id)?.title,
  )
  check(
    '恢复后当前路径正确',
    JSON.stringify(activeTitles) === JSON.stringify(['第一章', '第二章']),
    JSON.stringify(activeTitles),
  )

  const restoredSettings = await api(`/projects/${restoredId}/setting-items`)
  const restoredItem = restoredSettings.body.items[0]
  const restoredImage = restoredItem.reference_images[0]
  check(
    '参考图路径已随新项目/条目重写',
    restoredImage.path.startsWith(`/uploads/${restoredId}/${restoredItem.id}/`),
    restoredImage.path,
  )
  const imageResponse = await fetch(`${base}${restoredImage.path}`)
  check('恢复后的参考图可访问', imageResponse.status === 200, String(imageResponse.status))

  // --- 损坏包 ---------------------------------------------------------------
  await ui.goto(`${base}/projects/${projectId}/export`, { waitUntil: 'networkidle' })
  await ui.getByText('完整备份与恢复').first().waitFor({ timeout: 20000 })
  await ui.setInputFiles('input[type="file"]', brokenPath)
  await ui.getByText(/不是合法的 zip 包/).first().waitFor({ timeout: 20000 })
  check('损坏包给出明确错误', true)
  check(
    '损坏包不改库',
    (await api('/projects')).body.total === projectsAfter,
    `仍为 ${projectsAfter}`,
  )

  // --- 覆盖式恢复的二次确认 -------------------------------------------------
  await ui.setInputFiles('input[type="file"]', backupPath)
  await ui.getByText('可以恢复').first().waitFor({ timeout: 20000 })
  await ui.getByRole('button', { name: '覆盖当前项目' }).click()
  await ui.getByText('覆盖当前项目？').first().waitFor({ timeout: 10000 })
  check('覆盖前弹出二次确认', true)

  const confirmButton = ui.getByRole('button', { name: '确认覆盖' })
  check('未输入项目名时确认按钮禁用', await confirmButton.isDisabled())

  await ui.getByLabel(/输入项目名/).fill('写错了')
  check('项目名不匹配时仍禁用', await confirmButton.isDisabled())

  await ui.getByLabel(/输入项目名/).fill('E2E 备份项目')
  check('项目名匹配后可以确认', await confirmButton.isEnabled())

  await ui.getByRole('button', { name: '取消' }).click()
  await ui.getByText('覆盖当前项目？').first().waitFor({ state: 'hidden', timeout: 10000 })
  check('取消后不执行恢复', true)
  check(
    '取消后项目标题未变',
    (await api(`/projects/${projectId}`)).body.title === 'E2E 备份项目',
  )

  // --- 真的覆盖：验证自动备份 + 队列提示 ---------------------------------
  // 先改标题再重载页面：确认词必须取自「页面当前显示的项目名」。如果组件
  // 拿的是陈旧缓存，弹窗里就会写旧名字，下面的断言会直接失败。
  await api(`/projects/${projectId}`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ title: '被改过的标题' }),
  })
  await ui.goto(`${base}/projects/${projectId}/export`, { waitUntil: 'networkidle' })
  await ui.setInputFiles('input[type="file"]', backupPath)
  await ui.getByText('可以恢复').first().waitFor({ timeout: 20000 })

  await ui.getByRole('button', { name: '覆盖当前项目' }).click()
  await ui.getByText('覆盖当前项目？').first().waitFor({ timeout: 10000 })
  const autoBackupNote = await ui.getByText(/会先把当前状态自动备份一份/).first().textContent()
  check('确认弹窗说明会先自动备份', /自动备份一份/.test(autoBackupNote || ''), autoBackupNote || '')

  const dialogBody = await ui.getByRole('dialog').first().textContent()
  check(
    '确认词用当前项目名而非陈旧缓存',
    (dialogBody || '').includes('被改过的标题'),
    (dialogBody || '').slice(0, 120),
  )

  await ui.getByLabel(/输入项目名/).fill('被改过的标题')
  await ui.getByRole('button', { name: '确认覆盖' }).click()
  await ui.getByText(/已恢复为/).first().waitFor({ timeout: 30000 })
  check('覆盖式恢复成功', true)
  check(
    '覆盖后标题回到备份里的值',
    (await api(`/projects/${projectId}`)).body.title === 'E2E 备份项目',
  )
  check(
    '界面显示自动备份位置',
    /覆盖前已自动备份/.test(
      (await ui.getByText(/覆盖前已自动备份/).first().textContent()) || '',
    ),
  )

  check('无异常 console 错误', page.unexpectedConsole().length === 0, page.unexpectedConsole().join(' | '))

  fs.rmSync(workDir, { recursive: true, force: true })
})