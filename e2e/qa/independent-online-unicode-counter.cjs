'use strict';
/* Independent browser+HTTP QA. Run with node ... ROOT EVIDENCE_JSON. No genuine DB or provider. */
const fs=require('node:fs'), os=require('node:os'), path=require('node:path'), net=require('node:net');
const {spawn}=require('node:child_process');
const root=path.resolve(process.argv[2]), out=path.resolve(process.argv[3]);
const deps=process.env.SW_QA_DEPS || 'D:\\故事编织机';
const {chromium}=require(path.join(deps,'e2e','node_modules','playwright-core'));
const temp=fs.mkdtempSync(path.join(os.tmpdir(),'sw-independent-qa-'));
const rows=[]; const record=(id,name,ok,actual)=>{rows.push({id,name,ok,actual});console.log((ok?'PASS ':'FAIL ')+id+' '+name+' '+JSON.stringify(actual));};
async function testcase(id,name,fn){if(process.env.SW_QA_ONLY&&!process.env.SW_QA_ONLY.split(',').includes(id))return;try{await fn()}catch(e){record(id,name,false,{harness_error:String(e.message).slice(0,600)});}}
const pause=ms=>new Promise(r=>setTimeout(r,ms));
async function freePort(){return new Promise((res,rej)=>{const s=net.createServer();s.on('error',rej);s.listen(0,'127.0.0.1',()=>{const p=s.address().port;s.close(()=>res(p))})})}
let server,browser,base;
async function raw(p,method='GET',json){const r=await fetch(base+'/api/v1'+p,{method,...(json===undefined?{}:{headers:{'content-type':'application/json'},body:JSON.stringify(json)})});const txt=await r.text();let val;try{val=JSON.parse(txt)}catch{val=txt}return {status:r.status,body:val};}
async function api(p,m='GET',data){const r=await raw(p,m,data);if(r.status>=400)throw Error(m+' '+p+' '+r.status+' '+JSON.stringify(r.body).slice(0,400));return r.body}
const project=async(name)=>{const p=await api('/projects','POST',{title:'QA-'+name,inspiration:'甲乙独立测试'});return '/projects/'+p.id};
async function node(pr,title,content='',parent_id=null,other={}){return api(pr+'/nodes','POST',{title,summary:'纯测试事件',core:'纯测试推进',content,parent_id,...other})}
const createPage=async()=>{const p=await browser.newPage({viewport:{width:1400,height:900}});p.setDefaultTimeout(8000);return p}
async function go(p,pr,suffix,known){await p.goto(base+pr+'/'+suffix,{waitUntil:'networkidle'});if(known)await known.waitFor({state:'visible'})}
const but=(p,name)=>p.getByRole('button',{name,exact:true}).first(), input=(p,name)=>p.getByRole('textbox',{name,exact:true}).first(), nav=(p,name)=>p.getByRole('link',{name,exact:true}).first();
async function saveClick(p,name,method='PATCH'){const wait=p.waitForResponse(r=>r.request().method()===method && r.url().includes('/api/v1/'),{timeout:12000});await but(p,name).click();const response=await wait;return response.status()}
async function waitText(p,regex, timeout=10000){await p.getByText(regex).first().waitFor({timeout})}
async function staleConflict(p){return /冲突|已变化|重新加载|版本|更新.*保存|保存.*失败|已被修改|已被其他操作更新|请核对|核对最新/.test(await p.locator('body').innerText())}
async function dirtyNav(p,next,back,field,expected){
  let dialog=false; const listener=async d=>{dialog=true;await d.dismiss()};p.on('dialog',listener);
  await nav(p,next).click();await pause(250);
  let visible=await field().isVisible().catch(()=>false);
  if(!visible){await nav(p,back).click();await field().waitFor({state:'visible'});}
  const value=await field().inputValue().catch(()=>null);
  const guard=dialog||/未保存.*(离开|放弃|继续)|保存并继续/.test(await p.locator('body').innerText().catch(()=>''));p.off('dialog',listener);
  return {value,guard,ok:value===expected||guard};
}
(async()=>{
 try{
 const port=await freePort();base='http://127.0.0.1:'+port;
 const env={...process.env,STORYWEAVER_LLM_PROVIDER:'fake',STORYWEAVER_LLM_MODEL:'fake-test',STORYWEAVER_DEEPSEEK_API_KEY:'',STORYWEAVER_MINIMAX_API_KEY:'',STORYWEAVER_DATABASE_URL:'sqlite:///'+path.join(temp,'data.db').replace(/\\/g,'/'),STORYWEAVER_UPLOAD_DIR:path.join(temp,'uploads'),STORYWEAVER_LEDGER_SYNC_INLINE:'true',STORYWEAVER_AGENT_INLINE:'true',STORYWEAVER_SUMMARY_REFRESH_ENABLED:'false',STORYWEAVER_AUTH_MODE:'local',PYTHONDONTWRITEBYTECODE:'1'};
 server=spawn(path.join(deps,'backend','.venv','Scripts','python.exe'),['-m','uvicorn','app.main:app','--host','127.0.0.1','--port',String(port)],{cwd:path.join(root,'backend'),env,windowsHide:true,stdio:['ignore','ignore','pipe']}); let errors='';server.stderr.on('data',b=>errors=(errors+b).slice(-8000));
 let config;for(let i=0;i<100;i++){try{config=await api('/config');break}catch{await pause(250)}}if(config?.llm_provider!=='fake')throw Error('Fake preflight failed '+errors);
 console.log('QA preflight fake, root='+root+' temp='+temp);
 try{browser=await chromium.launch({channel:'msedge',headless:true})}catch{browser=await chromium.launch({headless:true})}

 await testcase('SW-08','Unicode counts',async()=>{const pr=await project('unicode-count');const n=await node(pr,'计数字段','旧字');const p=await createPage();await go(p,pr,'manuscript',but(p,'编辑'));await but(p,'编辑').click();await input(p,'计数字段正文').fill('甲\n\n乙🌙');await waitText(p,/发现本地草稿/);const text=await p.locator('body').innerText();const chap=text.match(/第 1 章 ·\s*(\d+)\s*字/)?.[1];const draft=text.match(/(\d+)\s*字\s*·\s*(?:比正式|少|多)/)?.[1];const explicit=/码点|含空白|字符总数/.test(text);record('SW-08','same sample counters',chap!==undefined&&draft!==undefined&&(chap===draft||explicit),{chapter:chap,draft,explicit,excerpt:text.match(/发现本地草稿[\s\S]{0,90}/)?.[0]});await p.close()});

 await testcase('SW-08','extreme Unicode whitespace count cross-layer',async()=>{
  const sample='甲\u001c\u001d\u001e\u001f\u0085\u00a0乙\ufeff\u200b🌙e\u0301';
  const pr=await project('unicode-boundary-count'), n=await node(pr,'计数字段','旧字');
  const p=await createPage();await go(p,pr,'manuscript',but(p,'编辑'));await but(p,'编辑').click();
  const field=input(p,'计数字段正文');await field.fill(sample);await waitText(p,/发现本地草稿/);
  const text=await p.locator('body').innerText();const chapter=text.match(/第 1 章 ·\s*(\d+)\s*字/)?.[1];const draft=text.match(/(\d+)\s*字\s*·\s*(?:比正式|少|多)/)?.[1];const exactForm=await field.inputValue()===sample;
  const pr2=await project('unicode-persisted-count');const n2=await node(pr2,'计数字段',sample);await api('/nodes/'+n2.id+'/select','POST',{});
  const listed=await api('/projects'); const item=(Array.isArray(listed)?listed:listed.items||[]).find(x=>'/projects/'+x.id===pr2);
  const actual=(await api('/nodes/'+n2.id)).content;
  const p2=await createPage();await go(p2,pr2,'manuscript',but(p2,'编辑'));const savedText=await p2.locator('body').innerText();const actualUI=savedText.match(/第 1 章 ·\s*(\d+)\s*字/)?.[1];
  record('SW-08','Python Unicode whitespace edge agrees in draft/formal/UI/API',exactForm&&chapter==='7'&&draft==='7'&&actual===sample&&actualUI==='7'&&item?.word_count===7,{exactForm,chapter,draft,savedExact:actual===sample,savedChapter:actualUI,libraryWordCount:item?.word_count,codepoints:Array.from(sample).map(x=>x.codePointAt(0).toString(16))});await p.close();await p2.close();
 });
 }catch(e){record('ENV','fatal',false,{error:String(e.stack).slice(0,1200)})}finally{if(browser)await browser.close();if(server)server.kill();fs.writeFileSync(out,JSON.stringify({root,results:rows},null,2),'utf8');console.log('RESULTS '+rows.filter(x=>x.ok).length+'/'+rows.length+' -> '+out);process.exitCode=rows.some(r=>!r.ok)?1:0}
})();
