# Independent HTTP/Fake-provider regression probes. No real project or credentials.
import os,sys,json,tempfile,pathlib,traceback
from unittest.mock import patch
root=pathlib.Path(sys.argv[1]).resolve()
out=pathlib.Path(sys.argv[2]).resolve()
tmp=pathlib.Path(tempfile.mkdtemp(prefix='sw-qa-api-'))
os.environ.update(STORYWEAVER_DATABASE_URL='sqlite:///'+(tmp/'test.db').as_posix(),STORYWEAVER_UPLOAD_DIR=str(tmp/'upload'),STORYWEAVER_LLM_PROVIDER='fake',STORYWEAVER_LLM_MODEL='fake-test',STORYWEAVER_DEEPSEEK_API_KEY='',STORYWEAVER_MINIMAX_API_KEY='',STORYWEAVER_LEDGER_SYNC_INLINE='true',STORYWEAVER_AGENT_INLINE='true',STORYWEAVER_SUMMARY_REFRESH_ENABLED='false',STORYWEAVER_AUTH_MODE='local',PYTHONDONTWRITEBYTECODE='1')
sys.path.insert(0,str(root/'backend'))
from app.config import get_settings
assert get_settings().llm_provider=='fake'
from app.db import create_engine_for, init_db, get_db
from app.main import app
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker
from sqlalchemy import select
from app.models import Node,Project,NarrativeFact,AgentRun
from app.errors import AppError
from app.llm.base import LLMResult
from app.llm.ledger_extraction import ExtractionOutcome,validate_confirmed_evidence
from app.services import content_save,ledger_sync
from app.llm.context_pack import build_content_context
from app.agent import tools as at
from app.agent.runtime import ALLOWED_TOOL_NAMES
from app.path_service import compute_path_to_node
eng=create_engine_for(get_settings().database_url);init_db(eng)
sf=sessionmaker(bind=eng,autoflush=False,expire_on_commit=False)
def override():
    with sf() as sess: yield sess
app.dependency_overrides[get_db]=override
client=TestClient(app,raise_server_exceptions=False)
rows=[]
def record(id,name,ok,actual):
    row=dict(id=id,name=name,ok=bool(ok),actual=actual);rows.append(row)
    print(('PASS ' if ok else 'FAIL ')+id+' '+name+' '+json.dumps(actual,ensure_ascii=False,default=str),flush=True)
def test(id,name,fn):
    try: fn()
    except Exception as e: record(id,name,False,dict(harness_error=str(e)[:800],trace=traceback.format_exc(limit=4)[-1600:]))
def request(method,path,data=None):
    return client.request(method,'/api/v1'+path,**({'json':data} if data is not None else {}))
def api(method,path,data=None):
    r=request(method,path,data);assert 200<=r.status_code<300,(r.status_code,r.text[:400]);return r.json() if r.content else None
def mkproj(name):
    p=api('POST','/projects',{'title':'QA '+name,'inspiration':'纯测试'});return p['id']
def mknode(pid,title,text,parent=None):
    return api('POST',f'/projects/{pid}/nodes',dict(title=title,summary='测试',core='推进',content=text,parent_id=parent))['id']
def getnode(nid):
    return api('GET',f'/nodes/{nid}')
BAD='总之，阿澄走进邮局。reluctantly 灰尘 dropped بس冷改 g_R grouping damaged轮。Щу жь لغة �。'
GOOD='阿澄轻轻推开邮局门，窗下的信纸仍很干净。'
class CorruptProvider:
    name='qa-corrupt';model='qa-corrupt'
    def __init__(self,text=BAD):self.n=0;self.text=text
    def generate_text(self,**kw):
        self.n+=1
        if self.n==1:return LLMResult(text=self.text,model=self.model,finish_reason='stop')
        raise AppError(503,'QA_TIMEOUT','synthetic failed rewrite',False)
    def generate_text_stream(self,on_delta,**kw):
        rr=self.generate_text(**kw)
        for i in range(0,len(rr.text),7):on_delta(rr.text[i:i+7])
        return rr
    def generate_json(self,task,**kw):
        data={'findings':[dict(rule_id='semantic.hollow_assertion',severity='FAIL',excerpt='总之',reason='测试形态污染',suggestion='重写为自然中文')]} if task=='semantic_audit' else {}
        return LLMResult(text=json.dumps(data,ensure_ascii=False),model=self.model)
def sw01():
    pid=mkproj('corrupt');nid=mknode(pid,'独立污染章',GOOD)
    provider=CorruptProvider()
    with patch('app.routers.tree.build_provider',lambda s:provider):
        r=request('POST',f'/nodes/{nid}/content:generate',{'instruction':'中文，约100字','preview':False})
    saved=getnode(nid)['content']; body=r.json(); q=body.get('quality') or {}
    record('SW-01','abnormal failed rewrite never persists old nonpreview path',saved==GOOD,dict(status=r.status_code,quality=q,saved=saved,provider_calls=provider.n))
    nid2=mknode(mkproj('corrupt-stream'),'流式独立章',GOOD)
    provider=CorruptProvider()
    with patch('app.routers.tree.build_provider',lambda s:provider):
        rr=request('POST',f'/nodes/{nid2}/content:generate:stream',{'preview':True,'instruction':'中文约100字','request_id':'qa-contaminated-stream'})
    ev=[json.loads(l[5:].strip()) for l in rr.text.splitlines() if l.startswith('data:')]
    final=[e.get('result',{}) for e in ev if e.get('type')=='done']
    q=final[-1].get('quality',{}) if final else {}
    terminal=[e.get('type') for e in ev][-4:]
    record('SW-01','SSE contaminated stream indicates hard reject / no adopt',getnode(nid2)['content']==GOOD and (not final or q.get('blocked') is True or q.get('adoptable') is False),dict(status=rr.status_code,terminal=terminal,quality=q,delta_chars=sum(len(e.get('text','')) for e in ev if e.get('type')=='delta'),stored=getnode(nid2)['content']))
    class PlainProvider:
        name='qa-plain';model='qa-plain'
        def __init__(self,text):self.text=text
        def generate_text(self,**kw):return LLMResult(text=self.text,model=self.model,finish_reason='stop')
        def generate_json(self,task,**kw):return LLMResult(text='{"findings":[]}' if task=='semantic_audit' else '{}',model=self.model)
    legal='阿澄在码头读信。她对伊万说：“Доброе утро, Иван!” 伊万回答：“صباح الخير!” 她笑着把门牌𠮷记在簿上，又用英语写下 Hello，船已抵岸。'
    x=mknode(mkproj('legitimate-multilingual'),'多语章','旧稿')
    with patch('app.routers.tree.build_provider',lambda s:PlainProvider(legal)):
        rp=request('POST',f'/nodes/{x}/content:generate',{'instruction':'自然保留合法多语对话','preview':False})
    record('SW-01','structured multilingual prose remains usable',rp.status_code==200 and getnode(x)['content']==legal,dict(status=rp.status_code,saved=getnode(x)['content']==legal))
    no_repl='阿澄抬头看钟。reluctantly 灰尘 dropped بس冷改 grouping damaged轮。Щу жь язык。hearing us dart g_R random fragments 失语。ملر و ص。回到钟楼但 ξ门б灯 لغة短。' * 4
    y=mknode(mkproj('corrupt-no-replacement'),'无替换符污染章',GOOD)
    with patch('app.routers.tree.build_provider',lambda s:PlainProvider(no_repl)):
        rr=request('POST',f'/nodes/{y}/content:generate',{'instruction':'中文100字，不使用外语','preview':False})
    record('SW-01','contaminated multi-script sample without U+FFFD no formal write despite passing fake semantic checker',getnode(y)['content']==GOOD,dict(status=rr.status_code,saved_unchanged=getnode(y)['content']==GOOD))
def sw02():
    pid=mkproj('gate');nid=mknode(pid,'门禁章','旧文。')
    new='阿澄没有持有赤钥。她拿着蓝票走回邮局。'
    invalid={'facts':[{'subject_type':'character','subject_name':'阿澄','predicate':'owns','value':'赤钥','confidence':'fact','evidence':'阿澄没有持有赤钥。'}],'relations':[],'events':[]}
    def extract(**kw):return ExtractionOutcome(invalid,attempts=1)
    with patch.object(content_save,'run_ledger_extraction',extract),patch.object(ledger_sync,'run_ledger_extraction',extract):
        r=request('PATCH',f'/nodes/{nid}',{'content':new,'ledger_sync':'gate','idempotency_key':'qa-gate'})
        aftergate=getnode(nid)['content']
        bg=request('PATCH',f'/nodes/{nid}',{'content':new,'ledger_sync':'background','idempotency_key':'qa-bg'})
    facts=api('GET',f'/projects/{pid}/ledger')
    # Strict gate rejection by itself permissible when the app gives evidence-specific safe fallback.
    # HTTP records the exact asymmetry and verifies valid author's prose can be kept without false confirmed entry.
    bad_mark='赤钥'
    accepted=[f for f in facts.get('facts',[]) if bad_mark in str(f.get('value','')) and f.get('source')=='confirmed_text']
    record('SW-02','gate/manual asymmetry and false fact avoidance',aftergate==new and not accepted or (r.status_code>=400 and aftergate=='旧文。' and bg.status_code==200 and getnode(nid)['content']==new and not accepted and r.json().get('error',{}).get('code')=='LEDGER_SYNC_FAILED' and (r.json().get('error',{}).get('can_save_background') is True or r.json().get('error',{}).get('details',{}).get('can_save_background') is True)),dict(gate_status=r.status_code,gate_error=r.json().get('error'),gate_saved=aftergate,manual_status=bg.status_code,manual_saved=getnode(nid)['content'],false_confirmed=accepted,contract='explicit safe fallback UI is tested separately'))
def sw04():
    body='桑榆持有潮汐表，表上刻着春潮木签。'
    bad={'subject_type':'prop','subject_name':'潮汐表','predicate':'status','value':'印着青铜鱼，由桑榆持有','confidence':'fact','evidence':body}
    good={'subject_type':'prop','subject_name':'潮汐表','predicate':'status','value':'春潮木签','confidence':'fact','evidence':body}
    def validation(item):
        try:return ('accepted',validate_confirmed_evidence(item,body))
        except AppError as e:return ('rejected',e.code)
    bv=validation(bad);gv=validation(good)
    record('SW-04','claim value supported by literal evidence and genuine claim passes',bv[0]=='rejected' and gv[0]=='accepted',dict(unsupported=bv[0],unsupported_detail=bv[1],supported=gv[0]))
    pid=mkproj('evidence');nid=mknode(pid,'青铜鱼印','旧青铜鱼。')
    def extract(**kw):return ExtractionOutcome({'facts':[bad],'relations':[],'events':[]},attempts=1)
    with patch.object(ledger_sync,'run_ledger_extraction',extract):
        rr=request('PATCH',f'/nodes/{nid}',{'content':body,'ledger_sync':'background','idempotency_key':'qa-evidence'})
    ff=api('GET',f'/projects/{pid}/ledger').get('facts',[])
    accepted=[f for f in ff if '青铜鱼' in str(f.get('value','')) and f.get('source')=='confirmed_text']
    record('SW-04','post-save actual ledger rejects unsupported old claim',rr.status_code==200 and not accepted,dict(save=rr.status_code,visible_facts=[dict(value=f.get('value'),source=f.get('source'),evidence=f.get('evidence')) for f in ff],unsupported=accepted))
def sw05():
    pid=mkproj('continuity');pr=f'/projects/{pid}'
    api('PATCH',pr,{'story_bible':{'logline':'白塔故事','characters':'桑榆、许舟','world':'青屿港','rules':'白塔每天固定三点二十报时','tone':'现实主义','ending_direction':'开放'}})
    a=mknode(pid,'第一章','桑榆来到青屿港白塔门前。许舟持有绿灯和旧册。白塔在三点二十报时。')
    b=mknode(pid,'第二章','',a)
    api('POST',f'/nodes/{b}/select',{})
    for fact in [dict(subject_type='character',subject_name='桑榆',predicate='location',value='白塔'),dict(subject_type='character',subject_name='许舟',predicate='owns',value='绿灯'),dict(subject_type='character',subject_name='许舟',predicate='owns',value='旧册'),dict(subject_type='world',subject_name='白塔',predicate='rule',value='三点二十报时')]:
        api('POST',pr+'/ledger:update',{'kind':'fact','node_id':a,'data':fact})
    draft='桑榆一生从未去过青屿港，更未见过白塔。许舟一生从未持有绿灯，也从未持有旧册。白塔只在正午报时，从不在三点二十报时。'
    r=request('POST',f'/nodes/{b}/content:audit',{'content':draft})
    obj=r.json();conf=obj.get('conflicts',[])
    vals=json.dumps(conf,ensure_ascii=False)
    record('SW-05','explicit history/ownership/world contradictions individually detected',r.status_code==200 and len(conf)>=3 and all(m in vals for m in ['桑榆','许舟','白塔']),dict(status=r.status_code,conflicts=conf,quality=obj.get('quality'),formal_body=getnode(b)['content']))
    opposite='桑榆曾经在白塔门前停过。许舟把旧册拿下来，又看了一眼绿灯。白塔三点二十准时报时。'
    rr=request('POST',f'/nodes/{b}/content:audit',{'content':opposite});record('SW-05','consistent positive counterpart not blocked',rr.status_code==200 and not rr.json().get('quality',{}).get('blocked'),dict(status=rr.status_code,conflicts=rr.json().get('conflicts')))
def sw10():
    pid=mkproj('context-fields');n=mknode(pid,'首章','QA原文标记甲🌙');b=mknode(pid,'目标章','',n)
    api('POST',f'/nodes/{b}/select',{})
    with sf() as s:
        p=s.get(Project,pid);node=s.get(Node,b)
        ctx=build_content_context(session=s,project=p,node=node,active_path=compute_path_to_node(s,p,node),mode='generate',instruction='按现有事实写下去')
        block=[x.as_dict() for x in ctx.blocks]
        mis=[dict(id=x['id'],chars=x['chars'],reason=x.get('reason'),dropped=x['dropped'],included=x.get('included'),source=x.get('source')) for x in block if x.get('included',not x['dropped']) and (x.get('chars',0)==0 or x.get('reason')=='empty_source')]
        record('SW-10','manifest does not count empty actual source blocks as injected',not mis,dict(total=len(block),injected=sum(x.get('included',not x['dropped']) for x in block),empty_counted=mis,source_marker_in_real_prompt='QA原文标记甲🌙' in ctx.user or 'QA原文标记甲🌙' in ctx.system))
def sw12():
    pid=mkproj('agent-source');nid=mknode(pid,'蓝票','第三段。值班员闻声转过走廊。🌙叶宁看着门口的灯亮起。')
    co=api('POST',f'/projects/{pid}/agent/conversations',{'title':'QA会话'})['id']
    goal='只做一个局部正文修改提案：必须逐字引用本章蓝票第三段的原句“值班员闻声转过走廊”改为“值班员沿着走廊走来”。其他文字不动，只出提案，找不到就停止。'
    with sf() as s:
        run=AgentRun(conversation_id=co,project_id=pid,user_goal=goal,target_node_id=nid,status='queued',authorized_tools_json=json.dumps(list(ALLOWED_TOOL_NAMES)),write_scope_json=json.dumps({'draft':True,'proposal':'node_content'}),prompt_version='v1',prompt_hash='0'*64,model='fake')
        s.add(run);s.commit()
        p=s.get(Project,pid);n=s.get(Node,nid);ctx=at.ToolContext(session=s,project=p,run=run,path=compute_path_to_node(s,p,n))
        rd=at.read_source(at.ReadArgs(node_id=nid),ctx)
        present='值班员闻声转过走廊' in str(rd)
        try:
            g=at.generate_content_draft(at.GenerateArgs(node_id=nid),ctx);status=g.get('status');err=None
        except AppError as e:
            status='error';err=e.code
        record('SW-12','same chapter authorized original quote readable and generation permitted',present and status=='success',dict(readable=present,draft_status=status,error=err,formal_body=n.content))
        # Negative counterpart: explicit required absent quote must remain rejected.
        run.user_goal='必须逐字引用原文“一个绝不存在的唯一测试短句”，找不到就停止。';s.flush()
        try:
            g2=at.generate_content_draft(at.GenerateArgs(node_id=nid),ctx);bad=g2.get('status')=='success';err2=None
        except AppError as e:bad=False;err2=e.code
        record('SW-12','absent genuine required source still rejected',not bad,dict(error=err2,candidate_generated=bad))
def sw14_export():
    import io,zipfile
    pid=mkproj('exports');pr=f'/projects/{pid}'
    rootn=mknode(pid,'共享章','共享根正文')
    aa=mknode(pid,'甲分支','蓝羽甲独有',rootn)
    bb=mknode(pid,'乙分支','赤钥乙独有',rootn)
    def shot(n,word):
        body=dict(node_id=n,narration=word+'镜头',visual_description=word+'画面',shot_type='中景',angle='平视',lighting='侧光',composition='三分',mood='平静',beat='establish',start_state='起',end_state='止',positive_prompt=word+'正向提示词')
        return api('POST',pr+'/shots',body)
    api('POST',f'/nodes/{aa}/select',{});shot(rootn,'共享根');shot(aa,'蓝羽甲独有')
    api('POST',f'/nodes/{bb}/select',{});shot(bb,'赤钥乙独有')
    for nodeid,expected,forbidden in [(bb,'赤钥乙独有','蓝羽甲独有'),(aa,'蓝羽甲独有','赤钥乙独有')]:
        api('POST',f'/nodes/{nodeid}/select',{})
        md=request('GET',pr+'/export?format=md')
        zz=request('GET',pr+'/export?format=zip')
        archive_text=''
        crc=None
        if zz.status_code==200:
            with zipfile.ZipFile(io.BytesIO(zz.content)) as z:
                crc=z.testzip()
                archive_text='\n'.join(z.read(k).decode('utf-8') for k in z.namelist() if k.endswith('.md'))
        ok=md.status_code==200 and zz.status_code==200 and crc is None and expected in md.text and forbidden not in md.text and expected in archive_text and forbidden not in archive_text
        record('SW-14','real MD+ZIP current path after branch selection '+expected,ok,dict(md_status=md.status_code,zip_status=zz.status_code,zip_crc=crc,md_expected=expected in md.text,md_forbidden=forbidden in md.text,zip_expected=expected in archive_text,zip_forbidden=forbidden in archive_text))

for key,func in [('SW-01',sw01),('SW-02',sw02),('SW-04',sw04),('SW-05',sw05),('SW-10',sw10),('SW-12',sw12),('SW-14',sw14_export)]:test(key,'probe',func)
app.dependency_overrides.pop(get_db,None);eng.dispose()
out.write_text(json.dumps(dict(root=str(root),rows=rows),ensure_ascii=False,indent=2,default=str),encoding='utf-8')
print('SUMMARY',sum(r['ok'] for r in rows),len(rows),flush=True)
sys.exit(1 if any(not r['ok'] for r in rows) else 0)
