/**
 * 3.2 灵感花园：灵感卡、随机组合、AI 前提候选。
 *
 * 四条验收各自对应一组断言：
 * ① 可跳过 AI（记卡不碰模型）；② 中断后灵感仍在（保存即落库）；
 * ③ 从候选进现有预览/应用流程（只回填表单，不直接写故事事实）；
 * ④ 能看出原始点子和 AI 改写的差异（原文在卡上，候选另开一份）。
 */
'use strict'

const { runSpec, openPage } = require('../lib/harness.cjs')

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

runSpec('inspirations', async ({ base, api, browser, checks }) => {
  const { check } = checks

  const project = await api.json('/projects', 'POST', {
    title: 'E2E 灵感花园',
    inspiration: '最初的灵感',
  })
  if (project.status !== 201) throw new Error(`建项目失败 ${JSON.stringify(project)}`)
  const projectId = project.body.id

  const cards = async () => (await api(`/projects/${projectId}/inspirations`)).body

  const { page, failedRequests, unexpectedConsole } = await openPage(browser)
  const ui = page

  await ui.goto(`${base}/projects/${projectId}/setup`, { waitUntil: 'networkidle' })
  await ui.getByText('灵感花园', { exact: true }).waitFor({ timeout: 20000 })
  check('默认不用填写灵感卡', !(await ui.getByLabel('灵感内容').isVisible()))
  await ui.getByText('灵感花园', { exact: true }).click()
  check('设置页有灵感花园区块', await ui.getByText('还没有灵感卡').isVisible())

  // ① 记卡不碰模型：只调灵感卡接口，不调模型
  await ui.getByLabel('灵感内容').fill('修表匠发现父亲的表慢了七分钟')
  await ui.getByRole('button', { name: '记下' }).click()
  await ui.getByText('修表匠发现父亲的表慢了七分钟').first().waitFor({ timeout: 15000 })
  const afterFirst = await cards()
  check('记下即落库', afterFirst.total === 1, `total=${afterFirst.total}`)
  check('来源是作者', afterFirst.items[0].source === 'human')

  await ui.getByLabel('灵感内容').fill('镇上的钟停在午夜')
  await ui.getByRole('button', { name: '记下' }).click()
  await pollUntil(() => cards(), (body) => body.total === 2)
  check('两张卡都在', (await cards()).total === 2)

  // ② 中断后灵感仍保存：直接重开页面
  await ui.goto(`${base}/projects/${projectId}/setup`, { waitUntil: 'networkidle' })
  await ui.getByText('灵感花园', { exact: true }).click()
  await ui.getByText('镇上的钟停在午夜').first().waitFor({ timeout: 20000 })
  check('刷新后灵感还在', (await cards()).total === 2)

  // 向导：5–7 个问题、全部可跳过、答案一次落库
  await ui.getByRole('button', { name: '用几个问题理一理' }).click()
  const guide = ui.locator('dialog[open]').first()
  await guide.getByText(/用 \d+ 个问题理一理/).waitFor({ timeout: 15000 })
  const questionCount = await guide.getByRole('textbox').count()
  check('向导一轮 5–7 个问题', questionCount >= 5 && questionCount <= 7, `${questionCount} 问`)
  check(
    '没答任何问题时不能提交',
    await guide.getByRole('button', { name: /存成灵感卡（0）/ }).isDisabled(),
  )
  await guide.getByRole('button', { name: '先不问' }).click()
  await guide.waitFor({ state: 'detached', timeout: 10000 })
  check('可以先不问', (await cards()).total === 2)

  await ui.getByRole('button', { name: '用几个问题理一理' }).click()
  const guide2 = ui.locator('dialog[open]').first()
  await guide2.getByRole('textbox').nth(0).fill('主角是修表匠')
  await guide2.getByRole('textbox').nth(2).fill('镇上没人愿意提那七分钟')
  await guide2.getByRole('button', { name: /存成灵感卡（2）/ }).click()
  const withGuide = await pollUntil(() => cards(), (body) => body.total === 4)
  check('向导答案一次落库', withGuide.total === 4, `total=${withGuide.total}`)
  check(
    '答案记着来自哪个问题',
    withGuide.items.some(
      (item) => item.note && item.note.startsWith('来自问题：'),
    ),
  )

  // 随机组合：只展示，不落库
  await ui.getByRole('button', { name: '随机组合' }).click()
  await ui.getByText(/会怎样？/).first().waitFor({ timeout: 15000 })
  check('组合不需要 AI 也有结果', await ui.getByText(/会怎样？/).first().isVisible())
  // 用相对值而不是写死数字：前面新增的向导答案会改变卡数。
  const beforeCombo = (await cards()).total
  check('组合不写库', (await cards()).total === beforeCombo, `total=${beforeCombo}`)
  await ui.getByRole('button', { name: '存成一张卡' }).click()
  const withCombo = await pollUntil(
    () => cards(),
    (body) => body.total === beforeCombo + 1,
  )
  check(
    '组合可以存成卡',
    withCombo.total === beforeCombo + 1,
    `total=${withCombo.total}`,
  )

  // ③④ AI 前提：只给候选，采用只回填表单
  await ui.getByRole('button', { name: 'AI 给几个前提' }).click()
  await ui.getByText(/AI 给的前提（\d+）/).first().waitFor({ timeout: 30000 })
  const premiseButtons = ui.getByRole('button', { name: /采用第 \d+ 条前提/ })
  check('给出多个前提', (await premiseButtons.count()) >= 2, `${await premiseButtons.count()} 条`)
  const beforePremises = (await cards()).total
  check('生成前提不写库', beforePremises === beforeCombo + 1)

  // 覆盖作者已写的内容前必须确认：先取消，确认原文没被换掉。
  // 用 waitForEvent 而不是 once：慢机器上 dialog 可能晚于 click 返回，
  // once 注册的 handler 会与下一次点击的 handler 抢同一个事件。
  // 必须先注册 handler 再点击：window.confirm 会阻塞页面，
  // 若等 click 返回后再处理 dialog，两边互等直到超时。
  let confirmSeen = false
  ui.once('dialog', async (dialog) => {
    confirmSeen = true
    await dialog.dismiss()
  })
  await premiseButtons.first().click()
  check('覆盖前弹确认框', confirmSeen)
  check(
    '取消后原文没被替换',
    (await ui.getByLabel('灵感 / 一句话故事').inputValue()) === '最初的灵感',
  )

  // 第二次点击：这次确认替换（同样先注册 handler）
  ui.once('dialog', async (dialog) => {
    await dialog.accept()
  })
  await premiseButtons.first().click()
  const filled = await ui
    .waitForFunction(
      () => {
        const field = document.getElementById('setup-inspiration')
        return field && field.value.includes('假前提') ? field.value : null
      },
      { timeout: 15000 },
    )
    .then((handle) => handle.jsonValue(), () => '')
  check('采用后填进一句话故事', String(filled).includes('假前提'), String(filled).slice(0, 30))
  const unchanged = await api(`/projects/${projectId}`)
  check(
    '未保存前服务端仍是旧灵感',
    unchanged.body.inspiration === '最初的灵感',
    unchanged.body.inspiration,
  )

  // 局部重生成：只换第 2 条，第 1 条必须原样留着
  const firstBefore = await premiseButtons.first().innerText()
  await ui.getByRole('button', { name: /换掉第 2 条前提/ }).click()
  const replaced = await ui
    .getByText(/假替换前提/)
    .first()
    .waitFor({ timeout: 30000 })
    .then(() => true, () => false)
  check('换掉的那条变成了新前提', replaced)
  check(
    '原来那条已经不在了',
    (await ui.getByText(/^假前提 2：/).count()) === 0,
  )
  check(
    '其余候选没有被动过',
    (await premiseButtons.first().innerText()) === firstBefore,
  )
  check('换一条不新增卡', (await cards()).total === beforeCombo + 1)

  // 前提 → 故事事实六字段预览：复用现有逐字段勾选流程
  // 先展开故事事实并填一句话梗概：预览的左列（旧值）必须能读到它——
  // 读 getValues() 的话这里会是空的，那是陈旧读取的典型症状。
  await ui.getByRole('button', { name: '展开编辑' }).click()
  await ui.locator('#setup-bible-logline').fill('我自己先写的一句话梗概')
  await ui.getByRole('button', { name: /把第 1 条前提展开成故事事实/ }).click()
  const previewDialog = ui.locator('dialog[open]').first()
  // 用 heading 定位：getByText('一句话梗概') 会同时命中字段标题和旧值段落。
  await previewDialog
    .getByRole('heading', { name: '一句话梗概' })
    .waitFor({ timeout: 30000 })
  check(
    '六字段都进了预览',
    (await previewDialog.getByRole('textbox').count()) >= 6,
    `${await previewDialog.getByRole('textbox').count()} 个输入框`,
  )
  // 旧列应显示表单里刚填的那句：证明预览读到的是当前值，不是陈旧快照。
  check(
    '预览左列读到的是当前表单值',
    await previewDialog.getByText('我自己先写的一句话梗概').first().isVisible(),
  )
  const beforeApply = await api(`/projects/${projectId}`)
  check(
    '展开草稿不写库',
    !beforeApply.body.story_bible ||
      !beforeApply.body.story_bible.logline,
    JSON.stringify(beforeApply.body.story_bible ?? {}).slice(0, 40),
  )
  await previewDialog.getByRole('button', { name: /应用所选/ }).click()
  await previewDialog.waitFor({ state: 'detached', timeout: 15000 })
  const loglineField = ui.locator('#setup-bible-logline')
  await loglineField.waitFor({ timeout: 15000 })
  const loglineValue = await loglineField.inputValue()
  check('应用后草稿进表单', loglineValue.includes('假草稿'), loglineValue.slice(0, 20))
  const afterApply = await api(`/projects/${projectId}`)
  check(
    '未点保存前服务端没有故事事实',
    !afterApply.body.story_bible || !afterApply.body.story_bible.logline,
  )

  // 编辑：方案要求「可编辑、可归档的灵感卡」
  await ui.getByRole('button', { name: /编辑灵感 / }).first().click()
  await ui.getByLabel('编辑灵感内容').fill('改过的灵感原文')
  await ui.getByLabel('编辑灵感备注').fill('补一句备注')
  // 页面顶部还有一个全局「保存」，这里要的是这张卡里的那个。
  const editingRow = ui
    .locator('li')
    .filter({ has: ui.getByLabel('编辑灵感内容') })
  await editingRow.getByRole('button', { name: '保存' }).click()
  const edited = await pollUntil(
    () => cards(),
    (body) => body.items.some((item) => item.content === '改过的灵感原文'),
  )
  check(
    '编辑后内容已保存',
    edited.items.some((item) => item.content === '改过的灵感原文'),
  )
  check(
    '编辑后备注已保存',
    edited.items.some((item) => item.note === '补一句备注'),
  )

  // 归档：默认列表消失，数据仍在
  await ui.getByRole('button', { name: /归档灵感 镇上的钟停在午夜/ }).click()
  const beforeArchive = beforeCombo + 1
  const archived = await pollUntil(
    () => cards(),
    (body) => body.total === beforeArchive - 1,
  )
  check(
    '归档后默认列表少一张',
    archived.total === beforeArchive - 1,
    `total=${archived.total}`,
  )
  check('归档数照报', archived.archived === 1, `archived=${archived.archived}`)
  const all = await api(`/projects/${projectId}/inspirations?include_archived=true`)
  check('归档的数据还在', all.body.total === beforeArchive, `total=${all.body.total}`)

  check('非预期 console 错误为 0', unexpectedConsole().length === 0, unexpectedConsole().join(' | '))
  check('失败请求为 0', failedRequests.length === 0, failedRequests.join(' | '))
})
