'use strict';
// NORMAL author workflows on a fresh guest's synthetic projects only; no privileged routes, configs, load, fault injection, or deploy.
// Won't change production unless exact release JS hash observed AND explicit RELEASE_CONFIRMED argument supplied.
const fs=require('node:fs'),path=require('node:path'),crypto=require('node:crypto'),{chromium}=require(path.join('D:\\故事编织机','e2e','node_modules','playwright-core'));
const out=path.resolve(process.argv[2]),expected=String(process.argv[3]||'').toLowerCase(),goLive=process.argv[4]==='RELEASE_CONFIRMED',base='https://cuijincheng.cn/loom',rows=[],owned=[],report={started:new Date().toISOString(),rows,owned};
if(!goLive||!/^[a-f0-9]{64}$/.test(expected))throw Error('release guard absent; no access attempted');
let b,ctx;
const wait=ms=>new Promise(ok=>setTimeout(ok,ms));
function save(){fs.mkdirSync(path.dirname(out),{recursive:true});fs.writeFileSync(out,JSON.stringify(report,null,2),'utf8');}
function record(id,name,ok,actual){rows.push({id,name,ok,actual});console.log(ok?'PASS':'FAIL',id,name,JSON.stringify(actual).slice(0,330));save();}
async function test(id,name,fn){try{await fn()}catch(e){record(id,name,false,{reason:String(e.message).slice(0,330)});}}
async function http(s,m='GET',body){const r=await ctx.request.fetch(base+'/api/v1'+s,{method:m,data:body,timeout:160000,headers:{origin:'https://cuijincheng.cn',referer:base+'/'}});const text=await r.text();let data;try{data=JSON.parse(text);}catch{data=text;}return {status:r.status(),data};}
async function api(s,m='GET',body){const r=await http(s,m,body);if(r.status<200||r.status>=300)throw Error(m+' '+s+' '+r.status+' '+JSON.stringify(r.data).slice(0,210));return r.data;}
async function project(label){const p=await api('/projects','POST',{title:'DOT-QA-三版-'+label+'-'+new Date().toISOString().slice(11,19),inspiration:'独立验收的虚构短篇，不含真人作品。'});owned.push(p.id);save();return '/projects/'+p.id;}
async function node(pr,title,content,parent_id=null,extra={}){if(!owned.includes(pr.split('/')[2]))throw Error('not synthetic');return api(pr+'/nodes','POST',{title,summary:'合成故事场景',core:'发现新的物件',content,parent_id,...extra});}
async function pg(){const p=await ctx.newPage();p.setDefaultTimeout(10000);return p;}
const field=(p,n)=>p.getByRole('textbox',{name:n,exact:true}).first(),btn=(p,n)=>p.getByRole('button',{name:n,exact:true}).first();
async function nav(p,path,tab){await p.goto(base+path+'/'+tab,{waitUntil:'domcontentloaded',timeout:40000});}
const old='阿禾把蓝色玻璃收进了盒子。', replacement='阿禾将蓝玻璃藏进木盒。', original=old+'\n\n　　窗下的旧钟响了七声。\n阿禾问：“有人来过吗？”\n\n纸上还画着一片叶子🌿。';
function digest(s){return crypto.createHash('sha256').update(s,'utf8').digest('hex');}
async function realAgent(pr,n){
 const id=n.id,request= '请先读取本章当前原文。只把本章首句“'+old+'”替换为“'+replacement+'”，其余正文逐字保持不变。请创建一份等待我确认的正文提案，不要直接保存。';
 const cc=await api(pr+'/agent/conversations','POST',{title:'第三版独立验收一次定点改写'}), prefix=pr+'/agent',key='qa-third-'+crypto.randomUUID();
 const job=await api(prefix+'/conversations/'+cc.id+'/turns','POST',{goal:request,node_id:id,scope:'target_path',author_pins:[],author_excludes:[],idempotency_key:key});
 report.agent={project:pr.split('/')[2],node:id,conversation:cc.id,run:job.run_id};save();
 let run;for(let i=0;i<48;i++){run=await api(prefix+'/runs/'+job.run_id);if(run.proposals?.length||['failed','completed','cancelled','waiting_user','waiting_approval'].includes(run.status))break;await wait(4000);}
 const proposal=run.proposals?.[0],proposed=proposal?.payload?.content,exact=proposed===replacement+original.slice(old.length),before=(await api('/nodes/'+id)).content;
 const safe=run.proposals?.length===1&&proposal.target_id===id&&exact&&before===original;const action=proposal?.action;
 let applied=null,after=before;if(safe){applied=await http(prefix+'/proposals/'+proposal.id+':apply','POST',{idempotency_key:'agent-apply-'+proposal.id});after=(await api('/nodes/'+id)).content;}
 report.agent.proposal=proposal?.id||null;report.agent.status=run.status;save();
 record('SW-12','真实 Agent 按作者目标生成单一逐字提案，人工批准后正式保存',safe&&applied?.status===200&&after===proposed,{status:run.status,proposalCount:run.proposals?.length,action,tools:(run.steps||[]).map(s=>s.tool_name).filter(Boolean),sourceSameBefore:before===original,outsideFirstSentenceEqual:typeof proposed==='string'&&proposed.slice(replacement.length)===original.slice(old.length),exact,firstLine:proposed?.split('\n')[0],expectedSHA:digest(replacement+original.slice(old.length)),actualSHA:typeof proposed==='string'?digest(proposed):null,applyStatus:applied?.status||null,readbackMatches:after===proposed,error:run.error_code||null});
 record('SW-02','正常、由作者确认的正文提案保存后重新读取（正向路径）',safe&&applied?.status===200&&after===proposed,{via:'agent proposal approval; not ledger rejection recovery',saved:after===proposed});
}
async function shotChecks(pr,root){
 const a=await node(pr,'分支甲','青石门上只刻着北岭星图。',root.id),c=await node(pr,'分支乙','赤砂港口只挂着潮铃。',root.id), select=id=>api('/nodes/'+id+'/select','POST',{});
 const mk=(id,label)=>api(pr+'/shots','POST',{node_id:id,narration:label+'旁白',visual_description:label+'画面',shot_type:'中景',angle:'平视',camera_motion:'固定',lighting:'侧光',composition:'三分',mood:'平静',beat:'establish',start_state:'开始',end_state:'结束',positive_prompt:label+'正向'});
 await select(a.id);const common=await mk(root.id,'共同钟楼镜'),aa=await mk(a.id,'只见北岭星图');await select(c.id);const bb=await mk(c.id,'只见赤砂潮铃');
 const va=await api(pr+'/shots?current_path=true&expected_active_leaf='+c.id);record('SW-09','正常选择的节拍写入并读回',bb.beat==='establish'&&va.items.some(x=>x.id===bb.id&&x.beat==='establish'),{beat:bb.beat,scope:'real accepted enum; invalid enum tested offline'});
 const outputs=[];
 for(const [n,yes,no] of [[c,'只见赤砂潮铃','只见北岭星图'],[a,'只见北岭星图','只见赤砂潮铃']]){
 await select(n.id);const md=await http(pr+'/export?format=md'), preview=await http(pr+'/export/preview');const sel=await api(pr+'/shots?current_path=true&expected_active_leaf='+n.id);
 outputs.push({md:md.status,preview:preview.status,mdOwn:typeof md.data==='string'&&md.data.includes(yes),mdNotSibling:typeof md.data==='string'&&!md.data.includes(no),previewOwn:typeof preview.data==='string'&&preview.data.includes(yes),previewNotSibling:typeof preview.data==='string'&&!preview.data.includes(no),ids:sel.items.map(x=>x.id),leaf:n.id});
 }
 record('SW-14','两个真实合成兄弟分支来回切换，导出预览/正式MD只含对应镜头',outputs.every(x=>x.md===200&&x.preview===200&&x.mdOwn&&x.mdNotSibling&&x.previewOwn&&x.previewNotSibling),{outputs});
 await select(c.id);const ass=await api('/shots/'+bb.id+'/prompt:assemble','POST',{});const changed=await api('/shots/'+bb.id,'PATCH',{visual_description:'只有这一镜新的青石纹理'});const cur=(await api(pr+'/shots')).items.find(x=>x.id===bb.id);
 const ec=await api(pr+'/export/check');const mdAfter=await http(pr+'/export?format=md');const blocked=mdAfter.status>=400;
 const oldPrompt=ass.positive_prompt||'',mixed=typeof mdAfter.data==='string'&&oldPrompt&&mdAfter.data.includes(oldPrompt)&&mdAfter.data.includes('只有这一镜新的青石纹理');
 record('SW-07','修改画面后正式导出不再混用旧提示',!!cur&&(cur.prompt_stale===true||cur.positive_prompt!==oldPrompt)&&!mixed,{stale:cur?.prompt_stale,officialDownloadStatus:mdAfter.status,oldNewMixed:!!mixed,blocked,exportErrors:ec.errors?.length??null});
}
async function setupUI(pr){
 const a=await pg(),b=await pg();try{await nav(a,pr,'setup');await nav(b,pr,'setup');await field(a,'标题').fill('DOT-QA-三版-双标签设置');await field(b,'灵感 / 一句话故事').fill('合成设置乙：小镇钟楼。');
 async function saveOne(p){let w=p.waitForResponse(r=>r.request().method()==='PATCH'&&r.url().includes('/api/v1/'));await btn(p,'保存').click();return (await w).status();}
 const aStatus=await saveOne(a),bStatus=await saveOne(b),result=await api(pr),text=await b.locator('body').innerText();
 record('SW-03','双标签编辑不同设置字段不会静默覆盖先保存值',aStatus===200&&result.title==='DOT-QA-三版-双标签设置'&&(result.inspiration==='合成设置乙：小镇钟楼。'||bStatus===409&&/冲突|已变化|重新加载|更新/.test(text)),{aStatus,bStatus,title:result.title,idea:result.inspiration});
 }finally{await a.close();await b.close();}}
async function visualUI(pr){await api(pr+'/setting-items','POST',{type:'character',name:'虚构守钟人',description:'旧蓝衣'});const p=await pg();try{await nav(p,pr,'bible');await field(p,'描述').fill('作者未保存的绿色披风');let dialog=false;p.on('dialog',async d=>{dialog=true;await d.dismiss();});await p.getByRole('link',{name:'正文',exact:true}).first().click();await wait(350);
 if(!await field(p,'描述').isVisible())await p.getByRole('link',{name:'视觉设定',exact:true}).first().click();
 const value=await field(p,'描述').inputValue().catch(()=>null);record('SW-06','视觉卡尚未保存时切换页面，作者编辑能保留或明确拦截',dialog||value==='作者未保存的绿色披风',{dialog,recovered:value==='作者未保存的绿色披风'});}finally{await p.close();}}
async function counterUI(pr,n){await api('/nodes/'+n.id+'/select','POST',{});const p=await pg();try{await nav(p,pr,'manuscript');await btn(p,'编辑').click();await field(p,n.title+'正文').fill('甲\n\n乙🌙');await p.getByText(/发现本地草稿/).first().waitFor();const text=await p.locator('body').innerText();const reading=text.match(/第 1 章 ·\s*(\d+)\s*字/)?.[1],draft=text.match(/(\d+)\s*字\s*·\s*(?:比正式|少|多)/)?.[1],explicit=/码点|含空白|字符总数/.test(text);record('SW-08','实编辑中文+换行+emoji，阅读/草稿字数口径',reading!==undefined&&draft!==undefined&&(reading===draft||explicit),{reading,draft,explicit});}finally{await p.close();}}
async function outlineUI(){const pr=await project('大纲'),root=await node(pr,'根章','空港出发。');const outline=await api(pr+'/outline','PUT',{items:[{text:'开端'},{text:'待解绑'}]});const child=await node(pr,'唯一解绑章','黄昏返航。',root.id,{outline_item_id:outline.items[1].id});await api('/nodes/'+child.id+'/select','POST',{});const p=await pg();try{await nav(p,pr,'outline');await field(p,'第 2 条大纲').waitFor();const before=await p.locator('body').innerText();if(!before.includes('已写 1 个节点')||!before.includes('唯一解绑章'))throw Error('visible before-state not established');p.on('dialog',d=>d.accept());await btn(p,'删除第 2 条').click();await btn(p,'保存').click();await p.getByText(/大纲已保存/).first().waitFor();const line=(await p.locator('body').innerText()).split('\n').find(x=>x.includes('当前路径上还没有归属'));const actual=(await api(pr+'/tree')).nodes.find(x=>x.id===child.id);record('SW-13','删除自己的合成大纲绑定后即时刷新未归属',!actual.outline_item_id&&line?.includes('唯一解绑章'),{line,actualBinding:actual.outline_item_id});}finally{await p.close();}}
async function continuity(){const pr=await project('一致性');await api(pr,'PATCH',{story_bible:{logline:'白塔故事',characters:'霁禾、卫澜',world:'青屿港',rules:'青屿港白塔只在凌晨三点二十报时，其他时间不能报时。',tone:'现实主义',ending_direction:'开放'}});
 const a=await node(pr,'第一章','凌晨三点二十，青屿港的白塔准时报时。霁禾亲自来到青屿港白塔门前，迈进门内。卫澜亲手拿着绿灯和潮汐旧册，站在白塔内。潮汐表上印着春潮木签，由霁禾持有。霁禾将潮汐表收进袋里。'),n=await node(pr,'第二章','',a.id);await api('/nodes/'+n.id+'/select','POST',{});
 const facts=[['character','霁禾','location','青屿港白塔内'],['character','卫澜','location','白塔内'],['prop','绿灯','holder','卫澜'],['prop','潮汐旧册','holder','卫澜']];
 for(const [subject_type,subject_name,predicate,value] of facts)await api(pr+'/ledger:update','POST',{kind:'fact',node_id:a.id,data:{subject_type,subject_name,predicate,value}});
 const ledger=await api(pr+'/ledger'), f=ledger.facts||[];record('SW-04','人工建账后事实可读回（不是自动抽取旧词/无证据的负例）',facts.every(x=>f.some(y=>y.subject_name===x[1]&&y.value===x[3])),{confirmedOwnFacts:f.map(x=>[x.subject_name,x.predicate,x.value]).slice(0,8)});
 const ret=await http('/nodes/'+n.id+'/content:audit','POST',{content:'霁禾一生从未去过青屿港，更未见过白塔。卫澜一生从未持有绿灯，也从未持有潮汐旧册。青屿港的白塔只在正午报时，从不在凌晨三点二十报时。'});const cs=ret.data?.conflicts||[], c=JSON.stringify(cs);
 record('SW-05','一次实时审核，显式设定矛盾分别定位且不将审核结果当正式文本',ret.status===200&&cs.filter(x=>x.rule_id==='history.absolute_denial').length>=3&&cs.some(x=>x.rule_id==='world.fixed_rule_denial')&&['白塔','卫澜','霁禾','绿灯','潮汐旧册'].every(x=>c.includes(x))&&(await api('/nodes/'+n.id)).content==='',{status:ret.status,conflicts:cs.map(x=>({message:x.message||x.reason||x.detail||x.note,rule:x.code||x.rule_id,excerpt:x.excerpt,source:x.ledger_entry,suggestion:x.suggestion})),quality:ret.data?.quality&&{semantic:ret.data.quality.semantic,review_complete:ret.data.quality.review_complete,windows_verified:ret.data.quality.window_verified}});
}
(async()=>{try{
 b=await chromium.launch({channel:'msedge',headless:true});ctx=await b.newContext({viewport:{width:1400,height:900}});
 const html=await ctx.request.get(base+'/'),text=await html.text();const js=text.match(/src="(\/loom\/assets\/[^"]+\.js)"/)?.[1];if(!js)throw Error('no entry asset; no writes');const asset=await ctx.request.get(new URL(js,base).href),actual=crypto.createHash('sha256').update(await asset.body()).digest('hex');
 report.release={asset:js,actual,expected};save();if(actual!==expected)throw Error('release SHA not observed; no test writes');
 const me=await api('/auth/me');if(!me.user){if(!me.site?.guest_enabled)throw Error('guest login unavailable; stop');await api('/auth/guest','POST',{});}else throw Error('unexpected pre-existing identity on fresh browser; stop');
 const own=await api('/auth/me');if(own.user?.role!=='guest')throw Error('not isolated guest; stop');report.guestVerified=true;save();
 const pr=await project('独立Agent与分支'),r=await node(pr,'开场',original);await api('/nodes/'+r.id+'/select','POST',{});
 await test('SW-12','正常真实 Agent 定点改写',()=>realAgent(pr,r));
 await test('SW-03','双标签设置',()=>setupUI(pr));await test('SW-06','视觉草稿',()=>visualUI(pr));await test('SW-08','中文计数',()=>counterUI(pr,r));await test('SW-07/09/14','分镜/分支/导出',()=>shotChecks(pr,r));await test('SW-13','大纲绑定刷新',outlineUI);await test('SW-04/05','合成事实与普通审核',continuity);
 }catch(e){record('ENV','environment guard or function failure',false,{message:String(e.message).slice(0,420)});}
 finally{if(b)await b.close();report.finished=new Date().toISOString();save();console.log('RESULT',rows.filter(x=>x.ok).length,'/',rows.length);process.exitCode=rows.some(x=>!x.ok)?1:0;}
})();