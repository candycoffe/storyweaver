'use strict'

const { runSpec, openPage } = require('../lib/harness.cjs')

runSpec('chapter-impact', async ({ base, api, browser, checks }) => {
  const { check } = checks
  const { body: project } = await api.json('/projects', 'POST', { title: '改稿核对' })
  const create = async (title, content, parent_id = null) => (await api.json(
    `/projects/${project.id}/nodes`, 'POST',
    { title, content, parent_id, summary: '事件', core: '核心' },
  )).body
  const source = await create('第一章 出海', '林舟在海上遇难了。')
  const later = await create('第二章 回家', '夜色很深。🕯她没有参加葬礼。明天再来。', source.id)
  await api(`/nodes/${later.id}/select`, { method: 'POST' })
  const { page, unexpectedConsole } = await openPage(browser)
  page.setDefaultTimeout(7000)
  await page.goto(`${base}/projects/${project.id}/manuscript`)
  const button = (name) => page.getByRole('button', { name, exact: true })
  await button('编辑').first().click()
  const editor = page.getByLabel('第一章 出海正文')
  await editor.fill('林舟在海上失踪了。')
  await api.json(`/nodes/${source.id}`, 'PATCH', { content: '林舟昨夜在海上遇难了。' })
  await button('保存本章').click()
  await button('已核对，继续编辑草稿').waitFor()
  check('保存冲突保留草稿', await editor.inputValue() === '林舟在海上失踪了。')
  check('冲突时显示新版', await page.getByText('林舟昨夜在海上遇难了。', { exact: true }).first().isVisible())
  await button('已核对，继续编辑草稿').click()
  await button('保存本章').click()
  await button('检查后文 · 1 章').click()
  await page.getByText('有 1 章值得核对').waitFor()
  check('后文线索指向原句', await page.locator('mark').innerText() === '葬礼')
  await button('预览局部修订').click()
  const instruction = await page.getByLabel('补充要求（可选）').inputValue()
  check('修订指令含新旧依据', instruction.includes('失踪') && instruction.includes('遇难'))
  await button('生成建议').click()
  await button('采纳并回到编辑器').click()
  const updated = await page.getByLabel('第二章 回家正文').inputValue()
  check('含表情符号的选区只改所选句', updated === '夜色很深。🕯她没参加葬礼。明天再来。', updated)
  const read = async () => (await api(`/nodes/${later.id}`)).body.content
  check('采纳后没有自动覆盖后文', await read() === later.content)
  await button('保存并同步台账').click()
  await page.getByLabel('第二章 回家正文').waitFor({ state: 'hidden' })
  check('明确确认后才保存', await read() === updated)
  // 自定义方向预检异常时不能跳过检查生成。恢复后允许作者主动重试。
  await page.getByRole('button', { name: 'AI 重写本章' }).first().click()
  const brief = '**/content:brief'
  await page.route(brief, (route) => route.request().postDataJSON().direction
    ? route.fulfill({ status: 503, json: { error: { code: 'TEST', message: '预检暂不可用' } } })
    : route.continue())
  await page.locator('#content-direction').fill('雨停了')
  await button('重新检查方向').waitFor()
  check('预检失败锁住生成', await button('生成预览').isDisabled())
  await page.unroute(brief)
  await button('重新检查方向').click()
  await page.waitForFunction(() => [...document.querySelectorAll('button')].some(
    (b) => b.textContent.trim() === '生成预览' && !b.disabled,
  ))
  check('重试通过后恢复生成', await button('生成预览').isEnabled())
  await page.keyboard.press('Escape')

  // 树页只取结构和当前章，手动保存保留在别处更新的标题。
  const requests = []
  page.on('request', (req) => requests.push(req.url()))
  await page.goto(`${base}/projects/${project.id}/tree?node=${later.id}`, { waitUntil: 'networkidle' })
  const input = page.locator('#node-content')
  check('详情按需加载', await input.inputValue() === updated &&
    requests.some((url) => url.endsWith('/tree?include_content=false')) &&
    !requests.some((url) => url.endsWith(`/api/v1/projects/${project.id}/tree`)))
  await input.fill('树页的草稿')
  await api.json(`/nodes/${later.id}`, 'PATCH', { title: '新版标题', content: '新的正式正文' })
  await button('保存修改').click()
  await button('已核对，继续编辑草稿').click()
  check('树页保留冲突草稿', await input.inputValue() === '树页的草稿')
  const stored = page.waitForResponse((r) => r.request().method() === 'PATCH' &&
    r.url().endsWith(`/nodes/${later.id}`))
  await button('保存修改').click()
  const final = await (await stored).json()
  check('核对后保存不回退标题', final.title === '新版标题' && final.content === '树页的草稿')
  check('没有界面错误', unexpectedConsole().length === 0)
})
