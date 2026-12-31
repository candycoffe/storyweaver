'use strict';
/* Synthetic QA host below only binds 127.0.0.1. Browser receives unmodified app API responses and assets. */
const fs=require('node:fs'),os=require('node:os'),path=require('node:path'),net=require('node:net'),crypto=require('node:crypto'),{spawn}=require('node:child_process');
const root=path.resolve(process.argv[2]),out=path.resolve(process.argv[3]),deps=process.env.SW_QA_DEPS||'D:\\故事编织机';
const {chromium}=require(path.join(deps,'e2e','node_modules','playwright-core'));
const temp=fs.mkdtempSync(path.join(os.tmpdir(),'sw-qa-third-browser-')),dist=path.join(temp,'dist'),control=path.join(temp,'control.txt');
const source=process.env.SW_QA_DIST||path.join(root,'frontend','dist');
fs.cpSync(source,dist,{recursive:true});fs.writeFileSync(control,'initial');
const asset=fs.readFileSync(path.join(dist,'index.html'),'utf8').match(/src="\/loom\/assets\/([^"]+\.js)"/)?.[1];if(!asset)throw Error('expected /loom release build');
const sha256=crypto.createHash('sha256').update(fs.readFileSync(path.join(dist,'assets',asset))).digest('hex');
const good='天快亮时，阿禾把玻璃收进盒子。他听见旧钟多响了一声，决定开门后问问守钟人。', marker='阿禾把镇公所后院',rows=[];
const wait=ms=>new Promise(r=>setTimeout(r,ms));let base,server,browser,logs='';
const free=()=>new Promise((resolve,reject)=>{const s=net.createServer();s.on('error',reject);s.listen(0,'127.0.0.1',()=>{const port=s.address().port;s.close(()=>resolve(port));});});
async function api(url,method='GET',body){const r=await fetch(base+'/api/v1'+url,{method,...(body?{headers:{'content-type':'application/json'},body:JSON.stringify(body)}:{})});if(!r.ok)throw Error(r.status+' '+url);return r.json();}
async function seen(p,mark){return p.evaluate(m=>({visible:document.body.innerText.includes(m)||[...document.querySelectorAll('textarea')].some(e=>e.value.includes(m)),cached:Object.values(sessionStorage).some(s=>s.includes(m))}),mark);}
async function probe(mode){
 fs.writeFileSync(control,mode);const pid=(await api('/projects','POST',{title:'第三次独立验证 '+mode})).id,nid=(await api('/projects/'+pid+'/nodes','POST',{title:'独立合成钟楼',summary:'新建合成单章',core:'修钟来由',content:''})).id;
 const p=await browser.newPage({viewport:{width:1400,height:900}});p.setDefaultTimeout(10000);
 try{
 await p.goto(base+'/projects/'+pid+'/manuscript',{waitUntil:'networkidle'});
 await p.getByRole('button',{name:'继续试写本章',exact:true}).click();
 const mark=mode==='normal'||mode==='cancel'||mode==='semantic'?'天快亮时':marker;
 await p.waitForFunction(m=>document.body.innerText.includes(m)||Array.from(document.querySelectorAll('textarea')).some(t=>t.value.includes(m)),mark,{timeout:12000});
 const streamingObserved=await seen(p,mark);
 if(mode==='cancel')await p.getByRole('button',{name:'停止生成',exact:true}).click();
 let observedReset=false,resetState=null;
 if(mode==='recover'||mode==='double'){
   const until=Date.now()+4500;
   for(;Date.now()<until;){const snap=await p.locator('body').innerText();if(snap.includes('已撤下旧预览')){observedReset=true;resetState=await seen(p,marker);break;}if(await p.getByLabel('AI 新稿，可编辑').isVisible())break;await wait(60);}
 }
 const until=Date.now()+11000;for(;Date.now()<until;){if(!await p.getByRole('button',{name:'停止生成',exact:true}).isVisible())break;await wait(100);}
 const ta=p.getByLabel('AI 新稿，可编辑');const value=await ta.isVisible()?await ta.inputValue():null;
 const adopt=p.getByRole('button',{name:'采用并保存',exact:true}).first();const enabled=await adopt.isVisible()&&await adopt.isEnabled();
 const markerState=await seen(p,marker);const body=await p.locator('body').innerText();const db=(await api('/nodes/'+nid)).content;
 const flags={streamingObserved,observedReset,resetState,oldAtEnd:markerState,editable:value!==null,exactFinal:value===good,adoptEnabled:enabled,formalUnchanged:db==='',errorClear:/不可采用|生成失败|模型返回异常|失败|异常文本|异常字符|无效字符|异常片段/.test(body),cancelClear:/生成已停止|未完成片段未写入|生成中断/.test(body),tail:body.slice(-390)};
 const purge=observedReset&&!resetState?.visible&&!resetState?.cached&&!markerState.visible&&!markerState.cached;
 const semanticIncomplete=body.includes('语义审核未完成')&&body.includes('未完成不等于通过');const falsePass=body.includes('语义体检：通过')||body.includes('体检：未发现明显问题');flags.semanticIncomplete=semanticIncomplete;flags.falsePass=falsePass;flags.semanticProviderInterrupted=logs.includes('INDEPENDENT_SEMANTIC_INCOMPLETE');
 const ok=mode==='semantic'?(db===''&&streamingObserved.visible&&flags.semanticProviderInterrupted&&semanticIncomplete&&!falsePass&&value===good):db===''&&streamingObserved.visible&&(mode==='normal'?value===good:mode==='recover'?purge&&value===good:mode==='double'?purge&&value===null&&!enabled&&flags.errorClear:value===null&&!enabled&&flags.cancelClear);
 rows.push({mode,ok,...flags});console.log(mode,ok,JSON.stringify(flags));
 }finally{await p.close();}
}
(async()=>{try{
 const port=await free();base='http://127.0.0.1:'+port+'/loom';
 const env={...process.env,PYTHONPATH:path.join(root,'backend'),SW_QA_TEST_CONTROL:control,SW_QA_FRONTEND_DIST:dist,STORYWEAVER_LLM_PROVIDER:'fake',STORYWEAVER_LLM_MODEL:'fake-test',STORYWEAVER_DEEPSEEK_API_KEY:'',STORYWEAVER_MINIMAX_API_KEY:'',STORYWEAVER_DATABASE_URL:'sqlite:///'+path.join(temp,'data.db').replace(/\\/g,'/'),STORYWEAVER_UPLOAD_DIR:path.join(temp,'uploads'),STORYWEAVER_LEDGER_SYNC_INLINE:'true',STORYWEAVER_AGENT_INLINE:'true',STORYWEAVER_SUMMARY_REFRESH_ENABLED:'false',STORYWEAVER_AUTH_MODE:'local',STORYWEAVER_CONTINUATION_STRATEGY:'candidate',STORYWEAVER_CONTINUATION_CHECKS:'true',PYTHONDONTWRITEBYTECODE:'1',PYTHONIOENCODING:'utf-8'};
 server=spawn(path.join(deps,'backend','.venv','Scripts','python.exe'),['-B','-m','uvicorn','third_independent_host:app','--host','127.0.0.1','--port',String(port)],{cwd:__dirname,env,windowsHide:true,stdio:['ignore','pipe','pipe']});
 server.stdout.on('data',b=>logs+=b);server.stderr.on('data',b=>logs+=b);
 let cfg;for(let i=0;i<100;i++){try{cfg=await api('/config');break;}catch{await wait(250);}}if(cfg?.llm_provider!=='fake')throw Error('preflight failed: '+logs.slice(-1400));
 browser=await chromium.launch({channel:'msedge',headless:true});
 for(const mode of ['recover','double','normal','cancel','semantic']){try{await probe(mode);}catch(e){rows.push({mode,ok:false,harness_error:String(e.message).slice(0,750)});}}
 await wait(3000);
 const calls=[...logs.matchAll(/THIRD_INDEPENDENT_CALL\s+(\w+)\s+(\d+)/g)].map(m=>[m[1],Number(m[2])]);const exp={recover:2,double:2,normal:1,cancel:1,semantic:1};
 rows.push({mode:'bounds',ok:Object.entries(exp).every(([k,n])=>calls.filter(m=>m[0]===k).length===n),calls});
 }catch(e){rows.push({mode:'fatal',ok:false,harness_error:String(e.stack).slice(0,1100),serverTail:logs.slice(-1600)});}
 finally{if(browser)await browser.close();if(server)server.kill();fs.mkdirSync(path.dirname(out),{recursive:true});fs.writeFileSync(out,JSON.stringify({root,asset,sha256,rows},null,2));console.log('RESULT',rows.filter(r=>r.ok).length,'/',rows.length);process.exitCode=rows.some(x=>!x.ok)?1:0;}
})();