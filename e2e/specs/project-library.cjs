/**
 * §3.10 项目列表、归档和分类。
 *
 * 验的是「作品库会不会因为加了分类而变成一个必须维护的表单」，以及
 * 「归档与永久删除有没有被混成一件事」：
 *
 *   1. 未设置的状态一律显示成「写作中」，卡片带字数与「上次写到」；
 *   2. 状态筛选的计数是全库口径 —— 切到某个状态后，其他状态的数字不变；
 *   3. 归档把项目从主列表收起，但数据一字未动，能一键恢复；
 *   4. 标签筛选、关键词搜索、排序三者的组合结果稳定；
 *   5. 「继续写作」直达上次写到的章节，而不是回到项目设置；
 *   6. 永久删除要求手输标题，取消则什么都不发生。
 */
'use strict'

const { runSpec, openPage } = require('../lib/harness.cjs')

const CH1 = '雨夜，铜铃响了一声。她抬头，屋檐在滴水。'
const CH2 = '信里提到铜铃。他把铜铃收进抽屉，没有再说话。'

runSpec('project-library', async ({ base, api, browser, checks }) => {
  const { check } = checks

  // --- 造库：四种状态 × 标签交叉 -------------------------------------------
  async function makeProject(title, extra = {}) {
    const response = await api.json('/projects', 'POST', {
      title,
      inspiration: `《${title}》的一句话灵感`,
      ...extra,
    })
    if (response.status !== 201) {
      throw new Error(`创建「${title}」失败：${response.status} ${JSON.stringify(response.body)}`)
    }
    return response.body
  }

  const writing = await makeProject('雨夜书店', { tags: ['悬疑', '长篇'] })
  const paused = await makeProject('搁置的旧稿', { status: 'paused', tags: ['悬疑'] })
  const done = await makeProject('已完结的短篇', { status: 'done', tags: ['言情'] })
  const archived = await makeProject('收起来的草稿', { status: 'archived', tags: ['言情'] })
  check('造出四个项目', [writing, paused, done, archived].every((item) => item?.id))
  check(
    '新建项目默认「写作中」',
    writing.status === 'writing',
    writing.status,
  )
  check('标签按传入保存', JSON.stringify(writing.tags) === '["悬疑","长篇"]', JSON.stringify(writing.tags))

  // 给「雨夜书店」写两章：第一章不选中子节点，第二章才成为路径末端。
  const ch1 = await api.json(`/projects/${writing.id}/nodes`, 'POST', {
    title: '第一章 铜铃',
    summary: '开场',
    core: '建立',
    parent_id: null,
    content: CH1,
  })
  const ch2 = await api.json(`/projects/${writing.id}/nodes`, 'POST', {
    title: '第二章 旧信',
    summary: '推进',
    core: '转折',
    parent_id: ch1.body.id,
    content: CH2,
  })
  check('建两章正文', ch1.status === 201 && ch2.status === 201)
  await api(`/nodes/${ch1.body.id}/select`, { method: 'POST' })
  await api(`/nodes/${ch2.body.id}/select`, { method: 'POST' })

  // --- 接口层：筛选与统计口径 ----------------------------------------------
  const defaultList = await api('/projects')
  const defaultTitles = (defaultList.body.items || []).map((item) => item.title)
  check(
    '默认列表不含归档项目',
    !defaultTitles.includes('收起来的草稿'),
    defaultTitles.join(' / '),
  )

  const counts = defaultList.body.status_counts || {}
  check(
    '状态计数是全库口径',
    counts.writing === 1 && counts.paused === 1 && counts.done === 1 && counts.archived === 1,
    JSON.stringify(counts),
  )

  const writingOnly = await api('/projects?status=writing')
  check(
    '按状态筛选',
    (writingOnly.body.items || []).length === 1 &&
      writingOnly.body.items[0].title === '雨夜书店',
    JSON.stringify((writingOnly.body.items || []).map((i) => i.title)),
  )
  check(
    '筛选后计数不变',
    (writingOnly.body.status_counts || {}).paused === 1,
    JSON.stringify(writingOnly.body.status_counts),
  )

  const tagged = await api('/projects?tag=悬疑')
  check(
    '按标签筛选（悬疑有两个）',
    (tagged.body.items || []).length === 2 &&
      (tagged.body.items || []).every((row) => row.tags.includes('悬疑')),
    JSON.stringify((tagged.body.items || []).map((i) => i.title)),
  )

  const archivedOnly = await api('/projects?status=archived')
  check(
    '可显式查看归档',
    (archivedOnly.body.items || []).length === 1 &&
      archivedOnly.body.items[0].title === '收起来的草稿',
  )

  const searched = await api('/projects?q=旧稿')
  check(
    '关键词搜标题',
    (searched.body.items || []).length === 1 && searched.body.items[0].title === '搁置的旧稿',
  )

  const item = (defaultList.body.items || []).find((row) => row.id === writing.id)
  check(
    '字数按当前路径统计',
    item && item.word_count === CH1.length + CH2.length,
    `${item?.word_count} vs ${CH1.length + CH2.length}`,
  )
  check(
    '末章指向当前路径末端',
    item && item.last_node_id === ch2.body.id && item.last_node_title === '第二章 旧信',
    `${item?.last_node_title}`,
  )

  // --- 页面：筛选条与卡片 ---------------------------------------------------
  const page = await openPage(browser)
  const ui = page.page

  await ui.goto(base, { waitUntil: 'networkidle' })
  await ui.getByRole('heading', { name: '故事编织机' }).waitFor({ timeout: 15000 })

  check('卡片显示状态徽标', await ui.getByText('写作中').first().isVisible())
  check(
    '卡片显示上次写到的章节',
    await ui.getByText('上次写到').first().isVisible(),
  )
  check(
    '归档项目不出现在主列表',
    (await ui.getByText('收起来的草稿').count()) === 0,
  )

  const tablist = ui.getByRole('tablist', { name: '按状态筛选' })
  check('筛选条存在', await tablist.isVisible())
  const allTab = tablist.getByRole('tab', { name: /全部/ })
  check(
    '「全部」计数为四个项目',
    (await allTab.textContent())?.includes('4'),
    (await allTab.textContent()) || '',
  )

  // 归档计数应当仍是 1（全库口径），点进去能看到那个项目。
  const archivedTab = tablist.getByRole('tab', { name: /已归档/ })
  check(
    '筛选条上归档计数为 1',
    (await archivedTab.textContent())?.includes('1'),
    (await archivedTab.textContent()) || '',
  )
  await archivedTab.click()
  await ui.getByText('收起来的草稿').first().waitFor({ timeout: 10000 })
  check('切到已归档能看到项目', await ui.getByText('收起来的草稿').first().isVisible())
  check(
    '切到已归档后其他计数不变',
    (await tablist.getByRole('tab', { name: /写作中/ }).textContent())?.includes('1'),
    (await tablist.getByRole('tab', { name: /写作中/ }).textContent()) || '',
  )

  // 回到全部，验标签筛选。
  await allTab.click()
  await ui.waitForTimeout(300)
  const tagSelect = ui.getByLabel('按标签筛选')
  check('有标签时出现标签下拉', await tagSelect.isVisible())
  // 卡片标题是 div[data-slot=card-title]，不是 h3。
  const cardTitles = () => ui.locator('[data-slot="card-title"]').allTextContents()
  await tagSelect.selectOption('言情')
  await ui.waitForTimeout(600)
  const afterTag = await cardTitles()
  check(
    '标签筛选只剩言情项目',
    afterTag.includes('已完结的短篇') && !afterTag.includes('雨夜书店'),
    afterTag.join(' / '),
  )
  await tagSelect.selectOption('')
  await ui.waitForTimeout(500)

  // 关键词搜索。
  await ui.getByLabel('搜索项目').fill('雨夜')
  await ui.waitForTimeout(700)
  const afterSearch = await cardTitles()
  check(
    '关键词搜索收窄结果',
    afterSearch.includes('雨夜书店') && !afterSearch.includes('已完结的短篇'),
    afterSearch.join(' / '),
  )

  // 搜到 0 结果时的空态要能区分于「一个项目都没有」。
  await ui.getByLabel('搜索项目').fill('不存在的关键词')
  await ui.waitForTimeout(700)
  check('筛选无结果时给出空态', await ui.getByText('没有符合条件的项目').first().isVisible())
  await ui.getByRole('button', { name: '清除筛选' }).first().click()
  await ui.waitForTimeout(700)
  check(
    '清除筛选后回到全部',
    (await cardTitles()).length >= 3,
    (await cardTitles()).join(' / '),
  )

  // --- 继续写作：直达末章 ---------------------------------------------------
  const continueLink = ui.getByRole('link', { name: /继续写作/ }).first()
  check('有末章时显示「继续写作」', await continueLink.isVisible())
  const href = await continueLink.getAttribute('href')
  check(
    '继续写作指向末章',
    Boolean(href && href.includes(`/manuscript?node=${ch2.body.id}`)),
    href || '',
  )

  // --- 归档与恢复 -----------------------------------------------------------
  /** 按卡片标题定位卡片本身（`data-slot=card`），再在卡片内找按钮。 */
  function cardOf(title) {
    return ui.locator('[data-slot="card"]').filter({ hasText: title }).first()
  }

  await cardOf('已完结的短篇').getByRole('button', { name: '归档' }).click()
  await ui.waitForTimeout(900)
  check(
    '归档后从主列表消失',
    (await ui.getByText('已完结的短篇').count()) === 0,
  )
  const archivedRow = await api(`/projects/${done.id}`)
  check('归档只改状态', archivedRow.body.status === 'archived', archivedRow.body.status)
  check(
    '归档不丢标签',
    JSON.stringify(archivedRow.body.tags) === '["言情"]',
    JSON.stringify(archivedRow.body.tags),
  )
  // 正文与节点都还在。
  const treeAfterArchive = await api(`/projects/${writing.id}/tree`)
  check('归档不影响其他项目', treeAfterArchive.status === 200)

  // 在「已归档」里恢复。
  await archivedTab.click()
  await ui.getByText('已完结的短篇').first().waitFor({ timeout: 10000 })
  await cardOf('已完结的短篇').getByRole('button', { name: '恢复' }).click()
  await ui.waitForTimeout(900)
  const restored = await api(`/projects/${done.id}`)
  check('可恢复归档', restored.body.status === 'writing', restored.body.status)

  // 恢复后回到「全部」应当能看到。
  await allTab.click()
  await ui.waitForTimeout(700)
  check(
    '恢复后回到主列表',
    (await ui.getByText('已完结的短篇').count()) > 0,
  )

  // --- 永久删除要求手输标题 -------------------------------------------------
  await cardOf('搁置的旧稿').getByRole('button', { name: '删除' }).click()
  const dialog = ui.getByRole('dialog')
  await dialog.waitFor({ timeout: 10000 })
  check('删除弹窗提示不可恢复', await dialog.getByText(/无法恢复/).first().isVisible())
  const confirmButton = dialog.getByRole('button', { name: '确认永久删除' })
  check('未输入标题时确认按钮禁用', await confirmButton.isDisabled())

  // 输入错误标题仍禁用。
  await dialog.getByLabel(/输入项目标题/).fill('随便什么')
  check('标题不匹配时确认按钮仍禁用', await confirmButton.isDisabled())

  // 取消后什么都不发生。
  await dialog.getByRole('button', { name: '取消' }).click()
  await ui.waitForTimeout(400)
  const stillThere = await api(`/projects/${paused.id}`)
  check('取消删除后项目仍在', stillThere.status === 200, String(stillThere.status))

  // 输入正确标题才能删。
  await cardOf('搁置的旧稿').getByRole('button', { name: '删除' }).click()
  await ui.getByRole('dialog').waitFor({ timeout: 10000 })
  await ui.getByRole('dialog').getByLabel(/输入项目标题/).fill('搁置的旧稿')
  check(
    '标题匹配后确认按钮可用',
    await ui.getByRole('button', { name: '确认永久删除' }).isEnabled(),
  )
  await ui.getByRole('button', { name: '确认永久删除' }).click()
  await ui.waitForTimeout(800)
  const gone = await api(`/projects/${paused.id}`)
  check('确认后真的删除', gone.status === 404, String(gone.status))

  // --- 控制台与失败请求 -----------------------------------------------------
  const unexpected = page.unexpectedConsole()
  check('非预期 console 错误为 0', unexpected.length === 0, unexpected.join(' | '))
  check(
    '失败请求为 0',
    page.failedRequests.length === 0,
    page.failedRequests.join(' | '),
  )
})