'use strict'

const { runSpec, openPage } = require('../lib/harness.cjs')

runSpec('reading-layout', async ({ base, api, browser, checks }) => {
  const { check } = checks
  const { body: project } = await api.json('/projects', 'POST', {
    title: '在雨夜打开一本旧书',
    tags: ['一段足够长的标签用于验证手机布局'],
  })
  const root = `/projects/${project.id}`
  const chapters = []
  const content = '　开端\n\n🌙 夜'
  for (let i = 1; i <= 12; i++) {
    const { body: chapter } = await api.json(`${root}/nodes`, 'POST', {
      title: `第${i}章 旧书店`,
      parent_id: chapters.at(-1)?.id ?? null,
      content,
      summary: '收到一封信',
      core: '推动故事',
    })
    chapters.push(chapter)
    await api(`/nodes/${chapter.id}/select`, { method: 'POST' })
  }
  const first = chapters[0]
  const last = chapters.at(-1)
  const { page, unexpectedConsole, failedRequests } = await openPage(browser, {
    viewport: { width: 320, height: 740 },
    hasTouch: true,
  })
  page.setDefaultTimeout(8000)
  const button = (name) => page.getByRole('button', { name, exact: true })
  const fits = () => page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)
  const jump = page.getByLabel('跳转章节')
  const font = page.getByLabel('正文字号')
  await page.goto(base, { waitUntil: 'networkidle' })
  check('320px 作品库没有横向溢出', await fits())
  check('书架字数忽略缩进、空行且表情只算一次', await page.getByText('48 字', { exact: true }).isVisible())
  await button('切换到深色模式').click()
  await page.getByRole('link', { name: '继续写作' }).click()
  await jump.waitFor()
  await page.waitForFunction((id) => document.querySelector('[aria-label="跳转章节"]')?.value === id, last.id)
  check('末章深链接和手机目录一致', await jump.inputValue() === last.id)
  check('320px 正文没有横向溢出', await fits())
  await jump.selectOption(first.id)
  await font.selectOption('22')
  await page.reload({ waitUntil: 'networkidle' })
  check('重载后保留深色模式', await button('切换到浅色模式').isVisible())
  check('重载后字号仍应用到正文', await page.locator('.read-prose').first().evaluate(
    (node) => getComputedStyle(node).fontSize === '22px',
  ))
  await jump.selectOption(first.id)
  const firstChapter = page.locator(`#chapter-${first.id}`)
  const rect = await firstChapter.locator('.read-prose').boundingBox()
  check('长目录收起后首屏可读正文', rect.y < 370)
  await button('专注').click()
  const focusBar = page.locator('[data-writing-focus] > div').first()
  check('专注时保留本章真实字数', await focusBar.getByText('4 字', { exact: true }).isVisible())
  check('专注时隐藏项目导航', !await page.getByLabel('切换步骤').isVisible())
  await button('退出专注模式').click()

  await firstChapter.getByRole('button', { name: '编辑', exact: true }).click()
  const editor = page.getByLabel(`${first.title}正文`)
  await editor.fill('改完了')
  await jump.selectOption(last.id)
  const guard = page.getByRole('dialog', { name: '本章有未保存修改' })
  await guard.getByRole('button', { name: '取消' }).click()
  check('取消跳章保留草稿', await editor.inputValue() === '改完了')
  await jump.selectOption(last.id)
  await guard.getByRole('button', { name: '保存并继续' }).click()
  await guard.waitFor({ state: 'hidden' })
  await page.waitForFunction((id) => document.querySelector('[aria-label="跳转章节"]')?.value === id, last.id)
  check('保存并切到目标章', await jump.inputValue() === last.id)
  await page.getByRole('link', { name: '返回项目列表' }).click()
  await page.getByText('47 字', { exact: true }).waitFor()
  check('保存后返回作品库立即更新字数', true)

  await page.getByRole('link', { name: '故事树' }).click()
  const flow = page.locator('.react-flow').first()
  const endNode = page.locator(`.react-flow__node[data-id="${last.id}"]`)
  await endNode.waitFor()
  await page.waitForFunction((id) => {
    const node = document.querySelector(`.react-flow__node[data-id="${id}"]`)?.getBoundingClientRect()
    const canvas = document.querySelector('.react-flow')?.getBoundingClientRect()
    return node && canvas && node.width > 160 && node.top >= canvas.top && node.bottom <= canvas.bottom
  }, last.id)
  check('长篇首屏能看清所选节点', true)
  check('320px 树页面没有横向溢出', await fits())
  await button('查看全树').click()
  await page.waitForFunction(() => {
    const last = Array.from(document.querySelectorAll('.react-flow__node')).at(-1)?.getBoundingClientRect()
    const controls = document.querySelector('.react-flow__controls')?.getBoundingClientRect()
    return last && controls && last.width < 100 && last.bottom < controls.top
  })
  check('全树缩放后底部节点不被按钮遮盖', true)
  await button('定位所选').click()
  await page.waitForFunction((id) => document.querySelector(`.react-flow__node[data-id="${id}"]`)?.getBoundingClientRect().width > 160, last.id)
  const canvasBox = await flow.boundingBox()
  const selected = await endNode.boundingBox()
  check('一键回到选中节点', selected.y > canvasBox.y && selected.y + selected.height < canvasBox.y + canvasBox.height)
  check('没有控制台或网络错误', !unexpectedConsole().length && !failedRequests.length, [...unexpectedConsole(), ...failedRequests].join(' | '))
})
