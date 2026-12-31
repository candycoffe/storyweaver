'use strict';
// Old and candidate release assets, same loopback port and synthetic DB. Author drives both using real UI.
const fs=require('node:fs'),os=require('node:os'),path=require('node:path'),net=require('node:net'),crypto=require('node:crypto'),{spawn}=require('node:child_process');
const old=path.resolve(process.argv[2]),candidate=path.resolve(process.argv[3]),out=path.resolve(process.argv[4]),deps=process.env.SW_QA_DEPS||'D:\\故事编织机';
const {chromium}=require(path.join(deps,'e2e','node_modules','playwright-core')),temp=fs.mkdtempSync(path.join(os.tmpdir(),'sw-qa-third-browser-')),control=path.join(temp,'control.txt');
const rows=[],bundles=[],logs=[];let browser,server,port,base,log='',boot=0;
const wait=ms=>new Promise(r=>setTimeout(r,ms)), free=()=>new Promise((ok,fail)=>{const s=net.createServer();s.on('error',fail);s.listen(0,'127.0.0.1',()=>{const p=s.address().port;s.close(()=>ok(p));});});
async function api(s,method='GET',body){const res=await fetch(base+'/api/v1'+s,{method,...(body===undefined?{}:{headers:{'content-type':'application/json'},body:JSON.stringify(body)})});if(!res.ok)throw Error(method+' '+s+' '+res.status);return res.json();}
async function stop(){if(server&&server.exitCode===null){const done=new Promise(r=>server.once('close',r));server.kill();await done;}logs.push(log);server=null;}
async function start(root){
 const d=path.join(temp,'dist'+(++boot));fs.cpSync(path.join(root,'frontend','dist'),d,{recursive:true});const asset=fs.readFileSync(path.join(d,'index.html'),'utf8').match(/src="\/loom\/assets\/([^"]+\.js)"/)[1];bundles.push({asset,sha256:crypto.createHash('sha256').update(fs.readFileSync(path.join(d,'assets',asset))).digest('hex')});
 const env={...process.env,PYTHONPATH:path.join(root,'backend'),SW_QA_TEST_CONTROL:control,SW_QA_FRONTEND_DIST:d,STORYWEAVER_LLM_PROVIDER:'fake',STORYWEAVER_LLM_MODEL:'fake-test',STORYWEAVER_DEEPSEEK_API_KEY:'',STORYWEAVER_MINIMAX_API_KEY:'',STORYWEAVER_DATABASE_URL:'sqlite:///'+path.join(temp,'data.db').replace(/\\/g,'/'),STORYWEAVER_UPLOAD_DIR:path.join(temp,'uploads'),STORYWEAVER_LEDGER_SYNC_INLINE:'true',STORYWEAVER_AGENT_INLINE:'true',STORYWEAVER_SUMMARY_REFRESH_ENABLED:'false',STORYWEAVER_AUTH_MODE:'local',STORYWEAVER_CONTINUATION_STRATEGY:'candidate',STORYWEAVER_CONTINUATION_CHECKS:'true',PYTHONDONTWRITEBYTECODE:'1',PYTHONIOENCODING:'utf-8'};
 log='';server=spawn(path.join(deps,'backend','.venv','Scripts','python.exe'),['-B','-m','uvicorn','third_independent_host:app','--host','127.0.0.1','--port',String(port)],{cwd:path.join(candidate,'e2e','qa'),env,windowsHide:true,stdio:['ignore','pipe','pipe']});
 server.stdout.on('data',b=>log+=b);server.stderr.on('data',b=>log+=b);
 let cfg;for(let i=0;i<120;i++){try{cfg=await api('/config');break;}catch{await wait(250);}}if(cfg?.llm_provider!=='fake')throw Error('not fake or startup failed: '+log.slice(-1400));
}
const bad='drilled massage', edit='作者修订：蓝玻璃碰响木盒，阿禾等到天亮才去敲门。';
const later=p=>p.getByRole('button',{name:'稍后继续',exact:true}),ta=p=>p.getByLabel('AI 新稿，可编辑'), cache=(p,s)=>p.evaluate(k=>Object.values(sessionStorage).some(v=>v.includes(k)),s);
async function open(p){const b=p.getByRole('button',{name:/继续试写本章|继续上次试写|恢复.*试稿|继续.*试稿|查看.*试稿/}).first();await b.waitFor();await b.click();}
async function seed(mode){
 fs.writeFileSync(control,mode);const pid=(await api('/projects','POST',{title:'跨版本缓存·'+mode})).id;
 const nid=(await api('/projects/'+pid+'/nodes','POST',{title:'合成稿',summary:'合成章节',core:'合成动作',content:''})).id;
 const p=await browser.newPage({viewport:{width:1400,height:900}});p.setDefaultTimeout(8000);
 const url=base+'/projects/'+pid+'/manuscript';await p.goto(url,{waitUntil:'networkidle'});await open(p);await ta(p).waitFor({timeout:15000});const original=await ta(p).inputValue();if(!original.includes(bad))throw Error('seeded old UI did not show real malformed fixture');
 if(mode==='recover')await ta(p).fill(edit);await wait(450);await later(p).click();await wait(180);
 const seeded=await cache(p,bad),hasEdit=await cache(p,edit);rows.push({case:mode+' old seed in ordinary UI',ok:seeded&&(mode!=='recover'||hasEdit),seeded,hasEdit});
 return {mode,nid,p,url};
}
async function migration({mode,nid,p,url}){
 await p.goto(url+'?release=third',{waitUntil:'networkidle'});const active=await p.locator('script[type=module]').first().getAttribute('src');
 if(!active.endsWith('/'+bundles[1].asset))throw Error('new JS not loaded: '+active);
 let gates=[];p.on('response',r=>{if(r.url().includes('/content:integrity'))gates.push(r.status());});
 await open(p);await p.getByText(/旧试稿未通过正文完整性检查|旧缓存中的模型原稿未通过完整性检查/).first().waitFor({timeout:12000});await wait(150);
 const dbBefore=(await api('/nodes/'+nid)).content;const hasBad=await cache(p,bad),hasEdit=await cache(p,edit),adopt=p.getByRole('button',{name:'采用并保存',exact:true}).first();
 const allow=await adopt.isVisible()&&await adopt.isEnabled();const v=await ta(p).isVisible()?await ta(p).inputValue():null;
 if(mode==='recover'){
   await later(p).click();await wait(120);await open(p);await ta(p).waitFor();const after=await ta(p).inputValue();const allowAfter=await adopt.isEnabled();
   rows.push({case:'author edit retained through second close/reopen; stale bad source discarded; explicit recheck required',ok:v===edit&&after===edit&&hasEdit&&!hasBad&&!allow&&!allowAfter&&dbBefore===''&&gates.includes(502)&&gates.includes(204),v,after,hasBad,hasEdit,allow,allowAfter,formalBefore:dbBefore,gates});
 }else{rows.push({case:'unedited legacy bad snapshot withdrawn with no visible or cached bad text and cannot adopt',ok:!allow&&v===null&&!hasBad&&dbBefore===''&&gates.includes(502),v,hasBad,allow,formalBefore:dbBefore,gates});}
}
(async()=>{try{
 port=await free();base='http://127.0.0.1:'+port+'/loom';await start(old);browser=await chromium.launch({channel:'msedge',headless:true});
 const states=[await seed('double'),await seed('recover')];await stop();await start(candidate);
 for(const s of states){try{await migration(s);}catch(e){rows.push({case:'migration '+s.mode,ok:false,error:String(e.message).slice(0,900),page:(await s.p.locator('body').innerText()).slice(-800)});}}
 await wait(150);const calls=log.match(/THIRD_INDEPENDENT_CALL/g)||[];rows.push({case:'restoring caches generated no new prose',ok:calls.length===0,generationCalls:calls.length});
 }catch(e){rows.push({case:'harness fatal',ok:false,error:String(e.stack).slice(0,1200)});}
 finally{if(browser)await browser.close();await stop();fs.mkdirSync(path.dirname(out),{recursive:true});fs.writeFileSync(out,JSON.stringify({bundles,rows},null,2),'utf8');for(const row of rows)console.log(row.ok?'PASS':'FAIL',row.case,row.error||'');console.log('RESULT',rows.filter(r=>r.ok).length,'/',rows.length);process.exitCode=rows.some(r=>!r.ok)?1:0;}
})();