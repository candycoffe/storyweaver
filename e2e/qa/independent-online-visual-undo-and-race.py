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

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
def shot_at(pid,card,n):
    api('POST',f'/nodes/{n}/select',{})
    ss=api('POST',f'/projects/{pid}/shots',dict(node_id=n,narration='作者旁白',visual_description='青禾在门前',character_ids=[card['id']],shot_type='中景',angle='平视',camera_motion='固定',composition='三分',lighting='侧光',mood='安静',beat='action',start_state='青禾在门外',end_state='门半开'))
    return api('POST',f"/shots/{ss['id']}/prompt:assemble",{})
def getcard(pid,cid):
    return next(x for x in api('GET',f'/projects/{pid}/setting-items')['items'] if x['id']==cid)
def getshot(pid,sid):
    return next(x for x in api('GET',f'/projects/{pid}/shots')['items'] if x['id']==sid)
def semantic(item):
    return {k:v for k,v in item.items() if k not in ('updated_at','revision')}
def swvisual():
    pid=mkproj('visual preview undo');n=mknode(pid,'青禾章','青禾推开邮局门。')
    card=api('POST',f'/projects/{pid}/setting-items',dict(type='character',name='青禾',role='原角色',description='原描述',appearance='青色长衣',outfit='原服装',traits={'aliases':['原别名'],'age':'20'},tags=['原标签'],lock_words=[{'id':'lock-test','label':'服装','words':'红色袖口','controls':['clothing']}],reference_images=[{'path':'/uploads/sample.png','name':'仅测试引用','uploaded_at':'2026-01-01T00:00:00Z'}]))
    cid=card['id'];url=f'/setting-items/{cid}';shot=shot_at(pid,card,n);sid=shot['id']
    preview=api('POST',url+'/generate',{'preview':True})
    preview_kept=getcard(pid,cid)==card and getshot(pid,sid)['positive_prompt']==shot['positive_prompt'] and getshot(pid,sid).get('prompt_stale',False) is False
    selected={key:preview['item'][key] for key in ['description','appearance','traits','tags']}
    adopted=api('POST',url+'/apply-preview',{'base_fingerprint':preview['base_fingerprint'],'fields':selected})
    after=getcard(pid,cid);stale_after=getshot(pid,sid);blocked_after=api('GET',f'/projects/{pid}/export/check')['blocking_codes']
    preserve=all(after[key]==card[key] for key in ['name','role','outfit','reference_images','lock_words'])
    aliases='原别名' in after.get('traits',{}).get('aliases',[]) and '原标签' in after['tags']
    reassembled=api('POST',f'/shots/{sid}/prompt:assemble',{})
    undo_fields={key:adopted['previous_fields'][key] for key in selected}
    undone=request('POST',url+'/apply-preview',{'base_fingerprint':adopted['fingerprint'],'fields':undo_fields,'undo':True})
    restored=getcard(pid,cid);stale_undo=getshot(pid,sid);blocked_undo=api('GET',f'/projects/{pid}/export/check')['blocking_codes']
    equals=semantic(restored)==semantic(card)
    revisions=[card.get('revision'),after.get('revision'),restored.get('revision')]
    tokens_changed=all(isinstance(v,str) and len(v)==64 for v in revisions) and len(set(revisions))==3
    rr=request('PATCH',url+'?expected_revision='+str(card.get('revision')),{'appearance':'不能用采用前的revision覆盖撤销'})
    stale_without_change=rr.status_code==409 and semantic(getcard(pid,cid))==semantic(restored)
    record('SW-03','previous successful visual undo restores same semantic record, keeps author fields/revision',preview_kept and selected['appearance']!=card['appearance'] and preserve and aliases and undone.status_code==200 and equals and tokens_changed and stale_without_change,dict(preview_kept=preview_kept,selected_appearance=selected['appearance'],old_appearance=card['appearance'],author_fields_preserved=preserve,aliases_tags_preserved=aliases,undo_status=undone.status_code,semantic_exact=equals,old_revision=card.get('revision'),applied_revision=after.get('revision'),restored_revision=restored.get('revision'),three_distinct_revision=tokens_changed,old_revision_patch=rr.status_code,stale_without_change=stale_without_change))
    record('SW-07','visual AI adoption AND undo invalidate referenced assembled shot',stale_after.get('prompt_stale') is True and 'E07_STALE_PROMPT' in blocked_after and not reassembled.get('prompt_stale') and stale_undo.get('prompt_stale') is True and 'E07_STALE_PROMPT' in blocked_undo,dict(stale_after_AI=stale_after.get('prompt_stale'),blocked_after_AI=blocked_after,after_reassemble=reassembled.get('prompt_stale'),stale_after_undo=stale_undo.get('prompt_stale'),blocked_after_undo=blocked_undo))
    stale_prev=api('POST',url+'/generate',{'preview':True})
    manual=api('PATCH',url,{'role':'另一标签的真实手动修改'})
    stale_apply=request('POST',url+'/apply-preview',{'base_fingerprint':stale_prev['base_fingerprint'],'fields':{'appearance':'陈旧覆盖'}})
    p=api('POST',url+'/generate',{'preview':True})
    new=api('POST',url+'/apply-preview',{'base_fingerprint':p['base_fingerprint'],'fields':{'appearance':p['item']['appearance']}})
    api('PATCH',url,{'description':'作者新描述不可覆盖'})
    stale_undo=request('POST',url+'/apply-preview',{'base_fingerprint':new['fingerprint'],'fields':{'appearance':new['previous_fields']['appearance']},'undo':True})
    keep=getcard(pid,cid)
    record('SW-03','stale AI adoption/undo cannot overwrite concurrent manual changes',stale_apply.status_code==409 and stale_undo.status_code==409 and keep['role']=='另一标签的真实手动修改' and keep['description']=='作者新描述不可覆盖',dict(stale_apply=stale_apply.status_code,stale_undo=stale_undo.status_code,role=keep['role'],description=keep['description']))
def swrace():
    for kind in ('project','setting','shot'):
        pid=mkproj('race '+kind); n=mknode(pid,'测试章','测试正文。')
        if kind=='project':
            url=f'/projects/{pid}';initial=api('GET',url);refetch=lambda:api('GET',url)
            fields=('title','inspiration')
        elif kind=='setting':
            initial=api('POST',f'/projects/{pid}/setting-items',dict(type='character',name='测试人物',description='原描述',outfit='原服装'));cid=initial['id'];url=f'/setting-items/{cid}';refetch=lambda:getcard(pid,cid);fields=('description','outfit')
        else:
            initial=api('POST',f'/projects/{pid}/shots',dict(node_id=n,narration='原旁白',visual_description='原画面'));sid=initial['id'];url=f'/shots/{sid}';refetch=lambda:getshot(pid,sid);fields=('narration','visual_description')
        r=initial.get('revision')
        suffix='?expected_revision='+r if r else ''
        gate=Barrier(2)
        def submit(index):
            c=TestClient(app,raise_server_exceptions=False)
            gate.wait()
            res=c.patch('/api/v1'+url+suffix,json={fields[index]:'并发写入'+str(index)})
            return res.status_code
        with ThreadPoolExecutor(max_workers=2) as ex:
            st=list(ex.map(submit,[0,1]))
        last=refetch()
        winners=[i for i,status in enumerate(st) if status==200]
        strict=len(winners)==1 and sorted(st)==[200,409] and last[fields[winners[0]]]=='并发写入'+str(winners[0]) and last[fields[1-winners[0]]]==initial[fields[1-winners[0]]]
        record('SW-03',kind+' simultaneous two-HTTP same-revision CAS',strict,dict(statuses=st,winner=winners,initial_revision=r,final_revision=last.get('revision'),initial={f:initial[f] for f in fields},actual={f:last[f] for f in fields}))
for ix,fn in [('SW-03',swvisual),('SW-03',swrace)]:test(ix,'visual undo / concurrency supplement',fn)
out.write_text(json.dumps(dict(root=str(root),rows=rows),ensure_ascii=False,indent=2,default=str),encoding='utf-8')
print('SUMMARY',sum(r['ok'] for r in rows),len(rows),flush=True)
sys.exit(0 if all(r['ok'] for r in rows) else 1)
