/** Anonymous eight-chapter engineering journey. Isolated Fake only; not a literary quality score. */
'use strict'
const { runSpec,openPage }=require('../lib/harness.cjs')
const chapters=[
  '雾从六码头涌到台阶上，吴棠拎着装有一百三十七枚旧钥匙的铁盒。父亲生前经营灯塔修理铺，留给她一张空白收据：只写着「归还第八盏灯」。她翻遍账簿，没找到客户名字。\n\n邻居阿北送来两杯豆浆，说旧港星期五就要封闭。她没有答应一起离开，而是把铁盒搬上生锈的自行车，沿江去找第一盏灯。\n\n她先去银行街的公用电话亭，那里如今改成自助售货机。父亲维修铺的号码从电话簿上消失了，玻璃门却留着四条模糊的胶痕。她掏出旧册子核对年月，发现其中有一页故意反贴。纸面没有新的文字，透过日光才能看见上一张留下的压痕：码头东、西两个方向，都记着一个三角形。她停了片刻，决定先找活着的当事人，而不是猜测这些符号。自助售货机里滚出一瓶水，她拧开喝了半瓶，把另半瓶塞进车篮。',
  '第一盏灯在杂货铺屋檐下，玻璃罩缺了一角。店主江姨告诉她，父亲免费修过十七次灯，最后一次拆走了一块蓝色的玻璃。吴棠记下地址，在收据背面画了一个方框。\n\n阿北帮她借来螺丝刀，她却坚持自己测量灯座。灯亮时雨恰好停了，一只水鸟落在屋檐上。她把旧零件装进纸袋，决定再往北。\n\n那间铺子狭小，货架上的盐和糖被整齐摆在沿墙位置。江姨还保存着当年记账的一摞便条，纸边被鼠咬过。吴棠征得同意，只抄下有关灯的条目，其他顾客赊账的数字都没有动。她后来拿起柜台旁一张泛黄合影，问照片中的男孩是谁。江姨说他如今已是管理候船厅的人。吴棠把这个线索写成一个待问问题，没有将尚未核实的身份放进维修证据册。灯座温度恢复正常之后，她请江姨亲自按亮开关。',
  '第二盏灯挂在渡口候船厅，主人已经搬到别处。保安交给吴棠一个信封，里面只有几张船票，背面记录了潮位和灯坏的日期。她发现三组数值恰好对应父亲账上的维修记录。\n\n阿北提出先去问修船人，吴棠说她想沿原路找齐证据。两个人各自走开，约好日落前在第四盏灯下集合。\n\n候船厅的电子牌已停止更新，玻璃隔门贴着两年前的停航通知。保安用钥匙打开值班柜，又找到手写的交接记录。吴棠请他只提供旧灯相关的那页，而不翻动其他资料。记录中有一句“蓝片移至安全处”，没有写负责人的姓名。她试着按灯架上的刻痕复画路线，最后把新发现同第一盏灯的照片并排放在桌上。两张照片的日期相隔三天，这对核对维修顺序有用，却不能证明灯曾经被人故意取走。她在记录旁加了一个问号。',
  '第三盏灯装在废校门上，学生早已离开。吴棠爬上梯子，取出一片被细铅丝夹住的字条。上面是陌生人的电话号码，但拨过去无人接听。\n\n一阵急风撞响铁门，她把电话号码抄进本子，又用布擦净玻璃。她望向操场，想起父亲总说学校的灯不能灭在放学之前。\n\n昔日的门卫室变成了社区仓库，地上堆着空纸箱与折叠桌。管理员说明学校的灯在一次火灾后才迁到门口，之前一直悬挂在讲台旁。吴棠在征得允许后看了迁移记录，找到一段明确记载旧灯尺寸的文字。她记下三十二厘米和四十毫米两个数字。梯子被风推歪时，她先下地找了另一块垫板，等管理员扶稳才重新上去。拆灯后她逐个清点螺丝，将损坏件和完好件分袋保存，并请管理员写一张收件单。',
  '第四盏灯在旧戏台后侧。阿北提前找到修船人，对方说蓝玻璃曾是港口早年的导航标记。吴棠将玻璃碎片对上纸图，发现四个修理地点连成一道折线。\n\n夜里大家在戏台上分吃一包栗子，阿北递给她暖茶。吴棠终于把收到的空白收据和父亲病后留下的旧表交给他看。\n\n戏台在旧沙地尽头，舞台木板下有一层被水泡过的灰尘。阿北带回来两张年代不同的公共港口地图。较老的一张标着日出方向，另一张改用数字标识。他们没有把道路形状直接重合，而是先对齐两座仍存在的仓库。三个记号落在可验证的位置，第四个只是合理推测。吴棠把后者用铅笔画成虚线。她把图交给戏班主人看，老人纠正了一处旧路的走向，又说父亲小时候常在戏台底下乘凉。',
  '第五盏灯挂在储物棚里。阿北打开柜门，找到标着八号的备用灯罩。吴棠发现灯具的螺纹与第一盏并不一致，说明有人更换过部件。\n\n他们把灯罩留在原位，给管理员写了维修申请。当晚她整理记录，画出灯光投射的方向，第一次看见八盏灯可能围成一条回港的路。\n\n管理员拿来一份公共设施清单，告诉他们暂时不能移动历史物件。于是他们用软尺测量，不触动内部结构，并把尺寸同学校记录核对。两人的意见一度相反：阿北认为这是第八盏灯本身，吴棠认为只是同批备用品。她将两条假设分列写下，并列出一项可以区分的检查。等第二天拿到盐仓资料，再决定是否需要调整。回到剪贴本前，她把此前四处的核实状态重新标注，免得因为急着去下一个地点而把推断当成事实。',
  '第六和第七盏灯分别在盐仓和旅社。旅社老板回忆，父亲每到周末就来换灯油，却从没收过钱。吴棠把两处记号补齐，地图指向一座将要拆除的候船廊。\n\n她和阿北在栏杆上看到一条蓝色的划痕。吴棠没有立刻拆下栏杆，而是拍下位置，让管理员见证，再登记寻回物。\n\n盐仓的墙面被重新粉刷过，设备登记簿则保存在附近的服务站。工作人员帮忙确认旧灯的器号后，吴棠发现其中一位数字此前抄错了。她在纸上划出一条删除线，保留改动痕迹，避免和父亲手写的原始数据混为一谈。旅社老板拿出的录音不是父亲留下的，也没有任何人允许公开。她只记下他口述的维修日期，没有复制录音。新旧记录在星期日交汇，把他们引到廊柱最南端一个封死的入口。',
  '第八盏灯被藏在候船廊的木箱里，里面还有父亲写的归还清单。吴棠将前七处的维修证据夹进册子，把第八盏灯交给港史馆的志愿者，于是旧收据有了最后一个签名。\n\n周五早晨她骑车离开旧港，阿北在新码头等她。她把父亲的手表戴好，回头看了最后一次灯。\n\n历史馆的人清点物品时，吴棠把现场图、登记清单和馆方接收证明分装进三个文件袋。她将自行车还给临时保管站，替父亲的老客户抄下灯具的现状。旧港今后的样子由街坊继续决定，她没有要求留下所有灯，也没许诺这些东西永远不会损坏。阿北问以后要不要把这段经历写成故事，她回答先把实际发生过的事记清楚，再决定哪些地方需要取舍。两人说好等新码头开放，带着整理完成的副本回访八处。\n\n候船廊的风停下来了。候船廊的风停下来了。'
]
runSpec('author-journey',async({base,api,browser,checks:{check}})=>{
  const began=Date.now(),metrics={outlineMs:0,quickCalls:0,manualSaves:0,recoveredPreview:false,recoveredDraft:false}
  const {page,unexpectedConsole,failedRequests}=await openPage(browser,{viewport:{width:1000,height:800}})
  page.setDefaultTimeout(15000)
  page.on('dialog',d=>d.type()==='beforeunload'?d.accept():d.dismiss())
  const button=name=>page.getByRole('button',{name,exact:true}).first()
  const preview=page.getByLabel('AI 新稿，可编辑')
  const requests=[];page.on('request',req=>{if(req.method()==='POST'&&/candidates:generate|content:generate/.test(req.url()))requests.push(req.url())})
  const title='匿名工程样本：第八盏灯（非真实作品）'
  const {status,body:p}=await api.json('/projects','POST',{title,inspiration:'灯塔修理工的女儿在旧港关闭前追查八盏灯。'})
  if(status!==201)throw Error('fixture project creation failed')
  const root='/projects/'+p.id, tree=async()=>(await api(root+'/tree')).body
  const outline=async()=>(await api(root+'/outline')).body
  const jump=page.getByLabel('跳转章节')
  const jumpTo=async id=>{await jump.selectOption(id);await page.waitForFunction(id=>document.querySelector('[aria-label="跳转章节"]')?.value===id,id)}
  const section=id=>page.locator('#chapter-'+id)
  const savedNode=async id=>(await api('/nodes/'+id)).body
  const expectSaved=async(id,content)=>{for(let i=0;i<30;i++){if((await savedNode(id)).content===content)return true;await page.waitForTimeout(150)}return false}
  try {
  await page.goto(base+root+'/outline',{waitUntil:'networkidle'})
  let t=Date.now();await button('AI 生成大纲').click();await button('采用并保存').waitFor({timeout:30000});check('大纲 preview 未写库',(await outline()).total===0)
  await button('采用并保存').click();await button('撤销上次采用').waitFor();check('大纲一键采用保存',(await outline()).total>0);metrics.outlineMs=Date.now()-t
  await button('撤销上次采用').click();await button('撤销上次采用').waitFor({state:'hidden'});check('大纲一键撤销恢复旧版本',(await outline()).total===0)
  await button('AI 生成大纲').click();await button('采用并保存').click({timeout:30000});await button('撤销上次采用').waitFor();check('重新采用大纲',(await outline()).total>0)
  await page.goto(base+root+'/tree',{waitUntil:'networkidle'});await button('直接写开篇').click();await preview.waitFor({timeout:30000});const original=await preview.inputValue();const firstTree=await tree();check('开篇预览没有正文落库',firstTree.nodes.length===1&&!firstTree.nodes[0].content&&!!original)
  await button('稍后继续').click();await page.getByRole('dialog').waitFor({state:'hidden'});await page.goto(base+root+'/manuscript',{waitUntil:'networkidle'});await button('继续试写本章').click();await preview.waitFor({timeout:30000});metrics.recoveredPreview=await preview.inputValue()===original&&requests.length===2;check('完成的试稿跨刷新恢复，未再次请求模型',metrics.recoveredPreview)
  await button('采用并保存').click();await button('接着写').waitFor({timeout:30000});const ids=[]
  for(let index=0;index<8;index++){
    if(index){await button('接着写').click();await preview.waitFor({timeout:30000});const pending=await tree();check(`章${index+1}试写期间旧章保留`,pending.active_path.length===index+1&&pending.nodes.filter(n=>ids.includes(n.id)).every(n=>n.content)&&!pending.nodes.find(n=>n.id===pending.active_node_id).content);await button('采用并保存').click();await button('接着写').waitFor({timeout:30000})}
    const current=await tree();const id=current.active_node_id;ids.push(id);const generated=current.nodes.find(n=>n.id===id);check(`章${index+1}已采用`,!!generated.content)
    await jumpTo(id);await section(id).getByRole('button',{name:'编辑',exact:true}).click();const editor=section(id).locator('textarea').first();await editor.fill(chapters[index]);
    if(index===1){await page.waitForTimeout(1400);await page.reload({waitUntil:'networkidle'});await editor.waitFor({timeout:10000});metrics.recoveredDraft=await editor.inputValue()===chapters[index]&&(await savedNode(id)).content===generated.content;check('同标签页重载恢复未保存草稿，服务器未提前改变',metrics.recoveredDraft)}
    await section(id).getByRole('button',{name:'保存本章',exact:true}).click();await editor.waitFor({state:'hidden',timeout:30000});check(`章${index+1}手改后保存且持久化`,await expectSaved(id,chapters[index]));metrics.manualSaves++
  }
  const full=await tree();metrics.quickCalls=requests.length;check('8章没有多余生成请求',requests.length===16 && full.nodes.length===8 && full.active_path.length===8);check('8章手改文本逐一匹配',ids.every((id,i)=>full.nodes.find(n=>n.id===id)?.content===chapters[i]));
  await jumpTo(ids[1]);await page.getByRole('link',{name:'返回项目列表'}).click();await page.getByRole('link',{name:'继续写作'}).click();await jump.waitFor();await page.waitForFunction(id=>document.querySelector('[aria-label="跳转章节"]')?.value===id,ids[1]);check('再次打开作品恢复第2章阅读位置',await jump.inputValue()===ids[1]);
  await jumpTo(ids[7]);const tools=page.getByText('作者工具 · 偏好、文学审稿、生成记录',{exact:true});await tools.click();await button('作者偏好').click();await page.getByLabel('偏好内容').fill('优先让动作表现情绪，避免直接解释主题');await button('确认并记住偏好').click();await page.getByText('偏好已确认，下次适用时自动参考。').waitFor();await page.getByText('优先让动作表现情绪，避免直接解释主题',{exact:true}).waitFor();const prefs=(await api('/author-preferences')).body;check('作者明确确认后才入偏好库',prefs.some(x=>x.status==='confirmed'&&x.project_id===p.id));await button('忽略').click();await page.getByText('本作品 · 已忽略',{exact:true}).waitFor();check('作者可忽略', (await api('/author-preferences')).body.some(x=>x.status==='ignored'));const fragment=page.getByLabel('收藏片段');await page.getByLabel('片段名称').fill('匿名风格片段');await fragment.fill('她把旧收据折好，夹进册子。');check('未确认权利前不能收藏片段',await button('收藏片段').isDisabled());await page.getByLabel('确认这是我的原文或我有权使用的片段').check();await button('收藏片段').click();await page.getByText('已收藏，仅本人可见，不会自动参考。',{exact:true}).waitFor();await page.locator('article').filter({hasText:'匿名风格片段'}).waitFor();const snippets=(await api('/author-preferences/snippets')).body;check('收藏为独立私有片段而非自动偏好',snippets.some(s=>s.title==='匿名风格片段')&&!(await api('/author-preferences')).body.some(s=>s.text.includes('旧收据折好')));await button('关闭').click();
  await jumpTo(ids[7]);await button('文学审稿').click();await button('免费规则检查').click();await page.getByText(/规则检查 · \d 处建议/).waitFor();const suggestions=page.getByRole('button',{name:'采用到本章草稿'});check('文学检查最多三处',await suggestions.count()<=3);check('文学检查未改正文',(await savedNode(ids[7])).content===chapters[7]);if(await suggestions.count()){await page.getByLabel('第1处替换建议').fill('候船廊静了下来。');await suggestions.first().click();const ed=section(ids[7]).locator('textarea').first();await ed.waitFor();check('采用仅编辑局部草稿',(await savedNode(ids[7])).content===chapters[7]&&(await ed.inputValue())!==chapters[7]);await section(ids[7]).getByRole('button',{name:'保存并同步台账',exact:true}).click();await ed.waitFor({state:'hidden',timeout:30000})}else{await button('关闭').click();throw Error('repeat case generated no rule suggestion')}
  if(!await button('生成记录').isVisible())await tools.click();await button('生成记录').click();await page.getByRole('dialog',{name:'生成记录'}).waitFor();const usage=(await api(root+'/generation-usage')).body;check('Fake 生成记录可追踪且不虚构账单',usage.totals.calls>0&&usage.totals.cost_estimate_usd===null&&usage.totals.cost_known===0);metrics.usage=usage.totals;metrics.groups=usage.groups.map(({task,calls})=>({task,calls}));await button('关闭').click();
  check('无异常控制台或网络请求',!unexpectedConsole().length&&!failedRequests.length,[...unexpectedConsole(),...failedRequests].join(' | '))
  console.log('AUTHOR_JOURNEY_METRICS '+JSON.stringify({...metrics,chapters:8,fixtureCharacters:chapters.reduce((n,x)=>n+[...x].length,0),elapsedMs:Date.now()-began,provider:'fake',literaryQuality:'not evaluated'}))
  }catch(error){console.error('author-journey failure',page.url(),(await page.locator('body').innerText()).slice(-2500),unexpectedConsole(),failedRequests);throw error}
})
