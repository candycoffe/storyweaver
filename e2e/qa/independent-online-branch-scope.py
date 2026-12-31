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
A_END="A_ONLY_NORTH_END_0445"
B_TEXT="B_ONLY_SOUTH_RED_KEY_0445"
ROOT_END="SHARED_ROOT_END_0445"
def setup_case(name, include_b=False):
    pid=mkproj('branch scope '+name)
    root_id=mknode(pid,'根章 开封','旧字。')
    a=mknode(pid,'A线 独占北门','A_ONLY_NORTH_BLUE_FEATHER_0445 青禾到北门见蓝色琉璃羽毛。',root_id)
    b=mknode(pid,'B线 独占南门',B_TEXT+' 青禾到南门捡到桐木赤钥。',root_id)
    api('POST',f'/nodes/{a}/select',{})
    def shot(n, label, end):
        return api('POST',f'/projects/{pid}/shots',dict(node_id=n,narration=label,visual_description=label,shot_type='中景',angle='平视',camera_motion='固定',composition='三分',lighting='侧光',mood='安静',beat='action',start_state='镜头开始',end_state=end,positive_prompt=label,mode='handoff'))
    common=shot(root_id,'共享根镜',ROOT_END)
    a_locked=shot(a,'A锁定镜独有北门', 'A_LOCKED_END_0445')
    a_locked=api('POST',f"/shots/{a_locked['id']}/lock",{})
    a_last=shot(a,'A未锁最后镜独有北门',A_END)
    api('POST',f'/nodes/{b}/select',{})
    b_old=shot(b,'B原镜','B_OLD_SHOT_END') if include_b else None
    return pid,root_id,a,b,common,a_locked,a_last,b_old
def list_shots(pid):
    return api('GET',f'/projects/{pid}/shots')['items']
def exact_sibling(items,siblings):
    got={s['id']:s for s in items}
    return all(s['id'] in got and got[s['id']]['node_id']==s['node_id'] and got[s['id']]['narration']==s['narration'] and got[s['id']]['end_state']==s['end_state'] and bool(got[s['id']].get('approved_at'))==bool(s.get('approved_at')) for s in siblings)
def append_case():
    pid,root_id,a,b,common,al,au,_=setup_case('append')
    chk=api('GET',f'/projects/{pid}/shots/checks')
    export=api('GET',f'/projects/{pid}/export/check')
    issue_text=json.dumps(chk['checks']['issues'],ensure_ascii=False)
    scope_ok=chk['path_covered']==1 and chk['path_total']==2 and 'E01_COVERAGE' in export.get('blocking_codes',[]) and '当前路径之外' not in issue_text
    record('SW14-EXT2','current-path pre-check and export exclude legitimate sibling shots',scope_ok,dict(path_covered=chk['path_covered'],path_total=chk['path_total'],shot_issues=chk['checks']['issues'],export_codes=export.get('blocking_codes'),offpath_error='当前路径之外' in issue_text))
    captured=[]
    orig=FakeProvider._shot_plan_shots
    def mimic(user):
        captured.append(user)
        result=orig(user)
        if A_END in user and result:
            result[0]['visual_description']='不应继承的A北门 '+A_END
            result[0]['start_state']=A_END
        return result
    with patch.object(FakeProvider,'_shot_plan_shots',staticmethod(mimic)):
        job=api('POST',f'/projects/{pid}/shots:plan',dict(preview=True,replace_existing=False))
    final=api('GET',f"/shots-jobs/{job['id']}")
    pv=json.dumps(final.get('preview_shots') or [],ensure_ascii=False)
    still=exact_sibling(list_shots(pid),[al,au])
    no_a=bool(captured) and all(A_END not in x and 'A_ONLY_NORTH_BLUE_FEATHER_0445' not in x for x in captured)
    record('SW14-EXT1','append current path must not carry sibling previous_end into model prompt or preview',no_a and A_END not in pv and bool(final.get('preview_shots')) and still,dict(job_status=final['status'],preview_state=final.get('preview_state'),calls=len(captured),a_end_in_prompt=any(A_END in x for x in captured),a_body_in_prompt=any('A_ONLY_NORTH_BLUE_FEATHER_0445' in x for x in captured),shared_end_in_prompt=any(ROOT_END in x for x in captured),b_body_in_prompt=any(B_TEXT in x for x in captured),a_marker_in_preview=A_END in pv,a_siblings_unchanged=still))
def replace_case(kind):
    pid,root_id,a,b,common,al,au,b_old=setup_case(kind,include_b=True)
    sibs=[get for get in list_shots(pid) if get['node_id']==a]
    if kind=='preview':
        job=api('POST',f'/projects/{pid}/shots:plan',dict(preview=True,replace_existing=True))
        final=api('GET',f"/shots-jobs/{job['id']}")
        applied=request('POST',f"/shots-jobs/{job['id']}/preview/apply",{})
        items=list_shots(pid)
        kept=exact_sibling(items,sibs)
        old_active_removed=not any(x['id']==b_old['id'] for x in items)
        undo=request('POST',f"/shots-jobs/{job['id']}/preview/undo",{})
        undone=list_shots(pid)
        old_restored=any(x['id']==b_old['id'] and x['narration']==b_old['narration'] for x in undone)
        record('SW14-EXT3','preview replacement and undo preserve locked and unlocked sibling shots',applied.status_code==200 and kept and old_active_removed and undo.status_code==200 and exact_sibling(undone,sibs) and old_restored,dict(apply_status=applied.status_code,preview_state=final.get('preview_state'),siblings_kept=kept,old_active_removed=old_active_removed,undo_status=undo.status_code,siblings_after_undo=exact_sibling(undone,sibs),old_active_restored=old_restored))
    elif kind=='background':
        job=api('POST',f'/projects/{pid}/shots:plan',dict(preview=False,replace_existing=True))
        final=api('GET',f"/shots-jobs/{job['id']}")
        items=list_shots(pid)
        kept=exact_sibling(items,sibs)
        old_active_removed=not any(x['id']==b_old['id'] for x in items)
        record('SW14-EXT3','legacy background replacement does not delete sibling shots',final['status']=='succeeded' and kept and old_active_removed,dict(job_status=final['status'],siblings_kept=kept,old_active_removed=old_active_removed))
    else:
        res=request('POST',f'/projects/{pid}/shots:generate',dict(replace_existing=True))
        items=list_shots(pid)
        kept=exact_sibling(items,sibs)
        old_active_removed=not any(x['id']==b_old['id'] for x in items)
        record('SW14-EXT3','legacy synchronous replacement does not delete sibling shots',res.status_code==200 and kept and old_active_removed,dict(status=res.status_code,siblings_kept=kept,old_active_removed=old_active_removed))
test('SW14','append',append_case)
for kind in ('preview','background','sync'):test('SW14',kind,lambda kind=kind:replace_case(kind))
out.write_text(json.dumps(dict(root=str(root),rows=rows),ensure_ascii=False,indent=2,default=str),encoding='utf-8')
print('SUMMARY',sum(r['ok'] for r in rows),len(rows),flush=True)
sys.exit(0 if all(r['ok'] for r in rows) else 1)
