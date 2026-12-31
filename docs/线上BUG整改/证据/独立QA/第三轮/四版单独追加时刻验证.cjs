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
 const pr=await project('时间规则扩展'),pid=pr.split('/')[2],rule='白塔每天固定三点二十报时。',draft='白塔只在正午报时，从不在三点二十报时。';
 await api(pr,'PATCH',{story_bible:{logline:'小镇钟声',characters:'守钟人',world:'港城有一座白塔。',rules:rule,tone:'现实主义',ending_direction:'开放'}});
 const first=await node(pr,'钟声','白塔在三点二十报时。钟楼看守人把钥匙收进衣袋。'),n=await node(pr,'天亮','',first.id);
 await api('/nodes/'+n.id+'/select','POST',{});const q=await http('/nodes/'+n.id+'/content:audit','POST',{content:draft}), obj=q.data, cs=(obj.conflicts||[]).filter(x=>x.rule_id==='world.fixed_rule_denial');
 const clean=(await api('/nodes/'+n.id)).content==='';
 record('SW-05','四版新增：明确“每天固定”但缺少凌晨字样，作者稿字面否定同一时刻，单条规则定位且不写入',q.status===200&&cs.length===1&&cs[0].excerpt===draft&&cs[0].ledger_entry===rule&&clean,{project:pid,rule,draft,status:q.status,formalUnchanged:clean,result:cs.map(x=>({rule:x.rule_id,source:x.ledger_entry,excerpt:x.excerpt,suggestion:x.suggestion})),semantic:obj.quality?.semantic,reviewComplete:obj.quality?.review_complete,notes:obj.quality?.notes});
 }catch(e){record('ENV','environment guard or function failure',false,{message:String(e.message).slice(0,420)});}
 finally{if(b)await b.close();report.finished=new Date().toISOString();save();console.log('RESULT',rows.filter(x=>x.ok).length,'/',rows.length);process.exitCode=rows.some(x=>!x.ok)?1:0;}
})();