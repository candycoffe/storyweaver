"""R07 safe fixtures only.  F05 real non-streaming writer, reviewer and truncation."""
import pytest,json,hashlib
from pathlib import Path
from app.config import get_settings
from app.models import NodeSummary
from app.llm.providers import FakeProvider
from app.llm.base import LLMResult
from app.errors import AppError
from app.llm.context_pack import build_content_context,fit_context_user
from test_qa_independent import record,instrument
from test_remediation_selection import chain
safe=json.loads((Path.cwd().parent/'docs/续写上下文/验收样本.json').read_text('utf-8-sig'))
@pytest.mark.parametrize('label',[c['id'] for k in ['suitcase','window'] for c in safe[k]['cases']]+['swap','absent'])
def test_public_history(client,db_session,monkeypatch,label):
    is_l=label.startswith('L')
    spec=safe['suitcase' if is_l else 'window']
    c=next((v for v in spec['cases'] if v['id']==label),spec['cases'][0])
    docs=[];summaries=[];need=[]
    if is_l:
        for i,(mark,size) in enumerate(zip(spec['marks'],c['length'])):
            docs.append((spec['body_start'].format(mark=mark)+spec['pad']*size)[:size])
            sf=spec['summary_forms'][c['summary']]
            if sf:summaries.append((i,sf.format(mark=mark)))
            need.append((i,mark))
    else:
        for i in range(100):
            alt=label in ('swap','absent')
            head=('南廊的水痕像鱼鳞。\n' if alt else spec['anchor']) if label!='absent' and i==(22 if alt else spec['anchor_i']-1) else ''
            if head:need.append((i,head.strip()))
            size=c['length']
            docs.append((head+spec['pad']*size)[:size])
            if not alt:summaries.append((i,(head+spec['summary_base'].format(i=i+1)+spec['summary_pad']*220)[:220]))
    task=spec['instruction'] if label not in ('swap','absent') else '她凝视南廊的水痕。'
    p,path=chain(db_session,docs,spec['node_summary'])
    for i,node in enumerate(path):
        node.title=spec['title'].format(i=i+1)
        node.summary=spec['node_summary']
    db_session.flush()
    sm={}
    for i,t in summaries:
        node=path[i];sm[node.id]=t
        db_session.add(NodeSummary(project_id=p.id,node_id=node.id,source_hash=hashlib.sha256(docs[i].encode()).hexdigest(),content_generation=node.content_generation,summary=t,status='active'))
    db_session.commit()
    cap=c.get('optional_chars',20000);monkeypatch.setattr(get_settings(),'context_budget_chars',cap)
    req=dict(preview=True,instruction=task)
    calls=instrument(monkeypatch,'她关上门，坐了下来。')
    res=client.post('/api/v1/nodes/'+path[-1].id+'/content:generate',json=req)
    assert res.status_code==200
    data=res.json();w=calls[0][2]
    refs=[(b['id'],z) for b in data['context_manifest'] if not b['dropped'] for z in b['source_refs'] if z.get('node_id')]
    def found(i,t):
        for kind,z in refs:
            if z['node_id']!=path[i].id or t not in w:continue
            if z.get('source_kind')=='summary' or 'summary' in kind or z.get('summary_id'):
                if t in sm.get(path[i].id,''):return True
            if 'start' in z:
                seg=docs[i][z['start']:z['end']]
                if t in seg and seg in w and hashlib.sha256(docs[i].encode()).hexdigest()==z['content_hash'] and str(z['revision'])==str(path[i].content_generation):return True
        return False
    results=[found(i,t) for i,t in need]
    tail=any(z.get('node_id')==path[-2].id and z.get('end')==len(docs[-1]) and docs[-1][z['start']:z['end']] in w for _,z in refs)
    extra=[x for x,z in refs if not is_l and z['node_id'] not in {path[i].id for i,_ in need}|{path[-2].id} and ('summary' in x or z.get('summary_id'))]
    retry=None
    if c.get('retry_chars'):
        ctx=build_content_context(session=db_session,project=p,node=path[-1],active_path=path,mode='generate',instruction=task,budget_chars=cap)
        retry=str(fit_context_user(ctx,(spec['retry_pad']*c['retry_chars'])[:c['retry_chars']]))
    record(label,calls=calls,refs=refs,found=results,tail=tail,retry=retry,extra_summary=extra,manifest=data['context_manifest'],source_ids=[n.id for n in path])
    print(label,results,tail,len(extra))
    assert all(results) and tail and not extra
    if not is_l:assert all(w.count(t)==1 for i,t in need)
    if retry:assert all(t in retry for _,t in need)
@pytest.mark.parametrize('truncate',[False,True])
def test_actual_rewrite(client,db_session,monkeypatch,truncate):
    _,path=chain(db_session,['花园里飘着雨。']*6,'傍晚。')
    start='石阶被雨打湿，屋檐滴下几滴水。'*590
    end='他觉得很孤独。'
    draft=start+end
    assert len(draft)>8100
    final='他把另一双筷子收了起来。'
    calls=[]
    monkeypatch.setattr(get_settings(),'content_model_windows',{get_settings().llm_model:65536})
    def write(self,*,system,user,max_tokens,**kwargs):
        calls.append(['W',system,user,max_tokens]);pos=sum(x[0]=='W' for x in calls)
        if truncate and pos==2:raise AppError(502,'LLM_TRUNCATED','截断',True)
        return LLMResult(draft if pos==1 else final,self.model,5,3,'stop')
    def review(self,*,system,user,**kwargs):
        answer=[dict(rule_id='semantic.hollow_assertion',severity='FAIL',excerpt=end,reason='未落到动作',suggestion='补充动作')] if end in user else []
        calls.append(['V',system,user,answer])
        return LLMResult(json.dumps({'findings':answer},ensure_ascii=False),self.model,5,3,'stop')
    monkeypatch.setattr(FakeProvider,'generate_json',review)
    monkeypatch.setattr(FakeProvider,'generate_text',write)
    res=client.post('/api/v1/nodes/'+path[-1].id+'/content:generate',json={'preview':True})
    data=res.json()
    record('long-'+str(truncate),calls=calls,response=data,status=res.status_code)
    w=[x for x in calls if x[0]=='W'];print(res.status_code,[x[0] for x in calls],[x[3] for x in w],len(draft))
    assert res.status_code==200 and data['content']==final and len(w)==2+int(truncate)
    assert all(draft in term[2] and end in term[2] for term in w[1:])
    if truncate:assert w[-1][3]>w[1][3] and w[-1][2]!=w[1][2]
