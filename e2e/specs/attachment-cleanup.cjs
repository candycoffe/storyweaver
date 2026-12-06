/**
 * §9.3 附件治理：参考图删除入口 + 孤儿附件「先预览、再确认」清理。
 *
 * 要验的是三条容易只做一半的约束：
 *   1. 删一张图只删那一张——同卡另一张、磁盘上别的文件都不能动；
 *   2. 被镜头引用的图要二次确认，拒绝时什么都不改；
 *   3. 孤儿清理分两步：预览不删任何东西，确认后只删勾选的那几条。
 *
 * 磁盘上的事用 `fetch` 直接打 `/uploads/...` 看状态码：UI 上图片消失不代表
 * 文件没了，而「文件还在不在」正是这个功能的意义。
 */
'use strict'

const { runSpec, openPage } = require('../lib/harness.cjs')

const TINY_PNG = Buffer.from(
  'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8DwHwAFAAH/q842iQAAAABJRU5ErkJggg==',
  'base64',
)

async function uploadReference(base, itemId, name) {
  const form = new FormData()
  form.append('file', new Blob([TINY_PNG], { type: 'image/png' }), name)
  const response = await fetch(`${base}/api/v1/setting-items/${itemId}/references`, {
    method: 'POST',
    body: form,
  })
  return { status: response.status, body: await response.json() }
}

async function assetStatus(base, path) {
  const response = await fetch(`${base}${path}`)
  return response.status
}

runSpec('attachment-cleanup', async ({ base, api, browser, checks }) => {
  const { check } = checks

  const project = await api.json('/projects', 'POST', { title: '附件治理 E2E' })
  check('创建项目', project.status === 201, String(project.status))
  const projectId = project.body.id

  const item = await api.json(`/projects/${projectId}/setting-items`, 'POST', {
    type: 'character',
    name: '林默',
  })
  check('创建设定卡', item.status === 201, String(item.status))
  const itemId = item.body.id

  const a = await uploadReference(base, itemId, 'a.png')
  const b = await uploadReference(base, itemId, 'b.png')
  const c = await uploadReference(base, itemId, 'c.png')
  check(
    '上传三张参考图',
    a.status === 201 && b.status === 201 && c.status === 201,
    `${a.status}/${b.status}/${c.status}`,
  )
  const [refA, refB, refC] = c.body.reference_images
  check('三张图都有路径', refA.path && refB.path && refC.path, refC.path)

  // 把 c.png 从卡片上摘掉：数据库不再引用它，磁盘文件还在 → 它就是孤儿。
  const patch = await api.json(`/setting-items/${itemId}`, 'PATCH', {
    reference_images: [refA, refB],
  })
  check(
    '摘掉 c.png 后卡片只剩两张',
    patch.status === 200 && patch.body.reference_images.length === 2,
    `status=${patch.status} refs=${patch.body?.reference_images?.length}`,
  )
  check('摘掉后磁盘文件仍在（成为孤儿）', (await assetStatus(base, refC.path)) === 200)

  const page = await openPage(browser)
  const ui = page.page
  const dialogs = []
  let dismissInUse = false
  ui.on('dialog', async (dialog) => {
    const message = dialog.message()
    dialogs.push(message)
    if (dismissInUse && message.includes('继续删除会同时解除')) {
      await dialog.dismiss()
      return
    }
    await dialog.accept()
  })

  await ui.goto(`${base}/projects/${projectId}/bible`, { waitUntil: 'networkidle' })
  await ui.locator('img[alt="a.png"]').waitFor({ timeout: 20000 })
  check(
    '设定集页显示两张参考图',
    (await ui.locator('img[alt="a.png"]').count()) === 1 &&
      (await ui.locator('img[alt="b.png"]').count()) === 1,
  )
  check('已摘掉的 c.png 不显示', (await ui.locator('img[alt="c.png"]').count()) === 0)

  // --- 删一张没被引用的图 -------------------------------------------------
  await ui.getByRole('button', { name: '删除参考图 a.png' }).click()
  await ui.locator('img[alt="a.png"]').waitFor({ state: 'detached', timeout: 15000 })
  await ui.getByText('参考图已删除').first().waitFor({ timeout: 10000 })
  check('删除前有确认', dialogs.some((message) => message.includes('删除参考图「a.png」')))
  check('删除后界面只剩一张', (await ui.locator('img[alt="b.png"]').count()) === 1)
  check('a.png 磁盘文件已删', (await assetStatus(base, refA.path)) === 404)
  check('b.png 仍在磁盘上', (await assetStatus(base, refB.path)) === 200)
  const afterA = await api.json(`/projects/${projectId}/setting-items`)
  check(
    '数据库只剩一张引用',
    afterA.body.items[0].reference_images.length === 1,
    String(afterA.body.items[0].reference_images.length),
  )

  // --- 被镜头引用：拒绝时什么都不改 ---------------------------------------
  const shot = await api.json(`/projects/${projectId}/shots`, 'POST', { narration: '第一镜' })
  check('创建镜头', shot.status === 201, String(shot.status))
  const binding = await api.json(`/shots/${shot.body.id}/bindings`, 'POST', {
    setting_item_id: itemId,
    image: refB.path,
  })
  check(
    '镜头绑定 b.png',
    binding.status === 200 && binding.body.reference_bindings.length === 1,
    `status=${binding.status}`,
  )

  dismissInUse = true
  dialogs.length = 0
  const seenTwoDialogs = new Promise((resolve) => {
    const timer = setInterval(() => {
      if (dialogs.length >= 2) {
        clearInterval(timer)
        resolve(true)
      }
    }, 100)
    setTimeout(() => {
      clearInterval(timer)
      resolve(false)
    }, 15000)
  })
  await ui.getByRole('button', { name: '删除参考图 b.png' }).click()
  check('出现「被镜头引用」的二次确认', await seenTwoDialogs, dialogs.join(' | '))
  check(
    '二次确认写明会解除绑定',
    dialogs.some((message) => message.includes('1 个镜头引用')),
    dialogs.join(' | '),
  )
  check('拒绝后界面仍显示 b.png', (await ui.locator('img[alt="b.png"]').count()) === 1)
  const afterDecline = await api.json(`/projects/${projectId}/setting-items`)
  check(
    '拒绝后数据库引用未变',
    afterDecline.body.items[0].reference_images.length === 1,
    String(afterDecline.body.items[0].reference_images.length),
  )
  check('拒绝后磁盘文件仍在', (await assetStatus(base, refB.path)) === 200)
  const shotsAfterDecline = await api.json(`/projects/${projectId}/shots`)
  check(
    '拒绝后镜头绑定仍在',
    shotsAfterDecline.body.items[0].reference_bindings.length === 1,
    String(shotsAfterDecline.body.items[0].reference_bindings.length),
  )

  // --- 确认后连绑定一起解除 -----------------------------------------------
  dismissInUse = false
  dialogs.length = 0
  await ui.getByRole('button', { name: '删除参考图 b.png' }).click()
  await ui.locator('img[alt="b.png"]').waitFor({ state: 'detached', timeout: 15000 })
  await ui.getByText(/已解除 1 个镜头的绑定/).first().waitFor({ timeout: 10000 })
  check('确认后提示写明解除了几个镜头', true)
  const shotsAfter = await api.json(`/projects/${projectId}/shots`)
  check(
    '镜头绑定已解除',
    shotsAfter.body.items[0].reference_bindings.length === 0,
    String(shotsAfter.body.items[0].reference_bindings.length),
  )
  check('b.png 磁盘文件已删', (await assetStatus(base, refB.path)) === 404)

  // --- 孤儿附件：先预览、再确认 -------------------------------------------
  await ui.getByRole('button', { name: '清理孤儿附件' }).click()
  const dialog = ui.locator('dialog[open]').first()
  await dialog.waitFor({ timeout: 10000 })
  await dialog.getByText(/孤儿 1 个/).first().waitFor({ timeout: 10000 })
  check('预览显示孤儿数量', true)
  const orphanName = refC.path.split('/').pop()
  check(
    '预览列出具体文件',
    ((await dialog.textContent()) || '').includes(orphanName),
    orphanName,
  )
  check('预览默认全选', (await dialog.getByText('已选 1 / 1').count()) === 1)
  check('预览不删任何东西', (await assetStatus(base, refC.path)) === 200)

  await dialog.getByRole('button', { name: /清理选中的 1 个/ }).click()
  await dialog.getByText(/确认删除选中的 1 个文件/).first().waitFor({ timeout: 10000 })
  check('进入确认步骤', true)
  check('确认前仍不删', (await assetStatus(base, refC.path)) === 200)

  await dialog.getByRole('button', { name: '确认删除' }).click()
  await dialog.getByText(/已删除 1 个文件/).first().waitFor({ timeout: 15000 })
  check('清理后磁盘文件已删', (await assetStatus(base, refC.path)) === 404)
  await dialog.getByText('没有孤儿附件').first().waitFor({ timeout: 15000 })
  check('预览刷新后没有孤儿', true)

  await dialog.getByRole('button', { name: '取消' }).click()
  await dialog.waitFor({ state: 'hidden', timeout: 10000 })
  check('弹窗可关闭', (await ui.locator('dialog[open]').count()) === 0)

  check('无异常 console 错误', page.unexpectedConsole().length === 0, page.unexpectedConsole().join(' | '))
  check('无非预期失败请求', page.failedRequests.length === 0, page.failedRequests.join(' | '))
})
