"use strict"
// Third-release UI: browser + real temporary DB + real deterministic integrity;
// explicit SSE fixtures isolate network/protocol states without inducing faults in production.
const {runSpec,openPage}=require('../lib/harness.cjs')
const assert=require('node:assert/strict')
const timeout=15000
const bad='阿禾继续修理那座钟。碎玻璃打碎了它的边缘，老钟停在黄昏里。drilled massage 一也让 dummy光了。他靠在墙上，机芯还响着，凸轮却歪了，钢丝边上是浓重的油污，齿轮互相蹭过。donkey lands hoư。'
const good='阿禾轻轻说：“Good morning, Alice.”她在工作台上运行 git status，又核对了 USB 接口。'
const q={passed:false,blocked:false,errors:0,warnings:0,infos:0,conflict_count:0,conflict_rounds:0,lint_rounds:0,rewrite_rounds:0,semantic:'error',degraded:false,semantic_failures:0,semantic_findings:[],review_complete:false,notes:[]}
runSpec('third-preview-integrity',async({base,api,browser,checks:{check}})=>{
 const {body:project}=await api.json('/projects','POST',{title:'第三版 UI 合成钟楼',inspiration:'虚构修钟故事'})
 const {body:node}=await api.json('/projects/'+project.id+'/nodes','POST',{title:'独立测试章',summary:'修理',core:'钟楼',content:''})
 const {page}=await openPage(browser), route='**/content:generate:stream', gate='**/content:integrity',audit='**/content:audit'
 const btn=n=>page.getByRole('button',{name:n,exact:true}).filter({visible:true}).last()
 const editor=page.getByLabel('AI 新稿，可编辑'), formal=async()=>(await api.json('/nodes/'+node.id)).body.content
 let generated=0,gateCalls=0;page.on('request',r=>{if(r.method()==='POST'){if(r.url().endsWith('/content:generate:stream'))generated++;if(r.url().endsWith('/content:integrity'))gateCalls++}})
 const reply=(events)=>page.route(route,r=>r.fulfill({status:200,contentType:'text/event-stream',body:events.map(e=>'data: '+JSON.stringify(e)+'\n\n').join('')}),{times:1})
 const complete={type:'done',result:{node,content:good,meta:{model:'fixture',completion_tokens:12},audit:{issues:[],counts:{},stats:{}},conflicts:[],quality:q}}
 const cache=(kind)=>page.evaluate(k=>Object.entries(sessionStorage).filter(([name])=>name.includes('.'+k+'.')).map(([,v])=>v).join('\n'),kind)
 const setLegacy=(content,draft=content)=>page.evaluate(({content,draft,projectId})=>{const k=Object.keys(sessionStorage).find(k=>k.includes('.complete.')&&k.includes(projectId));if(!k)throw Error('synthetic cache absent')
   const v=JSON.parse(sessionStorage.getItem(k));delete v.result.integrityVersion;v.result.content=content;v.draft=draft;v.result.reviewScope={direction:'用简体中文写本章',instruction:null,relaxed_rule_ids:[],settings:null};sessionStorage.setItem(k,JSON.stringify(v))},{content,draft,projectId:project.id})
 const launch=()=>btn('继续试写本章').click(), close=()=>btn('稍后继续').click()
 await page.goto(base+'/projects/'+project.id+'/manuscript',{waitUntil:'networkidle'})
 await reply([{type:'delta',text:'首轮唯一失效标记'},{type:'status',reset_draft:true,message:'已撤下旧预览'},{type:'delta',text:'二轮唯一失效标记'},
  {type:'error',error:{code:'LLM_CORRUPTED_OUTPUT',message:'模型异常，本次结果不可采用。'}},{type:'delta',text:'终态后唯一无效分片'}])
 await launch();await page.getByText('模型异常，本次结果不可采用。',{exact:true}).waitFor({timeout})
 check('双异常终态清理当前和已撤回分片，迟到分片无效；不可采用，正式原稿不变',
   !(await cache('partial')).includes('标记')&&!(await cache('complete')).includes('标记')&&
   await page.getByLabel('恢复的未完成试稿').count()===0&&await btn('采用并保存').count()===0&&await formal()==='')
 await btn('取消').click()
 await reply([complete]);await launch();await editor.waitFor({timeout})
 const scope=page.getByText('本次审核未完成，不代表整篇正文已经通过。',{exact:true})
 check('快写无需展开即可看到语义未完成；空文风规则不冒充全稿通过',await scope.isVisible()&&await btn('重新核对本稿').isVisible()&&!(await page.locator('body').innerText()).includes('体检：未发现明显问题')&&await editor.inputValue()===good)
 const reviewed=page.waitForResponse(r=>r.url().endsWith('/content:audit'),{timeout})
 await btn('重新核对本稿').click()
 check('点击复核调用真实审核而非重新生成；合法英文引语和命令保留', (await reviewed).status()===200&&generated===2&&gateCalls===0&&await formal()==='')
 await close(); await setLegacy(good)
 let v=page.waitForResponse(r=>r.url().endsWith('/content:integrity'),{timeout});await launch();check('无标记合法旧快照经真实零模型端点204，未重新生成',(await v).status()===204&&generated===2)
 await page.waitForFunction(()=>Array.from(document.querySelectorAll('button')).some(b=>b.innerText==='采用并保存'&&!b.disabled),null,{timeout})
 await close(); await setLegacy(good)
 await page.route(gate,r=>r.fulfill({status:503,contentType:'application/json',body:JSON.stringify({error:{code:'OFFLINE',message:'合成连接中断'}})}),{times:1})
 await launch();await btn('重试完整性检查').waitFor({timeout})
 check('旧稿完整性服务临时不可用时保留内容，但不允许盲目采用',await editor.inputValue()===good&&await btn('采用并保存').isDisabled()&&(await cache('complete')).includes(good))
 v=page.waitForResponse(r=>r.url().endsWith('/content:integrity')&&r.status()===204,{timeout});await btn('重试完整性检查').click();await v
 await page.waitForFunction(()=>Array.from(document.querySelectorAll('button')).some(b=>b.innerText==='采用并保存'&&!b.disabled),null,{timeout});await close()
 await setLegacy(bad,good+'保留的作者改稿。')
 v=page.waitForResponse(r=>r.url().endsWith('/content:integrity'),{timeout});await launch();assert.equal((await v).status(),502)
 await page.getByText(/你的手动改稿仍在/).waitFor({timeout})
 check('旧缓存坏原稿撤回；不同的手改稿仍可编辑但必须重检',await editor.inputValue()===good+'保留的作者改稿。'&&await btn('采用并保存').isDisabled()&&!(await cache('complete')).includes('donkey'))
 await close();await launch();await editor.waitFor({timeout})
 check('撤下旧坏稿后直接关闭重开，核验过的独立作者改稿未丢且仍须语义复检',await editor.inputValue()===good+'保留的作者改稿。'&&await btn('采用并保存').isDisabled()&&!(await cache('complete')).includes('donkey'))
 const checked=page.waitForResponse(r=>r.url().endsWith('/content:audit'),{timeout});await btn('重新检查冲突').click();assert.equal((await checked).status(),200)
 await page.waitForFunction(()=>Array.from(document.querySelectorAll('button')).some(b=>b.innerText==='采用并保存'&&!b.disabled),null,{timeout})
 await close();await setLegacy(bad)
 v=page.waitForResponse(r=>r.url().endsWith('/content:integrity'),{timeout});await launch();assert.equal((await v).status(),502)
 await page.getByText(/旧试稿未通过正文完整性检查/).waitFor({timeout})
 check('无作者修改的坏快照真实502并撤下，不缓存/不能采用/没有正文写入',!(await cache('complete')).includes('donkey')&&await editor.count()===0&&await btn('采用并保存').count()===0&&await formal()===''&&generated===2)
},{env:{STORYWEAVER_CONTINUATION_STRATEGY:'candidate',STORYWEAVER_CONTINUATION_CHECKS:'true'}})
