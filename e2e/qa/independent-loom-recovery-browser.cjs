'use strict';
const fs=require('node:fs'),os=require('node:os'),path=require('node:path'),net=require('node:net'),crypto=require('node:crypto');
const {spawn}=require('node:child_process');
const root=path.resolve(process.argv[2]),out=path.resolve(process.argv[3]),deps=process.env.SW_QA_DEPS||'D:\\故事编织机';
const {chromium}=require(path.join(deps,'e2e','node_modules','playwright-core'));
const temp=fs.mkdtempSync(path.join(os.tmpdir(),'sw-qa-recovery-browser-')),copy=path.join(temp,'dist');
fs.cpSync(path.join(root,'frontend','dist'),copy,{recursive:true});
const html=fs.readFileSync(path.join(copy,'index.html'),'utf8');
const asset=html.match(/src="\/loom\/assets\/([^"]+\.js)"/)?.[1];
if(!asset)throw Error('Expected frozen loom dist');
const hash=crypto.createHash('sha256').update(fs.readFileSync(path.join(copy,'assets',asset))).digest('hex');
const rows=[];let browser,server,base;let log='';
const record=(id,ok,actual)=>{rows.push({id,ok,actual});console.log(ok?'PASS':'FAIL',id,JSON.stringify(actual))};
const wait=ms=>new Promise(r=>setTimeout(r,ms));
const freePort=async()=>new Promise((res,rej)=>{const s=net.createServer();s.on('error',rej);s.listen(0,'127.0.0.1',()=>{const p=s.address().port;s.close(()=>res(p))})});
async function api(p,m='GET',json){const r=await fetch(base+'/api/v1'+p,{method:m,...(json===undefined?{}:{headers:{'content-type':'application/json'},body:JSON.stringify(json)})});if(!r.ok)throw Error(m+' '+p+' '+r.status+' '+(await r.text()).slice(0,400));return r.json()}
async function create(name){let p=await api('/projects','POST',{title:'QA recovery '+name,inspiration:'唯一合成邮局'});const n=await api('/projects/'+p.id+'/nodes','POST',{title:'唯一章节',summary:'独立合成',core:'合成主题',content:''});return {pr:p.id,nid:n.id}}
const marker='不可信首轮草稿QA唯一标记';
const good='合法新正文唯一标记。青禾在邮局门前等候。';
async function probe(success){
 const sample=await create(success?'success':'twice bad'), p=await browser.newPage({viewport:{width:1400,height:900}});p.setDefaultTimeout(12000);
 await p.goto(base+'/projects/'+sample.pr+'/manuscript',{waitUntil:'networkidle'});
 await p.getByRole('button',{name:'继续试写本章',exact:true}).click();
 await p.waitForFunction(m=>document.body.innerText.includes(m)||Array.from(document.querySelectorAll('textarea')).some(x=>x.value.includes(m)),marker,{timeout:12000});
 const storedBefore=await p.evaluate(m=>Object.values(window.sessionStorage).some(v=>v.includes(m)),marker);
 await p.getByText(/已撤下旧预览/).first().waitFor({timeout:15000});
 const reset=await p.evaluate(m=>({visible:document.body.innerText.includes(m)||Array.from(document.querySelectorAll('textarea')).some(x=>x.value.includes(m)),stored:Object.values(window.sessionStorage).some(v=>v.includes(m))}),marker);
 if(success){
   const ta=p.getByLabel('AI 新稿，可编辑');await ta.waitFor({timeout:15000});
   const final=await ta.inputValue(),stored=await p.evaluate(m=>Object.values(window.sessionStorage).some(v=>v.includes(m)),marker);
   const formal=(await api('/nodes/'+sample.nid)).content;
   record('SW01-SSE-success reset drops corrupt first visible and persisted fragment',storedBefore&&!reset.visible&&!reset.stored&&!stored&&final===good&&formal==='',{storedBefore,reset,final,oldMarkerInStorage:stored,formalBeforeAdopt:formal});
 }else{
   await p.getByText(/本次结果不可采用|生成失败|模型返回异常|正文含无效字符/).first().waitFor({timeout:15000});
   await p.waitForFunction(m=>!document.body.innerText.includes('正在尝试一次恢复生成')&&!Array.from(document.querySelectorAll('textarea')).some(x=>x.value.includes(m)),marker,{timeout:15000}).catch(()=>{});
   const body=await p.locator('body').innerText(),stored=await p.evaluate(m=>Object.values(window.sessionStorage).some(v=>v.includes(m)),marker);
   const adopt=p.getByRole('button',{name:'采用并保存',exact:true}).first();
   const enabled=await adopt.isEnabled().catch(()=>false);
   const formal=(await api('/nodes/'+sample.nid)).content;
   record('SW01-SSE-twice-bad reset does not recover corrupt fragment or write',storedBefore&&!reset.visible&&!reset.stored&&!stored&&!body.includes(marker)&&!enabled&&formal==='',{storedBefore,reset,finalOldMarker:body.includes(marker),oldMarkerInStorage:stored,adoptEnabled:enabled,formal,bodyTail:body.slice(-1000)});
 }
 await p.close();
}
(async()=>{try{
 const port=await freePort();base='http://127.0.0.1:'+port+'/loom';
 const env={...process.env,PYTHONPATH:path.join(root,'backend'),SW_QA_FRONTEND_DIST:copy,STORYWEAVER_LLM_PROVIDER:'fake',STORYWEAVER_LLM_MODEL:'fake-test',STORYWEAVER_DEEPSEEK_API_KEY:'',STORYWEAVER_MINIMAX_API_KEY:'',STORYWEAVER_DATABASE_URL:'sqlite:///'+path.join(temp,'data.db').replace(/\\/g,'/'),STORYWEAVER_UPLOAD_DIR:path.join(temp,'uploads'),STORYWEAVER_LEDGER_SYNC_INLINE:'true',STORYWEAVER_AGENT_INLINE:'true',STORYWEAVER_SUMMARY_REFRESH_ENABLED:'false',STORYWEAVER_AUTH_MODE:'local',STORYWEAVER_CONTINUATION_STRATEGY:'candidate',STORYWEAVER_CONTINUATION_CHECKS:'true',PYTHONDONTWRITEBYTECODE:'1',PYTHONIOENCODING:'utf-8'};
 server=spawn(path.join(deps,'backend','.venv','Scripts','python.exe'),['-B','-m','uvicorn','independent_loom_recovery_host:app','--host','127.0.0.1','--port',String(port)],{cwd:path.join(root,'e2e','qa'),env,windowsHide:true,stdio:['ignore','pipe','pipe']});
 server.stdout.on('data',b=>log+=b);server.stderr.on('data',b=>log+=b);
 let config;for(let i=0;i<100;i++){try{config=await api('/config');break}catch{await wait(250)}}if(config?.llm_provider!=='fake')throw Error('Fake preflight failed '+log.slice(-3000));
 browser=await chromium.launch({channel:'msedge',headless:true});
 await probe(true);await probe(false);await wait(200);
 const attempts=(log.match(/QA_PROVIDER_ATTEMPT \d+/g)||[]);record('SW01 provider calls actual browser tests exactly 4 total',JSON.stringify(attempts)===JSON.stringify(['QA_PROVIDER_ATTEMPT 1','QA_PROVIDER_ATTEMPT 2','QA_PROVIDER_ATTEMPT 3','QA_PROVIDER_ATTEMPT 4']),{attempts});
 }catch(error){record('harness',false,{error:String(error.stack).slice(0,1200),serverTail:log.slice(-2800)})}
 finally{if(browser)await browser.close();if(server)server.kill();fs.writeFileSync(out,JSON.stringify({root,asset,sha256:hash,rows},null,2),'utf8');console.log('SUMMARY',rows.filter(x=>x.ok).length,rows.length);process.exitCode=rows.some(r=>!r.ok)?1:0;}
})();
