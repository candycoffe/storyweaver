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

 await testcase('SW-01','degraded terminal true browser',async()=>{
   const pr=await project('preview-quality');const n=await node(pr,'必须保留正式章','');
   const p=await createPage();let injected=0;let payloadKeys=[];
   await p.route('**/api/v1/nodes/'+n.id+'/content:*:stream',async route=>{
      const res=await route.fetch();const body=await res.text();
      const modified=body.replace(/(data:\s*)([^\r\n]+)/g,(all,prefix,raw)=>{
       const val=JSON.parse(raw);if(val.type!=='done')return all;payloadKeys=Object.keys(val);const target=val.result||val;
       if (!target.quality) return all;
       target.quality={...target.quality,blocked:false,degraded:true,degraded_reason:'独立模拟断流',notes:['独立模拟断流，已返回上一版草稿']};injected++;
       return prefix+JSON.stringify(val);
      }); await route.fulfill({response:res,body:modified});
   });
   await go(p,pr,'manuscript',but(p,'继续试写本章'));
   await but(p,'继续试写本章').click();const ta=p.getByLabel('AI 新稿，可编辑');await ta.waitFor({state:'visible',timeout:30000});
   const adopt=but(p,'采用并保存');await adopt.waitFor({state:'visible'});const bodyBefore=(await api('/nodes/'+n.id)).content;
   const initialDisabled=await adopt.isDisabled();
   const textBefore=await p.locator('body').innerText();
   const edited='作者实际修订后的正文，青禾在邮局门前等候。';
   await ta.fill(edited);
   const afterEditDisabled=await adopt.isDisabled();
   const check=but(p,'重新检查冲突');await check.click();
   await p.waitForFunction(()=>Array.from(document.querySelectorAll('button')).some(x=>x.textContent?.includes('采用并保存')&&!x.disabled),{timeout:20000}).catch(()=>{});
   const afterCheckEnabled=await adopt.isEnabled();
   const bodyBeforeAdopt=(await api('/nodes/'+n.id)).content;
   if(afterCheckEnabled){await adopt.click();await p.getByRole('dialog').first().waitFor({state:'hidden',timeout:20000}).catch(()=>{});}
   const bodyAfter=(await api('/nodes/'+n.id)).content;
   record('SW-01','degraded backend preview cannot be adopted without genuine edit + audit',injected===1&&initialDisabled&&afterEditDisabled&&afterCheckEnabled&&bodyBefore===''&&bodyBeforeAdopt===''&&bodyAfter===edited,{injected,payloadKeys,initialDisabled,afterEditDisabled,afterCheckEnabled,formalUnchangedBeforeAdopt:bodyBefore===''&&bodyBeforeAdopt==='',editedSaved:bodyAfter===edited,degradedMessage:textBefore.includes('降级')});await p.close();
 });
 }catch(e){record('ENV','fatal',false,{error:String(e.stack).slice(0,1200)})}finally{if(browser)await browser.close();if(server)server.kill();fs.writeFileSync(out,JSON.stringify({root,results:rows},null,2),'utf8');console.log('RESULTS '+rows.filter(x=>x.ok).length+'/'+rows.length+' -> '+out);process.exitCode=rows.some(r=>!r.ok)?1:0}
})();
