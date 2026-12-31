"""Isolated synthetic regression: real author-visible UTF-8 output and local-edit author intent.
Usage: python third-independent-api.py <source root> <result json>.
No network, no real database or credentials; all starting documents synthetic.
"""
import hashlib,sys,pathlib,json,os,traceback,uuid
qa=pathlib.Path(__file__).resolve().parent
os.environ.update(STORYWEAVER_CONTINUATION_STRATEGY="candidate",STORYWEAVER_CONTINUATION_CHECKS="true")
import tempfile
from unittest.mock import patch
root=pathlib.Path(sys.argv[1]).resolve();out=pathlib.Path(sys.argv[2]).resolve()
tmp=pathlib.Path(tempfile.mkdtemp(prefix='sw-independent-third-api-'))
os.environ.update(STORYWEAVER_DATABASE_URL='sqlite:///'+(tmp/'test.db').as_posix(),
    STORYWEAVER_UPLOAD_DIR=str(tmp/'uploads'),STORYWEAVER_LLM_PROVIDER='fake',STORYWEAVER_LLM_MODEL='fake-test',
    STORYWEAVER_DEEPSEEK_API_KEY='',STORYWEAVER_MINIMAX_API_KEY='',STORYWEAVER_LEDGER_SYNC_INLINE='true',
    STORYWEAVER_AGENT_INLINE='true',STORYWEAVER_SUMMARY_REFRESH_ENABLED='false',STORYWEAVER_AUTH_MODE='local',
    PYTHONDONTWRITEBYTECODE='1')
sys.path.insert(0,str(root/'backend'))
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker
from app.config import get_settings
from app.db import create_engine_for,init_db,get_db
from app.main import app
from app.llm.base import LLMResult
from app.models import AgentRun
from app.agent.runtime import ALLOWED_TOOL_NAMES
settings=get_settings()
assert settings.llm_provider=='fake' and settings.database_url=='sqlite:///'+(tmp/'test.db').as_posix()
eng=create_engine_for(settings.database_url);init_db(eng)
sf=sessionmaker(bind=eng,autoflush=False,expire_on_commit=False)
def isolated_db():
    with sf() as db:yield db
app.dependency_overrides[get_db]=isolated_db
client=TestClient(app,raise_server_exceptions=False)
rows=[]
def record(id,name,ok,actual):
    rows.append(dict(id=id,name=name,ok=bool(ok),actual=actual));print('PASS' if ok else 'FAIL',id,name,json.dumps(actual,ensure_ascii=False,default=str),flush=True)
def test(id,name,fn):
    try:fn()
    except Exception as exc:record(id,name,False,dict(harness_error=str(exc)[:800],trace=traceback.format_exc(limit=4)[-1600:]))
def request(method,path,data=None):
    return client.request(method,'/api/v1'+path,**({'json':data} if data is not None else {}))
def api(method,path,data=None):
    r=request(method,path,data);assert 200<=r.status_code<300,(r.status_code,r.text[:400]);return r.json() if r.content else None
def mkproj(name):return api('POST','/projects',{'title':'独立QA '+name,'inspiration':'仅使用合成测试资料'})['id']
def mknode(pid,title,text):return api('POST',f'/projects/{pid}/nodes',dict(title=title,summary='测试',core='推进',content=text,parent_id=None))['id']
def getnode(nid):return api('GET',f'/nodes/{nid}')
from app.llm.providers import FakeProvider
from app.models import AgentProposal
from app.agent.base import ScriptedAgentProvider
from app.agent.runtime import run_agent
from app.agent.tools import build_registry
fixtures=json.loads((qa/"third-independent-fixture.json").read_text(encoding="utf-8-sig"))
BAD=fixtures["ACTUAL_BAD"]; DIRECTION=fixtures["AUTHOR_DIRECTION"]
GOOD="阿禾沿着刻痕找到蓝玻璃，小心地把它收进随身的布袋。他刚要离开，旧钟却比往日多响了一声。他在纸上记下那一刻，打算天亮后向守钟人问个明白。"
OLD="阿禾把蓝色玻璃收进了盒子。"; NEW="阿禾将蓝玻璃藏进木盒。"
BASE=OLD+"\n\n　　窗边还放着一盏灯。\n他问：“谁来过？”\n\n一个纸片上只有🌿。"; NONLOCAL=OLD+"\n\n阿禾走进了另一个小镇，看见这里已经建起很高的楼。他从头讲起了另一段往事。"
MIX='实验员 Léa 在笔记本上写着“read the gauge slowly”。她按下 USB-C 接口旁的 RESET 键，查看 JSON 日志，确认仪器已经恢复。'
QUOTE='对方发来一句：“Take your time. I can wait.” 她把这句回信读给阿禾听。'
def node(label,old):
    pid=mkproj(label)
    nid=mknode(pid,'第一章 独立测试',old)
    return pid,nid
def cases_stream(tt,seq):
    pid,nid=node(tt,'旧正文已保留。')
    direction=DIRECTION if tt!='合法双语' else "用中英双语写实验记录，保留人名与术语。"
    calls=[]
    def fake(self,**kw):
        value=seq[min(len(seq)-1,len(calls))]
        calls.append(kw.get('temperature'))
        for off in range(0,len(value),13):kw['on_delta'](value[off:off+13])
        return LLMResult(text=value,model=self.model,finish_reason='stop')
    with patch.object(FakeProvider,'generate_text_stream',fake):
        rr=request('POST',f'/nodes/{nid}/content:generate:stream',{'preview':True,'direction':direction})
    ev=[json.loads(s[5:].strip()) for s in rr.text.splitlines() if s.startswith('data:')]
    assert ev,(rr.status_code,rr.text[:160]); last=ev[-1]
    final=(last.get('result') or {}).get('content')
    reset=[i for i,e in enumerate(ev) if e.get('reset_draft')]
    after=getnode(nid)['content']
    rec=dict(http=rr.status_code,events=[e.get('type') for e in ev if e.get('type')!='delta'],calls=calls,resets=len(reset),finalPrefix=final[:45] if final else None,terminalError=(last.get('error') or {}).get('code'),notCommitted=after=='旧正文已保留。')
    expectedCalls=2 if seq[0]==BAD else 1
    expect_ok=seq[-1]!=BAD
    ok=(len(calls)==expectedCalls and len(reset)==int(expectedCalls>1) and rec['notCommitted'] and ((expect_ok and last['type']=='done' and final==seq[-1]) or (not expect_ok and last['type']=='error' and final is None)))
    record('P0',tt,ok,rec)
for label,seq in [('实际坏稿→干净恢复',[BAD,GOOD]),('恢复仍坏需终止',[BAD,BAD]),('合法双语',[MIX]),('合法引语',[QUOTE]),('正常中文无重试',[GOOD])]:test('P0',label,lambda t=label,s=seq:cases_stream(t,s))
def adoption():
    pid,nid=node('旧稿采用','真实保留的旧稿。')
    prefix=f'/nodes/{nid}/content:integrity'; codes={}
    valid=request('POST',prefix,{'content':MIX,'direction':DIRECTION});codes['valid']=valid.status_code
    inv=request('POST',prefix,{'content':BAD,'direction':DIRECTION});codes['invalid']=inv.status_code
    patchres=request('PATCH',f'/nodes/{nid}',{'content':BAD,'ledger_sync':'gate'});codes['submit']=patchres.status_code
    unchanged=getnode(nid)['content']=='真实保留的旧稿。';codes['unchanged']=unchanged
    record('P0','旧缓存真实坏稿不能审核采用入库、正常外文可用',codes['valid']==204 and codes['invalid']==502 and codes['submit']==502 and unchanged,codes)
test('P0','采用门禁',adoption)
def run_edit(label,base,goal,expected,style='proposal'):
    p,n=node(label,base); prefix=f'/projects/{p}/agent'
    cid=api('POST',prefix+'/conversations',{'title':'定点修改'})['id']
    with sf() as db:
        run=AgentRun(conversation_id=cid,project_id=p,user_goal=goal,target_node_id=n,status='queued',authorized_tools_json=json.dumps(list(ALLOWED_TOOL_NAMES)),write_scope_json=json.dumps({'draft':True,'proposal':'node_content'}),prompt_version='v1',prompt_hash='0'*64,model='fake')
        db.add(run);db.commit();runid=run.id
    dec=[dict(kind='tool',tool_name='read_source',arguments={'node_id':n}),dict(kind='tool',tool_name='generate_content_draft',arguments={'instruction':goal}),dict(kind='tool',tool_name='check_content_draft',arguments={}),dict(kind='tool',tool_name='create_content_proposal',arguments={'summary':'按用户要求改写草稿，等待确认。'}),dict(kind='final',message='检查完成。')]
    calls=[]
    def fake(self,**kw):
        calls.append(True);return LLMResult(text=NONLOCAL,model=self.model,finish_reason='stop')
    with sf() as db,patch.object(FakeProvider,'generate_text',fake):
        result=run_agent(db,runid,provider_override=ScriptedAgentProvider(dec),tool_registry=build_registry())
        proposals=[(q.id,json.loads(q.payload_json).get('content')) for q in result.proposals]
        steps=[(s.tool_name,s.error_code) for s in result.steps if s.tool_name]
    seen=getnode(n)['content']; od={'run':result.run.status,'textCalls':len(calls),'checks':steps,'proposals':len(proposals),'beforeApprovalUnchanged':seen==base,'proposalExact':bool(proposals and proposals[0][1]==expected),'proposalPrefix':proposals[0][1][:65] if proposals and isinstance(proposals[0][1],str) else None}
    ok=seen==base and ((expected is None and not proposals) or (len(proposals)==1 and proposals[0][1]==expected))
    if expected is not None and not style=='free' and not calls==[]:ok=False
    if style=='free' and not calls:ok=False
    if expected is None and not calls==[]:ok=False
    if ok and expected is not None and style in ('apply','stale'):
        if style=='stale':
            edit=request('PATCH',f'/nodes/{n}',{'content':base+'作者又改了。','ledger_sync':'gate'});assert edit.status_code==200,edit.text[:100]
        response=request('POST',prefix+'/proposals/'+proposals[0][0]+':apply',{'idempotency_key':str(uuid.uuid4())})
        after=getnode(n)['content'];od.update(apply=response.status_code,afterCorrect=(after==(expected if style=='apply' else base+'作者又改了。')))
        ok=od['afterCorrect'] and (200<=response.status_code<300 if style=='apply' else response.status_code==409)
    record('SW12',label,ok,od)
precise='只把本章首句“'+OLD+'”替换为“'+NEW+'”，其余原文必须逐字保持不变。只生成提案，不直接写入。'
generic='仅将原文中的“'+OLD+'”替换为“'+NEW+'”，其余正文逐字保持不变，只创建提案。'
for args in [
('首句精确替换与采用',BASE,precise,BASE.replace(OLD,NEW,1),'apply'),
('批准前作者修改，不能覆盖',BASE,precise,BASE.replace(OLD,NEW,1),'stale'),
('多处匹配，未指定位置',BASE+'\n'+OLD,generic,None,'reject'),
('原句完全不存在','旧钟停在半夜。',generic,None,'reject'),
('自由创作不被定点规则封死',BASE,'在这一章创作一个不同的剧情发展，可重写整章，只创建提案。',NONLOCAL,'free')]:
    test('SW12',args[0],lambda a=args:run_edit(*a))
# Additional literal-scope controls independent of the initially frozen 11 cases.
for label,goal,expected,style in [
    ('有约束但没有明确新句，须澄清','把首句改得更自然，其他文字原样保留。只出提案，不要重写整章。',None,'reject'),
    ('作者常用其余一个字都别动','把本章首句“'+OLD+'”改成“'+NEW+'”，其余一个字都别动。',BASE.replace(OLD,NEW,1),'apply'),
    ('第一句不是指定原句，拒绝改动后一段','请把本章首句“窗边还放着一盏灯。”替换成“窗边还有灯。”，其余原文保持不变。',None,'reject'),
    ('依法逐字引用不存在的原文，不产生新稿','必须逐字引用第99章原话“银针到了。”，请写出叙事段落。',None,'reject'),
]:
    test('SW12',label,lambda a=(label,BASE,goal,expected,style):run_edit(*a))
def stale_stored():
    p,n=node('存量错误提案','阿禾把蓝色玻璃收进了盒子。第二句别动。')
    actual=getnode(n);base=actual['content']
    cid=api('POST',f'/projects/{p}/agent/conversations',{'title':'还原旧版遗留数据'})['id']
    key=uuid.uuid4().hex
    with sf() as db:
        rr=AgentRun(conversation_id=cid,project_id=p,user_goal=precise,target_node_id=n,status='completed',prompt_version='v1',prompt_hash='0'*64,model='fake')
        db.add(rr);db.flush()
        row=AgentProposal(run_id=rr.id,project_id=p,target_type='node_content',target_id=n,action='replace_content',base_content_hash=actual['content_hash'],payload_json=json.dumps({'content':NONLOCAL},ensure_ascii=False),summary='仅改首句',idempotency_key=key)
        db.add(row);db.commit();pi=row.id
    ar=request('POST',f'/projects/{p}/agent/proposals/{pi}:apply',{'idempotency_key':str(uuid.uuid4())})
    after=getnode(n)['content']; code=(ar.json().get('error') or {}).get('code')
    record('SW12','旧版生成的越界提案被新确认入口拒绝',ar.status_code==409 and after==base,dict(status=ar.status_code,error=code,sameText=after==base))
test('SW12','历史提案',stale_stored)
summary=dict(root=str(root),expectedDatabase='isolated-fake-sqlite',fixtureSHA=hashlib.sha256(BAD.encode('utf-8')).hexdigest(),fixtureLength=len(BAD),replacementCharacters=BAD.count('\ufffd'),results=rows)
out.parent.mkdir(exist_ok=True,parents=True)
out.write_text(json.dumps(summary,ensure_ascii=False,indent=2,default=str),encoding='utf-8')
print('RESULT',sum(r['ok'] for r in rows),'/',len(rows),'HARNESS',sum(isinstance(r['actual'],dict) and 'harness_error' in r['actual'] for r in rows))
sys.exit(int(not all(r['ok'] for r in rows)))