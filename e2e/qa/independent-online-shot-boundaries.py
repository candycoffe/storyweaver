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

from app.llm.providers import FakeProvider
def sw09plan():
    pid=mkproj('bad planned beat'); n=mknode(pid,'蓝灯章','蓝灯在邮局。')
    api('POST',f'/nodes/{n}/select',{})
    old=api('POST',f'/projects/{pid}/shots',dict(node_id=n,narration='作者确认旧镜',beat='action'))
    orig=FakeProvider._shot_plan_shots
    calls=[]
    def bad(user):
        rows=orig(user)
        for row in rows: row['beat']='land'
        calls.append(len(rows))
        return rows
    with patch.object(FakeProvider,'_shot_plan_shots',staticmethod(bad)):
        created=api('POST',f'/projects/{pid}/shots:plan',dict(preview=True,replace_existing=True))
    job=api('GET',f"/shots-jobs/{created['id']}")
    apply=request('POST',f"/shots-jobs/{created['id']}/preview/apply",{})
    result=api('GET',f'/projects/{pid}/shots')
    old_kept=any(s['id']==old['id'] and s['narration']=='作者确认旧镜' for s in result['items'])
    real_beat=[s['beat'] for s in result['items']]
    record('SW-09','Fake batch preview with illegal beat may not apply or remove prior formal shot',bool(calls) and job.get('status') in ('partial','failed') and job.get('preview_state')=='incomplete' and job.get('last_error_code')=='PLAN_BEAT_INVALID' and apply.status_code>=400 and old_kept and 'land' not in real_beat,dict(fake_calls=calls,job_status=job.get('status'),preview_state=job.get('preview_state'),job_error=job.get('last_error_code'),apply_status=apply.status_code,apply_error=apply.json().get('error'),old_kept=old_kept,actual_formal_beats=real_beat))
def sw07locked():
    pid=mkproj('locked dependency');nid=mknode(pid,'邮局章','青禾推开门。')
    api('POST',f'/nodes/{nid}/select',{})
    card=api('POST',f'/projects/{pid}/setting-items',dict(type='character',name='青禾',appearance='青色长衣'))
    shot=api('POST',f'/projects/{pid}/shots',dict(node_id=nid,narration='作者确认旁白',visual_description='青禾看向门前',character_ids=[card['id']],shot_type='中景',angle='平视',camera_motion='固定',composition='三分',lighting='侧光',mood='安静',beat='action',start_state='青禾在门外',end_state='门半开'))
    sid=shot['id'];url=f'/shots/{sid}'
    old=api('POST',url+'/prompt:assemble',{})
    locked=api('POST',url+'/lock',{})
    api('PATCH',f"/setting-items/{card['id']}",dict(appearance='银灰短衣'))
    stale=api('GET',f'/projects/{pid}/shots')['items'][0]
    chk=api('GET',f'/projects/{pid}/export/check')
    attempt=request('POST',url+'/prompt:assemble',{})
    download=request('GET',f'/projects/{pid}/export?format=md')
    unconfirmed=request('POST',url+'/unlock',{})
    api('POST',url+'/unlock',dict(confirm=True))
    rebuilt=api('POST',url+'/prompt:assemble',{})
    record('SW-07','locked shot dependency invalidation blocks export/rebuild until explicit unlock', bool(locked['approved_at']) and bool(stale['approved_at']) and stale.get('prompt_stale') is True and stale['positive_prompt']==old['positive_prompt'] and 'E07_STALE_PROMPT' in chk.get('blocking_codes',[]) and attempt.status_code==409 and download.status_code==422 and unconfirmed.status_code==422 and not rebuilt.get('prompt_stale') and '银灰短衣' in rebuilt['positive_prompt'],dict(locked=bool(locked['approved_at']),stale_locked=bool(stale['approved_at']),stale_flag=stale.get('prompt_stale'),old_prompt_kept=stale['positive_prompt']==old['positive_prompt'],blocking=chk.get('blocking_codes'),locked_reassemble_status=attempt.status_code,download_status=download.status_code,unconfirmed_unlock=unconfirmed.status_code,rebuild_stale=rebuilt.get('prompt_stale'),new_appearance='银灰短衣' in rebuilt['positive_prompt']))
for ix,fn in [('SW-09',sw09plan),('SW-07',sw07locked)]:test(ix,'supplement',fn)
out.write_text(json.dumps(dict(root=str(root),rows=rows),ensure_ascii=False,indent=2,default=str),encoding='utf-8')
print('SUMMARY',sum(r['ok'] for r in rows),len(rows),flush=True)
sys.exit(0 if all(r['ok'] for r in rows) else 1)
