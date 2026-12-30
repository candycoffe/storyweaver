/** Online regression cases SW03/06/07/13/14, using only an isolated Fake server. */
'use strict'
const { runSpec, openPage } = require('../lib/harness.cjs')

runSpec('online-bug-frontend', async ({base, api, browser, checks:{check}}) => {
  const config = await api('/config')
  if (config.body.llm_provider !== 'fake') throw Error('Fake provider required')
  const project = await api.json('/projects', 'POST', {title:'DOT-QA isolation', inspiration:'岛上的虚构观察员'})
  if (project.status !== 201) throw Error(JSON.stringify(project))
  const p = project.body, root = '/projects/' + p.id
  const create = async (endpoint, body) => {
    const resp = await api.json(endpoint, 'POST', body)
    if (resp.status < 200 || resp.status >= 300) throw Error(JSON.stringify(resp))
    return resp.body
  }
  const node = await create(root+'/nodes', {title:'合成第一章', summary:'塔楼观察', core:'合成叙事', content:'远处的塔楼在雾中。'})
  await api('/nodes/'+node.id+'/select',{method:'POST'})
  const person = await create(root+'/setting-items', {type:'character',name:'QA_PERSON',description:'原描述',outfit:'原衣装'})
  const shot = await create(root+'/shots', {node_id:node.id, narration:'QA 镜头 A', visual_description:'旧画面', positive_prompt:'OLD_PROMPT_SENTINEL', mode:'prompt'})
  const shotB = await create(root+'/shots', {node_id:node.id,narration:'QA 镜头 B',mode:'prompt'})
  const {page,unexpectedConsole} = await openPage(browser,{viewport:{width:1400,height:900}})
  page.setDefaultTimeout(15000)
  const go = segment => page.goto(base+root+'/'+segment,{waitUntil:'networkidle'})
  const button = name => page.getByRole('button',{name,exact:true}).first()
  const nav = segment => page.locator('a[href$="'+root+'/'+segment+'"]').first()
  const value = id => page.locator('#'+id).inputValue()
  async function respondDialog(action, accept) {
    const pending = page.waitForEvent('dialog')
    const acting = action()
    const dialog = await pending
    const message = dialog.message()
    if (accept) await dialog.accept()
    else await dialog.dismiss()
    await acting
    return message
  }
  const pauseForResponse = (endpoint, method) => page.waitForResponse(r=>r.url().includes(endpoint)&&r.request().method()===method)
  const directPatch = async (url, payload) => {
    const result = await api.json(url,'PATCH',payload)
    if(result.status!==200) throw Error(JSON.stringify(result))
    return result.body
  }
  await go('setup')
  await page.locator('#setup-title').waitFor()
  await page.locator('#setup-title').fill('QA 本地草稿名')
  const fetched = (await api(root)).body
  await directPatch(root+'?expected_revision='+fetched.revision,{theme:'并发窗口设置'})
  const saveSetup = pauseForResponse('/api/v1'+root+'?expected_revision=', 'PATCH')
  await button('保存').click()
  const setupResponse = await saveSetup
  check('SW03 项目旧表单拒绝 409', setupResponse.status()===409,String(setupResponse.status()))
  check('SW03 项目冲突保留草稿', await value('setup-title')==='QA 本地草稿名')
  check('SW03 项目并发新值未覆盖',(await api(root)).body.theme==='并发窗口设置')
  await respondDialog(()=>button('重新加载最新设置（放弃本地修改）').click(),true)
  await page.waitForFunction(()=>document.querySelector('#setup-title')?.value==='DOT-QA isolation')

  await go('bible')
  await page.locator('#setting-description').waitFor()
  await page.locator('#setting-description').fill('QA 人物本地草稿')
  const settingLatest = (await api(root+'/setting-items')).body.items.find(x=>x.id===person.id)
  await directPatch('/setting-items/'+person.id+'?expected_revision='+settingLatest.revision,{outfit:'新衣装'})
  const saveSetting = pauseForResponse('/api/v1/setting-items/'+person.id+'?expected_revision=','PATCH')
  await button('保存修改').click()
  check('SW03 视觉卡旧版本拒绝 409',(await saveSetting).status()===409)
  check('SW03 视觉卡草稿未丢',await value('setting-description')==='QA 人物本地草稿')
  check('SW03 视觉卡新衣装保留',(await api(root+'/setting-items')).body.items.find(x=>x.id===person.id).outfit==='新衣装')
  const guard=await respondDialog(()=>nav('ledger').click(),false)
  check('SW06 视觉卡取消切换，草稿保留',guard.includes('未保存')&&page.url().endsWith('/bible')&&await value('setting-description')==='QA 人物本地草稿',guard)
  await respondDialog(()=>nav('ledger').click(),true)
  await button('新增事实').waitFor()

  await button('新增事实').click()
  await page.locator('#ledger-fact-name').fill('QA 草稿主体')
  await respondDialog(()=>page.getByRole('button',{name:/关系 \(/}).click(),false)
  check('SW06 台账分类切换取消后保留事实草稿',await value('ledger-fact-name')==='QA 草稿主体')
  await respondDialog(()=>nav('shots').click(),false)
  check('SW06 台账跨模块取消后仍处台账',page.url().endsWith('/ledger')&&await value('ledger-fact-name')==='QA 草稿主体')
  await respondDialog(()=>nav('shots').click(),true)
  await page.locator('#shot-visual').waitFor()

  await page.locator('#shot-visual').fill('QA 新画面草稿')
  await page.getByText('QA 镜头 B',{exact:true}).click()
  check('SW06 分镜切换不丢草稿',await value('shot-visual')==='QA 新画面草稿')
  const latestShot = (await api(root+'/shots')).body.items.find(x=>x.id===shot.id)
  await directPatch('/shots/'+shot.id+'?expected_revision='+latestShot.revision,{mood:'并发的新氛围'})
  const saveShot = pauseForResponse('/api/v1/shots/'+shot.id+'?expected_revision=','PATCH')
  await button('保存').click()
  check('SW03 分镜旧版本拒绝 409',(await saveShot).status()===409)
  check('SW03 分镜保留本地草稿',await value('shot-visual')==='QA 新画面草稿')
  check('SW03 分镜并发新值保留',(await api(root+'/shots')).body.items.find(x=>x.id===shot.id).mood==='并发的新氛围')
  await respondDialog(()=>button('放弃本地修改').click(),true)
  await page.waitForFunction(()=>document.querySelector('#shot-visual')?.value==='旧画面')
  await page.locator('#shot-visual').fill('画面改为新塔楼')
  const savedShot = pauseForResponse('/api/v1/shots/'+shot.id+'?expected_revision=', 'PATCH')
  await button('保存').click()
  check('SW03 核对最新基线后能够正常保存',(await savedShot).status()===200)
  await page.getByText(/提示词已过期：/).waitFor()
  check('SW07 变更画面即提示旧提示词不能用',await button('重新装配提示词').isVisible())
  const bad = await api.json('/shots/'+shot.id,'PATCH',{beat:'land'})
  check('SW09 非法节拍被拒绝',bad.status===422,String(bad.status))
  await nav('export').click()
  await page.getByText(/导出被阻断/).waitFor()
  check('SW14 有阻断时不谎报无阻断',await page.getByText('没有阻塞项。',{exact:true}).count()===0)
  check('SW14 阻断下载按钮不可用',await button('下载 .md').isDisabled())
  check('SW14 导出预览不暴露过期提示词',!(await page.locator('pre').last().textContent()).includes('OLD_PROMPT_SENTINEL'))
  // Still on the export page, import a new chapter and wait for automatic preview refresh.
  await page.getByLabel('选择稿件文件').setInputFiles({name:'qa.md',mimeType:'text/markdown',buffer:Buffer.from('# QA导入章\n\nQA_IMPORT_REFRESH_75A9。','utf8')})
  await button('导入所选（1）').click()
  await page.getByText(/已导入 1 章/).waitFor()
  await page.waitForFunction(()=>[...document.querySelectorAll('pre')].some(el=>el.textContent.includes('QA_IMPORT_REFRESH_75A9')))
  check('SW13 导入成功后导出预览自动显示新正文',true)
  check('非预期 JS console 错误为0',unexpectedConsole().filter(x=>!String(x).includes('409')&&!String(x).includes('422')).length===0,unexpectedConsole().join(' | '))
}, {env:{STORYWEAVER_AUTH_MODE:'local'}})
