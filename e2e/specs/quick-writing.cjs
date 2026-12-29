// 一句灵感直接试写，候选与草稿不需要两次人工确认。
'use strict'

const { runSpec, openPage } = require('../lib/harness.cjs')

runSpec('quick-writing', async ({ base, api, browser, checks: { check } }) => {
  const { page, failedRequests, unexpectedConsole } = await openPage(browser)
  const button = name => page.getByRole('button', { name, exact: true }).first()
  const calls = []
  page.on('request', req => {
    if (req.method() === 'POST' && /candidates:generate|content:generate/.test(req.url())) {
      calls.push({ url: req.url(), body: req.postDataJSON() })
    }
  })
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto(base, { waitUntil: 'networkidle' })
  await button('新建项目').click()
  await page.locator('#new-project-inspiration').fill('离家学戏前，父亲把车钥匙搁在女儿的车票上。')
  await button('直接写开篇').click({ timeout: 6000 })
  const preview = page.getByLabel('AI 新稿，可编辑')
  try {
    await preview.waitFor({ timeout: 20000 })
  } catch (error) {
    console.error('快捷预览失败', page.url(), await page.locator('body').innerText(), calls, failedRequests, unexpectedConsole())
    throw error
  }
  const id = new URL(page.url()).pathname.split('/projects/')[1].split('/')[0]
  const tree = async () => (await api('/projects/' + id + '/tree')).body
  const initial = await tree()
  check('一句灵感直接进入正文试写', initial.nodes.length === 1 && !initial.nodes[0].content && !!(await preview.inputValue()))
  check('只生成一个开篇候选', calls.length === 2 && calls[0].body.count === 1 && calls[1].body.preview)
  check('已消耗一次性动作', !page.url().includes('start=opening'))
  const original = await preview.inputValue()
  await button('采用并保存').click()
  await button('接着写').waitFor({ timeout: 30000 })
  check('无需再次保存，正文已经写入', (await tree()).nodes[0].content === original)
  await page.reload({ waitUntil: 'networkidle' })
  check('刷新未二次扣费', calls.length === 2)
  await button('接着写').click()
  try {
    await preview.waitFor({ timeout: 20000 })
  } catch (error) {
    console.error('快捷预览失败', page.url(), await page.locator('body').innerText(), calls, failedRequests, unexpectedConsole())
    throw error
  }
  check('一键续写仅准备一个后继', calls.length === 4 && calls[2].body.count === 1)
  const next = await tree()
  check('续写不覆盖旧章，也不提前写入新章', next.active_path.length === 2 &&
    next.nodes.find(n => n.id === initial.nodes[0].id)?.content === original &&
    !next.nodes.find(n => n.id === next.active_node_id)?.content)
  await button('采用并保存').click()
  await page.getByRole('dialog').waitFor({ state: 'hidden', timeout: 30000 })
  const saved = await tree()
  check('两章均已保存', saved.nodes.length === 2 && saved.nodes.every(n => n.content))
  const branch = await api.json('/projects/' + id + '/nodes', 'POST', {
    title: '手写的下一章', summary: '不能误删', parent_id: saved.active_node_id
  })
  for (const [node, name] of [[saved.active_node_id, '主线红帆船'], [branch.body.id, '仅岔路物件']]) {
    const fact = await api.json('/projects/' + id + '/ledger:update', 'POST', {
      kind:'fact', node_id:node, data:{subject_type:'prop',subject_name:name,predicate:'材质',value:'木头'}
    })
    check('测试台账事实写入 ' + name, fact.status === 200)
  }
  await page.goto(base + '/projects/' + id + '/manuscript', { waitUntil: 'networkidle' })
  check('已有候选则需人工选择', await button('接着写').count() === 0)
  check('手机无横向溢出', await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth))
  await page.getByRole('link', {name: '制作分镜', exact: true}).click()
  await page.getByLabel(/生成前自动建空白角色/).check()
  await button('生成').click()
  await button('采用并保存分镜').waitFor({timeout:35000})
  check('分镜预览正式镜头仍为空',(await api('/projects/' + id + '/shots')).body.total===0)
  await button('采用并保存分镜').click()
  const narration = page.locator('#shot-narration')
  await narration.waitFor({timeout: 35000})
  const readShots = async () => (await api('/projects/' + id + '/shots')).body.items
  const shotsBefore = await readShots()
  check('无需另填表即可生成分镜和成品提示词', shotsBefore.length >= 2 &&
    shotsBefore.every(shot => !!shot.positive_prompt && !!shot.narration))
  const derived = (await api('/projects/' + id + '/setting-items')).body.items
  check('自动建卡仅使用当前主线台账', derived.some(item => item.name === '主线红帆船') &&
    !derived.some(item => item.name === '仅岔路物件'))
  check('高级镜头参数默认折叠', !await page.getByLabel('集数', {exact:true}).isVisible())
  const beforeNarration = await narration.inputValue()
  await narration.fill('作者正在修改这句旁白')
  let rewriteRequests = 0
  page.on('request', req => { if (req.method() === 'POST' && req.url().includes('/narration:rewrite')) rewriteRequests += 1 })
  await button('AI 改写').click()
  await page.getByText('请先保存当前手工修改，再改写本镜旁白。',{exact:true}).waitFor()
  check('未保存的旁白不被AI覆盖且未调用模型', await narration.inputValue() === '作者正在修改这句旁白' && rewriteRequests === 0)
  await narration.fill(beforeNarration)
  await Promise.all([
    page.waitForResponse(r => r.url().includes('/narration:rewrite') && r.ok()),
    button('AI 改写').click(),
  ])
  const narrationDialog=page.getByRole('dialog',{name:'AI 旁白预览'})
  await narrationDialog.waitFor({timeout:15000})
  check('旁白新稿未提前落库',JSON.stringify(await readShots())===JSON.stringify(shotsBefore))
  await narrationDialog.getByRole('button',{name:'采用并保存旁白'}).click()
  await narrationDialog.waitFor({state:'hidden'})
  const shotsAfter = await readShots()
  check('单镜旁白改写不改动其他镜头', shotsAfter.length === shotsBefore.length &&
    shotsBefore.slice(1).every(before => JSON.stringify(before) === JSON.stringify(shotsAfter.find(after => after.id === before.id))))
  await page.setViewportSize({width:1440,height:900})
  check('桌面可见旁白及正向提示词', await narration.isVisible() && await page.locator('#shot-positive').isVisible())
  check('无接口失败或控制台错误', !failedRequests.length && !unexpectedConsole().length,
    [...failedRequests, ...unexpectedConsole()].join(' | '))
})
