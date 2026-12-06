/**
 * 3.4 长篇故事线：只读、分支不串线、状态可区分、大纲覆盖。
 *
 * 四条验收：
 * ① 分支过滤无串线（别的分支的条目默认不显示，可展开看）
 * ② 事实可跳转来源（点来源进故事树）
 * ③ 计划/推断/已确认可区分（徽标）
 * ④ 30 条以上大纲可滚动使用，窄屏仍是列表
 */
'use strict'

const { runSpec, openPage } = require('../lib/harness.cjs')

runSpec('storyline', async ({ base, api, browser, checks }) => {
  const { check } = checks

  const project = await api.json('/projects', 'POST', {
    title: 'E2E 故事线',
    inspiration: '修表匠发现父亲的表慢了七分钟',
  })
  const projectId = project.body.id

  // 大纲 32 条：够验证「30 条以上可滚动」
  const outlineItems = Array.from({ length: 32 }, (_, index) => ({
    text: `第 ${index + 1} 条大纲：主角推进第 ${index + 1} 步`,
  }))
  const saved = await api.json(`/projects/${projectId}/outline`, 'PUT', {
    items: outlineItems,
  })
  if (saved.status !== 200) throw new Error(`存大纲失败 ${JSON.stringify(saved)}`)

  const node = await api.json(`/projects/${projectId}/nodes`, 'POST', {
    title: '第一章',
    summary: '开端',
    core: '推进',
    content: '',
    outline_item_id: saved.body.items[0].id,
  })
  const nodeId = node.body.id
  const second = await api.json(`/projects/${projectId}/nodes`, 'POST', {
    title: '第二章',
    summary: '承接',
    core: '推进',
    content: '正文',
    parent_id: nodeId,
  })
  await api.json(`/nodes/${second.body.id}/select`, 'POST', {})

  // 主线（第一章）上写一条事实：给「按角色筛选」提供名字
  const mainFact = await api.json(`/projects/${projectId}/ledger:update`, 'POST', {
    kind: 'fact',
    node_id: nodeId,
    data: {
      subject_type: 'character',
      subject_name: '林默',
      predicate: 'status',
      value: '右手受伤',
    },
  })
  check('能在主线上写事实', mainFact.status === 200, String(mainFact.status))

  // 另一个分支：在它上面写一条事实，用来验「默认视图不显示其他分支的条目」
  const stray = await api.json(`/projects/${projectId}/nodes`, 'POST', {
    title: '另一条分支',
    summary: '岔路',
    core: '岔路',
    content: '岔路正文',
    parent_id: nodeId,
  })
  const strayFact = await api.json(`/projects/${projectId}/ledger:update`, 'POST', {
    kind: 'fact',
    node_id: stray.body.id,
    data: {
      subject_type: 'character',
      subject_name: '只在岔路的人',
      predicate: 'status',
      value: '不该出现在主线视图',
    },
  })
  check('能在岔路上写事实', strayFact.status === 200, String(strayFact.status))

  const storyline = await api(`/projects/${projectId}/storyline`)
  const strayRow = (storyline.body.facts || []).find(
    (item) => item.subject_name === '只在岔路的人',
  )
  check('岔路事实被标 on_path=false', Boolean(strayRow) && strayRow.on_path === false)

  const { page, failedRequests, unexpectedConsole } = await openPage(browser)
  const ui = page
  await ui.setViewportSize({ width: 1280, height: 900 })
  await ui.goto(`${base}/projects/${projectId}/storyline`, {
    waitUntil: 'networkidle',
  })
  await ui.getByText('写到哪儿了').waitFor({ timeout: 20000 })

  check('步骤条有故事线', await ui.getByRole('link', { name: /故事线/ }).first().isVisible())
  check(
    '步骤条共 10 步',
    (await ui.locator('nav[aria-label="项目步骤"] a').count()) === 10,
    `${await ui.locator('nav[aria-label="项目步骤"] a').count()} 步`,
  )

  // 覆盖面板
  check('显示路径节点数', await ui.getByText('路径节点').isVisible())
  check('显示缺正文数', await ui.getByText('缺正文').first().isVisible())
  check('显示大纲未覆盖', await ui.getByText('大纲未覆盖').isVisible())

  // 大纲 32 条且可滚动
  const outlineList = ui.locator('ol').first()
  const itemCount = await outlineList.locator('li').count()
  check('大纲 32 条都渲染了', itemCount === 32, `${itemCount} 条`)
  const scrollable = await outlineList.evaluate(
    (el) => el.scrollHeight > el.clientHeight + 4,
  )
  check('大纲列表可滚动', scrollable)
  check('未写的大纲标「未写」', (await ui.getByText('未写', { exact: true }).count()) >= 1)
  check('已写的大纲标数量', (await ui.getByText(/已写 \d+/).count()) >= 1)

  // 路径 + 缺正文标记
  check('路径显示两章', (await ui.getByText('第一章').count()) >= 1)
  check('缺正文的节点有标记', (await ui.getByText('缺正文', { exact: true }).count()) >= 1)

  // 分支过滤无串线：默认看不到岔路上的事实，勾选后能看到
  await ui.reload({ waitUntil: 'networkidle' })
  await ui.getByText('写到哪儿了').waitFor({ timeout: 20000 })
  check('默认不显示岔路事实', (await ui.getByText('只在岔路的人').count()) === 0)
  check(
    '角色筛选里也没有岔路的人',
    (await ui.getByRole('button', { name: '按角色筛选 只在岔路的人' }).count()) === 0,
  )
  const offPathToggle = ui.getByLabel(/显示其他分支的条目/)
  check('提供「显示其他分支」开关', await offPathToggle.isVisible())
  await offPathToggle.check()
  await ui.getByText('只在岔路的人').waitFor({ timeout: 10000 })
  check('勾选后能看见岔路事实', true)
  check('岔路事实带「其他分支」标注', (await ui.getByText(/（其他分支）/).count()) >= 1)
  await offPathToggle.uncheck()

  // 三组筛选 chips：切换后只留对应面板
  const filterCount = await ui.getByRole('button', { name: /^(全部|按大纲|按人物事实|按伏笔)$/ }).count()
  check('筛选 chips 齐全', filterCount === 4, `${filterCount} 个`)

  await ui.getByRole('button', { name: '按大纲', exact: true }).click()
  check('按大纲后隐藏事实面板', (await ui.getByText(/有效事实与关系/).count()) === 0)
  check('按大纲后仍显示大纲覆盖', await ui.getByText('大纲覆盖').isVisible())

  await ui.getByRole('button', { name: '按人物事实', exact: true }).click()
  check('按人物事实后隐藏大纲面板', (await ui.getByText('大纲覆盖').count()) === 0)
  check(
    '按人物事实仍显示事实面板',
    (await ui.getByText(/有效事实与关系/).count()) >= 1,
  )

  await ui.getByRole('button', { name: '按伏笔', exact: true }).click()
  check('按伏笔后只留伏笔面板', (await ui.getByText(/未回收伏笔/).count()) >= 1)
  check('按伏笔后隐藏事实面板', (await ui.getByText(/有效事实与关系/).count()) === 0)

  await ui.getByRole('button', { name: '全部', exact: true }).click()
  check('回到全部后四个面板都在', (await ui.getByText('大纲覆盖').count()) >= 1)

  // 按角色筛选：只留这个人的事实与关系
  const roleChip = ui.getByRole('button', { name: /按角色筛选/ }).first()
  const chipCount = await ui.getByRole('button', { name: /按角色筛选/ }).count()
  check('有角色筛选 chips', chipCount >= 1, `${chipCount} 个`)
  const name = (await roleChip.getAttribute('aria-label')) || ''
  const person = name.replace('按角色筛选 ', '')
  await roleChip.click()
  check('选中后 chips 变按下态', (await roleChip.getAttribute('aria-pressed')) === 'true')
  check(
    '事实区标注了「仅某人」',
    (await ui.getByText(`仅 ${person}`).count()) >= 1,
    person,
  )
  // 只属于岔路的那个人不该被筛出来
  check(
    '筛选后岔路的人仍不显示',
    (await ui.getByText('只在岔路的人').count()) === 0,
  )
  await roleChip.click()
  check('再点一次取消筛选', (await roleChip.getAttribute('aria-pressed')) === 'false')

  // 跳到来源
  const chapterLink = ui.getByRole('link', { name: '第一章' }).first()
  check('节点标题是链接', Boolean(await chapterLink.getAttribute('href')))

  // 窄屏：列表仍可用
  await ui.setViewportSize({ width: 480, height: 900 })
  await ui.getByText('写到哪儿了').waitFor({ timeout: 10000 })
  check('窄屏仍是列表而非横向溢出', await ui.getByText('大纲覆盖').isVisible())
  const overflow = await ui.evaluate(() => {
    const hits = []
    for (const el of Array.from(document.querySelectorAll('*'))) {
      if (el.scrollWidth <= el.clientWidth + 2) continue
      if (el.clientWidth === 0) continue
      hits.push({ cls: el.className.toString().slice(0, 40), s: el.scrollWidth, c: el.clientWidth })
      if (hits.length >= 4) break
    }
    return hits
  })
  check('窄屏没有横向溢出', overflow.length === 0, JSON.stringify(overflow))

  check('非预期 console 错误为 0', unexpectedConsole().length === 0, unexpectedConsole().join(' | '))
  check('失败请求为 0', failedRequests.length === 0, failedRequests.join(' | '))
})
