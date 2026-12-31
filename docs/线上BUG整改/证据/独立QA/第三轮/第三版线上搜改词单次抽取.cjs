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
(async()=>{try{
 b=await chromium.launch({channel:'msedge',headless:true});ctx=await b.newContext({viewport:{width:1400,height:900}});
 const html=await ctx.request.get(base+'/'),text=await html.text();const js=text.match(/src="(\/loom\/assets\/[^"]+\.js)"/)?.[1];if(!js)throw Error('no entry asset; no writes');const asset=await ctx.request.get(new URL(js,base).href),actual=crypto.createHash('sha256').update(await asset.body()).digest('hex');
 report.release={asset:js,actual,expected};save();if(actual!==expected)throw Error('release SHA not observed; no test writes');
 const me=await api('/auth/me');if(!me.user){if(!me.site?.guest_enabled)throw Error('guest login unavailable; stop');await api('/auth/guest','POST',{});}else throw Error('unexpected pre-existing identity on fresh browser; stop');
 const own=await api('/auth/me');if(own.user?.role!=='guest')throw Error('not isolated guest; stop');report.guestVerified=true;save();
 const pr=await project('旧名替换单次抽取'),pid=pr.split('/')[2],before='桑榆持有潮汐表。潮汐表上印着青铜鱼印。桑榆在木桌前把潮汐表收进蓝布袋，然后锁上门。',previous='青铜鱼印',fresh='春潮木签',after=before.replace(previous,fresh);
 const n=await node(pr,'旧章名仍提青铜鱼印',before,null,{summary:'曾有人问起青铜鱼印，如今以正文为准。'});await api('/nodes/'+n.id+'/select','POST',{});
 const check=await api(pr+'/search/preview','POST',{find:previous,replace:fresh,node_ids:[n.id]});const it=check.items.find(y=>y.node_id===n.id);
 if(!it||it.hits!==1||it.content_after!==after)throw Error('replace preview did not match exactly one requested own occurrence');
 const applied=await api(pr+'/search/replace','POST',{find:previous,replace:fresh,items:[{node_id:n.id,before_hash:it.before_hash,expected_hits:1}]});
 const item=applied.items?.find(y=>y.node_id===n.id), target=await api('/nodes/'+n.id);if(target.content!==after||target.title.indexOf(previous)<0)throw Error('formal content/surviving old chapter title precondition differs');
 let jobId=item?.ledger_job_id,job=null,jobs;
 for(let i=0;i<20;i++){jobs=(await api(pr+'/ledger:sync-jobs?include_finished=true')).jobs||[];job=jobId?jobs.find(x=>x.id===jobId):jobs.find(x=>x.node_id===n.id&&x.content_hash===target.content_hash);if(job&&!jobId)jobId=job.id;
 if(job&&['succeeded','partial','failed','cancelled'].includes(job.status))break;await wait(3000);}
 const facts=(await api(pr+'/ledger')).facts||[],confirmed=facts.filter(x=>x.source==='confirmed_text'&&x.status==='active'),newEvidence=confirmed.filter(x=>String(x.evidence||'').includes(fresh)),badRows=confirmed.filter(x=>(x.value||'').includes(previous)||(x.subject_name||'').includes(previous));
 report.extract={project:pid,chapter:n.id,batch:applied.batch_id,job:jobId,status:job?.status??null,attempts:job?.attempts??null,last_error_code:job?.last_error_code??null};
 // A valid empty/partial outcome is not evidence of a successful positive extraction.
 record('SW-04','真实搜索替换并跟踪此次抽取，旧名字只留在标题/摘要不带入已确认事实',!!job&&['succeeded','partial'].includes(job.status)&&badRows.length===0,{...report.extract,realBodyChanged:target.content===after,titleStillContainsOld:target.title.includes(previous),positiveNewEvidence:newEvidence.length,confirmedCount:confirmed.length,rejectedOldConfirmed:badRows.length===0,observed:facts.map(x=>({subject:x.subject_name,value:x.value,source:x.source,evidence:x.evidence})).slice(0,8),note:newEvidence.length?'获得含新词且有文本引用的确认记录。':'不声称有按新词成功提取的正例；只报告此次已观察的接受/拒绝与状态。'});
  }catch(e){record('ENV','environment guard or function failure',false,{message:String(e.message).slice(0,420)});}
 finally{if(b)await b.close();report.finished=new Date().toISOString();save();console.log('RESULT',rows.filter(x=>x.ok).length,'/',rows.length);process.exitCode=rows.some(x=>!x.ok)?1:0;}
})();