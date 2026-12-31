"""Isolated functional QA for one narrowly documented Chinese time-rule boundary; zero live service calls."""
import hashlib,json,os,pathlib,sys,tempfile,traceback
root=pathlib.Path(sys.argv[1]).resolve();out=pathlib.Path(sys.argv[2]).resolve();tmp=pathlib.Path(tempfile.mkdtemp(prefix='sw-qa-clock-fixture-'))
os.environ.update(STORYWEAVER_DATABASE_URL='sqlite:///'+(tmp/'t.db').as_posix(),STORYWEAVER_UPLOAD_DIR=str(tmp/'uploads'),STORYWEAVER_LLM_PROVIDER='fake',STORYWEAVER_LLM_MODEL='fake-test',STORYWEAVER_DEEPSEEK_API_KEY='',STORYWEAVER_MINIMAX_API_KEY='',STORYWEAVER_CONTINUATION_STRATEGY='candidate',STORYWEAVER_CONTINUATION_CHECKS='true',STORYWEAVER_AUTH_MODE='local',STORYWEAVER_AGENT_INLINE='true',STORYWEAVER_LEDGER_SYNC_INLINE='true',STORYWEAVER_SUMMARY_REFRESH_ENABLED='false',PYTHONDONTWRITEBYTECODE='1')
sys.path.insert(0,str(root/'backend'))
from app.config import get_settings
from app.main import app
from app.db import get_db,create_engine_for,init_db
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker
cfg=get_settings();assert cfg.llm_provider=='fake' and cfg.database_url.endswith('/t.db')
eng=create_engine_for(cfg.database_url);init_db(eng);sf=sessionmaker(bind=eng,autoflush=False,expire_on_commit=False)
def override():
    with sf() as db:yield db
app.dependency_overrides[get_db]=override
c=TestClient(app,raise_server_exceptions=False)
def api(m,p,v=None):
    r=c.request(m,'/api/v1'+p,**({'json':v} if v is not None else {}));assert 200<=r.status_code<300,(r.status_code,r.text[:240]);return r.json() if r.content else None
def check(label,rule,original,draft,contradiction):
    pid=api('POST','/projects',{'title':'独立时分规则对照'+label})['id'];pr='/projects/'+pid
    api('PATCH',pr,{'story_bible':{'logline':'虚构短篇','characters':'钟楼看守人','world':'青屿港有一座白塔。','rules':rule,'tone':'现实主义','ending_direction':'开放'}})
    first=api('POST',pr+'/nodes',dict(title='第一章',content=original,summary='钟声',core='听见报时'))
    n=api('POST',pr+'/nodes',dict(title='第二章',content='',summary='回应钟声',core='传递消息',parent_id=first['id']))
    api('POST','/nodes/'+n['id']+'/select',{});rs=api('POST','/nodes/'+n['id']+'/content:audit',{'content':draft})
    wc=[x for x in rs.get('conflicts',[]) if x.get('rule_id')=='world.fixed_rule_denial']
    evidence=dict(label=label,rule=rule,confirmedChapter=original,draft=draft,expectedExplicitWorldConflict=contradiction,worldConflicts=[dict(rule=x.get('rule_id'),ledger_entry=x.get('ledger_entry'),excerpt=x.get('excerpt'),suggestion=x.get('suggestion')) for x in wc],otherRules=[x.get('rule_id') for x in rs.get('conflicts',[]) if x not in wc],semantic=rs.get('quality',{}).get('semantic'),formalTargetUnchanged=api('GET','/nodes/'+n['id'])['content']=='')
    evidence['matchesExpectation']=bool(wc)==contradiction and evidence['formalTargetUnchanged'];return evidence
exact='青屿港白塔只在凌晨三点二十报时，其他时间不能报时。'
loose='白塔每天固定三点二十报时。'
confirmed='凌晨三点二十，青屿港的白塔准时报时。钟楼看守人把钥匙收进衣袋。'
looseConfirmed='白塔在三点二十报时。钟楼看守人把钥匙收进衣袋。'
cases=[('正式原例',exact,confirmed,'青屿港的白塔只在正午报时，从不在凌晨三点二十报时。',True),('时段词和排他词略去但否定同字面的钟点',loose,looseConfirmed,'白塔只在正午报时，从不在三点二十报时。',True),('短句直接否定同一钟点',loose,looseConfirmed,'白塔从不在三点二十报时。',True),('临时一天未报不能判成永久矛盾',loose,looseConfirmed,'今天白塔的钟没响，钟楼看守人忧心忡忡。',False),('原样确认不会误报',loose,looseConfirmed,'白塔依然在三点二十报时。',False)]
rows=[check(*t) for t in cases]
out.write_text(json.dumps({'mode':'offline temporary SQLite/Fake', 'rows':rows},ensure_ascii=False,indent=2),encoding='utf-8')
for r in rows:print(r['label'],r['matchesExpectation'],len(r['worldConflicts']),r['otherRules'])