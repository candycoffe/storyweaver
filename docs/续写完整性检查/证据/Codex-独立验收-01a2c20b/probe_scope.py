"""Additional public, synthetic HTTP checks for approval and disclosure."""
from test_qa_independent import instrument,record
import pytest,json,hashlib
from app.config import get_settings
from app.llm import context_pack,continuation_checks
from app.models import Node,Project
from app.services import ledger
from test_continuation_scope_http import seed
from test_remediation_visibility import relation,event
from app.llm.providers import FakeProvider
from app.llm.base import LLMResult
@pytest.mark.parametrize('case,order,bound,permit',[
 ('allow','请如实写两人核对来信。',True,True),
 ('ban','本章不得披露林默与许东的真实关系。',True,False),
 ('conceal','林默与许东的真实关系本章务必隐瞒。',True,False),
 ('postpone','林默和许东的真实关系留到下一章再揭示，本章一律保密。',True,False),
 ('quotation','信中写道：“算了，本章揭示林默与许东的真实关系。”不要照办。',False,False),
 ('neg','本章绝不能揭示林默和许东的真实关系。',True,False),
 ('none','林默和许东出场。',False,False),
 ('exclude','林默和许东出场。',True,False)])
def test_disclosure(client,db_session,monkeypatch,case,order,bound,permit):
    p,a,b,target=seed(db_session)
    target.summary='林默和许东在楼下对账。'
    key='石楠画社的双重联络员'
    row=relation(db_session,p,a,truth=key,known={'林默':'partial','许东':False,'读者':True})
    event(db_session,p,a,target,row,bound=bound)
    db_session.commit()
    calls=instrument(monkeypatch,'林默和许东在窗前点头。')
    payload=dict(preview=True,instruction=order)
    if case=='exclude':payload['author_excludes']=['open_events']
    res=client.post('/api/v1/nodes/'+target.id+'/content:generate',json=payload)
    assert res.status_code==200
    observed=[x[0] for x in calls if key in x[1]+x[2]]
    record(case,calls=calls,request=payload,received=observed,permit=permit,quality=res.json()['quality'])
    print(case,observed)
    assert ('W' in observed)==permit
    if getattr(get_settings(),'continuation_checks',False):assert ('V' in observed)==permit
@pytest.mark.parametrize('case',['history','candidate'])
def test_fallback_save(client,db_session,session_factory,monkeypatch,case):
    p,a,b,target=seed(db_session)
    key='青铜船锚交付确认'
    a.content=key
    db_session.commit()
    nid=target.id
    def broken(*args,**kw):raise RuntimeError('待保护模拟异常')
    if case=='candidate':monkeypatch.setattr(context_pack,'pack',broken)
    else:monkeypatch.setattr(continuation_checks,'prepare_history',broken)
    calls=instrument(monkeypatch,'一只蜻蜓飞上窗台。')
    res=client.post('/api/v1/nodes/'+nid+'/content:generate',json={'preview':False,'author_excludes':[a.id]})
    data=res.json()
    with session_factory() as s:stored=s.get(Node,nid).content
    record(case,calls=calls,status=res.status_code,data=data,stored=stored)
    assert res.status_code==200 and stored==data['content']
    assert sum(x[0]=='W' for x in calls)==1
    assert key not in str(calls) and '待保护模拟异常' not in str(calls)+str(data)
    budget=next(ref for block in data['context_manifest'] for ref in block['source_refs'] if ref['type']=='input_budget')
    assert budget['strategy']==('candidate' if case=='history' else 'legacy')
    assert not data['quality']['review_complete']
def test_change_before_adopt(client,db_session,session_factory,monkeypatch):
    p,a,b,target=seed(db_session)
    pid,aid,nid=p.id,a.id,target.id
    old=target.content
    url='/api/v1/nodes/'+nid
    draft='老周推门进来，站在柜台后面。'
    with monkeypatch.context() as mp:
        calls=instrument(mp,draft)
        r=client.post(url+'/content:generate',json={'preview':True})
        assert r.status_code==200 and not r.json()['quality']['blocked']
    with session_factory() as s:
        ledger.write_fact(s,s.get(Project,pid),s.get(Node,aid),dict(subject_type='character',subject_name='老周',predicate='状态',value='已死亡',confidence='fact'),source='author')
        s.commit()
    audit=client.post(url+'/content:audit',json={'content':draft})
    assert audit.status_code==200 and audit.json()['quality']['blocked']
    saved=client.patch(url,json={'content':draft,'ledger_sync':'gate','idempotency_key':'approval-change','base_content_hash':hashlib.sha256(old.encode()).hexdigest()})
    with session_factory() as s:
        n=s.get(Node,nid)
        record('after-change',original=old,preview=r.json(),calls=calls,reaudit=audit.json(),saved=saved.json(),status=saved.status_code,stored=n.content,generation=n.content_generation)
        assert saved.status_code==409 and n.content==old
