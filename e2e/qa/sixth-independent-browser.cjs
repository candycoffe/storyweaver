'use strict';
/* Test runner for our isolated application checkout only, not a user's browsing session. */
const fs=require('node:fs'),os=require('node:os'),path=require('node:path'),net=require('node:net'),crypto=require('node:crypto'),{spawn}=require('node:child_process');
const root=path.resolve(process.argv[2]),out=path.resolve(process.argv[3]),deps=process.env.SW_QA_DEPS||'D:\\故事编织机';
const {chromium}=require(path.join(deps,'e2e','node_modules','playwright-core'));
const temp=fs.mkdtempSync(path.join(os.tmpdir(),'sw06-independent-browser-')),dist=path.join(temp,'dist'),control=path.join(temp,'control.txt');
const source=process.env.SW_QA_DIST||path.join(root,'frontend','dist');
fs.cpSync(source,dist,{recursive:true});fs.writeFileSync(control,'initial');
const asset=fs.readFileSync(path.join(dist,'index.html'),'utf8').match(/src="\/loom\/assets\/([^"]+\.js)"/)?.[1];if(!asset)throw Error('expected /loom release build');
const sha256=crypto.createHash('sha256').update(fs.readFileSync(path.join(dist,'assets',asset))).digest('hex');
const BODY='陆遥在河堤。方宁没到码头。有人说陈禾与钟林是朋友。假如灯塔倾倒，归人会迷路。';
const rows=[];let base,server,browser,logs='';
const wait=ms=>new Promise(r=>setTimeout(r,ms));
const free=()=>new Promise((resolve,reject)=>{const s=net.createServer();s.on('error',reject);s.listen(0,'127.0.0.1',()=>{const port=s.address().port;s.close(()=>resolve(port));});});
async function api(url,method='GET',body){const r=await fetch(base+'/api/v1'+url,{method,...(body?{headers:{'content-type':'application/json'},body:JSON.stringify(body)}:{})});if(!r.ok)throw Error(r.status+' '+url);return r.json();}
const but=(p,name)=>p.getByRole('button',{name,exact:true}).first();
async function probe(mode,route){fs.writeFileSync(control,mode);const initial=route==='quick'?'':'旧正文。';const pid=(await api('/projects','POST',{title:'SW02 UI synthetic '+mode+' '+route})).id;const nid=(await api('/projects/'+pid+'/nodes','POST',{title:'独立合成章',summary:'合成四种语义',core:'测试',content:initial})).id;const p=await browser.newPage({viewport:{width:1400,height:900}});p.setDefaultTimeout(7500);const flags={mode,route};const observed=[];p.on('response',r=>{if(r.request().method()==='PATCH'&&r.url().includes('/api/v1/nodes/'+nid))observed.push(r.status())});try{
 await p.goto(base+'/projects/'+pid+(route==='tree-rewrite'?'/tree?node='+nid:'/manuscript'),{waitUntil:'networkidle'});
 if(route==='quick'){await but(p,'继续试写本章').click();await p.getByLabel('AI 新稿，可编辑').waitFor({state:'visible'});flags.draft=await p.getByLabel('AI 新稿，可编辑').inputValue();await but(p,'采用并保存').click();}
 else {await but(p,route==='tree-rewrite'?'AI 重新起草':'AI 重写本章').click();const direct=but(p,'直接起草').or(but(p,'跳过方向直接起草')).first();await direct.click();await p.getByLabel('AI 新稿，可编辑').waitFor({state:'visible'});flags.draft=await p.getByLabel('AI 新稿，可编辑').inputValue();await but(p,'替换到正文').click();await but(p,'保存并同步台账').click();}
 for(let i=0;i<60&&!observed.length;i++)await wait(100);
 await wait(450);
 flags.initial=initial;flags.statuses=observed;flags.formal=(await api('/nodes/'+nid)).content;flags.body=(await p.locator('body').innerText()).slice(-2400);
 flags.falseSyncToast=flags.body.includes('正文与台账已同步');flags.wrongConfigHint=flags.body.includes('请检查模型配置');flags.partialVisible=/部分同步|跳过 3 条/.test(flags.body);
 if(mode==='wrong-evidence'){flags.correctHint=/原文证据|原文不存在该证据/.test(flags.body);flags.canBackground=flags.body.includes('后台同步');flags.ok=flags.draft===BODY&&flags.formal===initial&&flags.statuses.includes(502)&&flags.correctHint&&!flags.wrongConfigHint&&flags.canBackground;}
 else {const jobs=(await api('/projects/'+pid+'/ledger:sync-jobs?include_finished=true')).jobs;flags.jobs=jobs.map(j=>({status:j.status,skipped:j.skipped,uncertain:j.result?.uncertain_skipped}));flags.ok=flags.draft===BODY&&flags.formal===BODY&&flags.statuses.includes(200)&&flags.jobs.length===1&&flags.jobs[0].status==='partial'&&flags.jobs[0].skipped===3&&flags.partialVisible&&!flags.falseSyncToast&&!flags.wrongConfigHint;
   await p.goto(base+'/projects/'+pid+'/ledger',{waitUntil:'networkidle'});flags.ledgerBody=(await p.locator('body').innerText()).slice(-2400);flags.explanation=flags.ledgerBody.includes('否定、转述、计划或推测未写入台账');flags.ok=flags.ok&&flags.explanation;}
 }catch(e){flags.ok=false;flags.error=String(e.message).slice(0,700);flags.bodyAtError=(await p.locator('body').innerText().catch(()=>'' )).slice(-1600)}finally{rows.push(flags);await p.close();}}
(async()=>{try{const port=await free();base='http://127.0.0.1:'+port+'/loom';const env={...process.env,PYTHONPATH:path.join(root,'backend'),SW_QA_TEST_CONTROL:control,SW_QA_FRONTEND_DIST:dist,STORYWEAVER_LLM_PROVIDER:'fake',STORYWEAVER_LLM_MODEL:'fake-test',STORYWEAVER_DEEPSEEK_API_KEY:'',STORYWEAVER_MINIMAX_API_KEY:'',STORYWEAVER_DATABASE_URL:'sqlite:///'+path.join(temp,'data.db').replace(/\\/g,'/'),STORYWEAVER_UPLOAD_DIR:path.join(temp,'uploads'),STORYWEAVER_LEDGER_SYNC_INLINE:'true',STORYWEAVER_AGENT_INLINE:'true',STORYWEAVER_SUMMARY_REFRESH_ENABLED:'false',STORYWEAVER_AUTH_MODE:'local',STORYWEAVER_CONTINUATION_STRATEGY:'candidate',STORYWEAVER_CONTINUATION_CHECKS:'true',PYTHONDONTWRITEBYTECODE:'1',PYTHONIOENCODING:'utf-8'};
 server=spawn(path.join(deps,'backend','.venv','Scripts','python.exe'),['-B','-m','uvicorn','sixth_independent_host:app','--host','127.0.0.1','--port',String(port)],{cwd:__dirname,env,windowsHide:true,stdio:['ignore','pipe','pipe']});server.stdout.on('data',d=>logs+=d);server.stderr.on('data',d=>logs+=d);let cfg;for(let i=0;i<100;i++){try{cfg=await api('/config');break;}catch{await wait(250);}}if(cfg?.llm_provider!=='fake')throw Error('Fake preflight failed');
 browser=await chromium.launch({channel:'msedge',headless:true});for(const [mode,route] of [['mixed','quick'],['mixed','rewrite'],['mixed','tree-rewrite'],['wrong-evidence','rewrite'],['wrong-evidence','tree-rewrite']])await probe(mode,route);
 }catch(e){rows.push({mode:'fatal',ok:false,error:String(e.message).slice(0,600),logs:logs.slice(-1000)});}finally{if(browser)await browser.close();if(server)server.kill();const evidence={asset,sha256,rows,calls:[...logs.matchAll(/SW06_INDEPENDENT_LEDGER\s+(\S+)/g)].map(m=>m[1])};fs.writeFileSync(out,JSON.stringify(evidence,null,2));console.log(JSON.stringify(rows.map(r=>({mode:r.mode,route:r.route,ok:r.ok,reason:r.error,partial:r.partialVisible,explanation:r.explanation,wrongConfigHint:r.wrongConfigHint,falseSyncToast:r.falseSyncToast})),null,2));process.exitCode=rows.some(r=>!r.ok)?1:0}})();

