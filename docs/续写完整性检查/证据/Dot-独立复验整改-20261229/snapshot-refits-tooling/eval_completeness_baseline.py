"""Offline public HTTP baseline/enhanced replay with independent real Fake-boundary capture.

Run from an isolated checkout's backend with a loopback-only sitecustomize guard.
Input and judgment files must be frozen before execution. Never use remote providers.
"""
from __future__ import annotations
import argparse, copy, hashlib, json, os, re, socket, sys, tempfile, time, uuid
from collections import Counter
from pathlib import Path

def sha(s): return hashlib.sha256(s.encode()).hexdigest()
def write(path,data):
    raw=json.dumps(data,ensure_ascii=False,indent=1)+'\n'
    with path.open('x',encoding='utf8') as out:out.write(raw)
def ident(*parts):return str(uuid.uuid5(uuid.NAMESPACE_URL,"storyweaver.public.complete/"+"/".join(map(str,parts))))
def setup(source,temp,mode):
    source=Path(source).resolve()
    if (source/'.env').exists() or source != Path('D:\\故事编织机\\.git\\dot-takeover\\completeness-20261229-independent-fix01\\snapshot\\backend').resolve() or os.getenv('SW_TEST_NETWORK_GUARD')!='1':
        raise SystemExit('refuse non-isolated checkout/environment')
    try:socket.getaddrinfo('network-denied.invalid',443)
    except OSError as e:assert 'prohibits' in str(e)
    else:raise RuntimeError('missing offline guard')
    for key in list(os.environ):
        if ('API_KEY' in key or 'TOKEN' in key or key.startswith('STORYWEAVER_')):os.environ.pop(key,None)
    os.environ.update(STORYWEAVER_LLM_PROVIDER='fake',STORYWEAVER_LLM_MODEL='fake-metrics',
        STORYWEAVER_DATABASE_URL='sqlite:///'+(Path(temp)/'boot.db').as_posix(), STORYWEAVER_UPLOAD_DIR=str(Path(temp)/'uploads'),
        STORYWEAVER_SUMMARY_REFRESH_ENABLED='false',STORYWEAVER_LEDGER_SYNC_INLINE='true',STORYWEAVER_AGENT_INLINE='true',
        STORYWEAVER_ACCESS_LOG_ENABLED='false',STORYWEAVER_CONTINUATION_STRATEGY='candidate',STORYWEAVER_CONTINUATION_CHECKS=mode,
        STORYWEAVER_CONTEXT_BUDGET_CHARS='20000', STORYWEAVER_CONTEXT_TOTAL_BUDGET_CHARS='30000',
        STORYWEAVER_CONTENT_MODEL_WINDOWS='{"fake-metrics":65536}',STORYWEAVER_DEEPSEEK_API_KEY='',STORYWEAVER_MINIMAX_API_KEY='')
    sys.path.insert(0,str(source))
    import app
    from app.config import get_settings
    assert Path(app.__file__).resolve().is_relative_to(source)
    c=get_settings()
    assert c.llm_provider=='fake' and c.continuation_strategy=='candidate' and c.content_model_windows=={'fake-metrics':65536}
    return dict(source=str(source),entry=app.__file__,python=sys.version,provider=c.llm_provider,model=c.llm_model,strategy=c.continuation_strategy,
                incremental=getattr(c,'continuation_checks',False),database='fresh temporary local SQLite only',net='external DNS denied in preflight',budget=c.context_budget_chars,
                total_budget=c.context_total_budget_chars,windows=c.content_model_windows,default_output=c.max_output_tokens)

def seed(s,f):
    from app.models import Project,Node,NarrativeFact,NarrativeEvent,CharacterRelation,NodeSummary
    from app.services.ledger_sync import content_hash
    name=f["name"];p=Project(id=ident(name,"project"),title=f["title"]);s.add(p);s.flush()
    path=[]
    for i,txt in enumerate(f["bodies"]+[""]):
        n=Node(id=ident(name,"chapter",i),project_id=p.id,parent_id=(path[-1].id if path else None),title=f'河岸纪事·{i+1}',
               summary=f["plan"] if i==len(f["bodies"]) else "",content=txt,writing_mode="human",status="selected",source="human",order_index=i)
        s.add(n);s.flush()
        if path:path[-1].selected_child_id=n.id
        path.append(n)
    for i,txt in f.get("summaries",[]):s.add(NodeSummary(id=ident(name,"summary",i),project_id=p.id,node_id=path[i].id,source_hash=content_hash(path[i].content),summary=txt,status='active'))
    for k,(i,obj,pred,val) in enumerate(f.get("facts",[])):
        s.add(NarrativeFact(id=ident(name,"fact",k),project_id=p.id,subject_type=(f.get("fact_types") or ["prop"]*len(f["facts"]))[k],subject_name=obj,predicate=pred,value=val,source="author",evidence=val,valid_from_node=path[i].id))
    for k,entry in enumerate(f.get('relations',[])):
        d=dict(entry);known=d.pop('known_by');s.add(CharacterRelation(id=ident(name,"relation",k),project_id=p.id,valid_from_node=path[0].id,known_by_json=json.dumps(known,ensure_ascii=False),**d))
    for k,entry in enumerate(f.get("events",[])):
        at=path[0]
        if entry.get('branch'):
            at=Node(id=ident(name,"side",k),project_id=p.id,parent_id=path[0].id,title="岔路",summary="",content='两人核对了称呼，但这次同行不在正路上。',status="selected",source="human")
            s.add(at);s.flush()
        if 'recovery_at' in entry:
            from app.services import ledger
            payload=dict(kind='reveal',state='planned',description="同事在河岸核对来信",related=[ident(name,"relation",entry["rel_index"])],planned_reveal_node=path[-1].id)
            row,_=ledger.write_event(s,p,path[0],payload,source='author')
            s.commit()
            payload.update(state='recovered',id=row.id)
            done,_=ledger.write_event(s,p,path[entry['recovery_at']],payload,source='author')
            assert done.id==row.id and done.state=='recovered' and done.recovered_node==path[entry['recovery_at']].id
            s.commit()
            _,_,state=ledger.collect_valid(s,p.id,[],path[-1].id,include_recovered=True)
            assert any(e.id==row.id and e.state=='recovered' for e in state)
            continue
        s.add(NarrativeEvent(id=ident(name,"event",k),project_id=p.id,kind='reveal',state=entry["state"],description="同事在河岸核对来信",planted_node=at.id,
              related_json=json.dumps([ident(name,"relation",entry["rel_index"])]),planned_reveal_node=path[-1].id if entry["bind"] else None))
    for j in range(f.get("stress_records",0)):
        stem=f"偏院{j}号";node=path[j%(len(path)-1)].id
        if j%3==0:s.add(NarrativeFact(id=ident(name,'noise',j),project_id=p.id,subject_type="prop",subject_name=stem+"布包",predicate="位置",value="西门仓库的红木长椅下",source="author",valid_from_node=node))
        elif j%3==1:s.add(CharacterRelation(id=ident(name,'noise',j),project_id=p.id,a_name=stem+"账房",b_name=stem+"伙计",surface="负责同一柜台的账目",facade=False,valid_from_node=node))
        else:s.add(NarrativeEvent(id=ident(name,'noise',j),project_id=p.id,kind="foreshadow",state="planted",description=stem+"河道告示尚未寄出去。",planted_node=node))
    s.commit()
    return p.id,[n.id for n in path]

class Probe:
    def __init__(self):
        from app.llm.providers import FakeProvider
        from app.llm.context_manifest import estimate_tokens
        from app.llm.base import LLMResult
        self.calls=[];self.f=None; self.orig={};self.hit=Counter()
        for method in ('generate_text','generate_json'):
            self.orig[method]=getattr(FakeProvider,method)
            def wrap(obj,*,_method=method,**kw):
                system,user=str(kw.get('system','')),str(kw.get('user',''))
                task=kw.get('task') or 'writer';self.hit[task]+=1;idx=self.hit[task]-1
                row={"method":_method,"task":task,"attempt":idx+1,"system":system,"user":user,"system_chars":len(system),"user_chars":len(user),
                     "estimated_tokens":estimate_tokens(system)+estimate_tokens(user),"max_output":kw.get("max_tokens"),"model":obj.model}
                self.calls.append(row)
                try:
                    fixed=self.f.get('drafts') if task=='writer' else self.f.get('reviews') if task=='semantic_audit' else None
                    if fixed:
                        value=fixed[min(idx,len(fixed)-1)]
                        if isinstance(value,dict) and '_raise' in value:raise TimeoutError("匿名评测注入超时")
                        if self.f.get("response_mode")=="evidence" and task=="semantic_audit":
                            value=value['seen'] if value['if_text'] in user else value['unseen']
                        value=value if isinstance(value,str) else json.dumps(value,ensure_ascii=False)
                        result=LLMResult(text=value, model=obj.model,prompt_tokens=estimate_tokens(system)+estimate_tokens(user),completion_tokens=estimate_tokens(value),finish_reason="stop")
                    else:result=self.orig[_method](obj,**kw)
                except Exception as err:
                    row.update(status="error",exception=type(err).__name__); raise
                row.update(status="ok",finish=result.finish_reason,output_chars=len(result.text),output_sha=sha(result.text),reply=result.text)
                return result
            setattr(FakeProvider,method,wrap)
    def reset(self,f):self.calls.clear();self.hit.clear();self.f=f

def verify(f,expect,manifest,trace,ids):
    from app.llm.context_manifest import content_hash
    w=next((x['user'] for x in trace if x['task']=='writer'),'');v=next((x['user'] for x in trace if x['task']=='semantic_audit'),'')
    def refs(term):
        result=[]
        for block in manifest:
            if block.get("dropped"):continue
            for r in block.get("source_refs",[]):
                nxt=r.get("node_id")
                if nxt not in ids[:-1] or r.get("source_kind") not in ('text','original','passage','chapter_text','node','ancestor','full_text') and r.get('type')!='node':continue
                body=f["bodies"][ids.index(nxt)]
                a,b=r.get("start"),r.get("end")
                if isinstance(a,int) and isinstance(b,int) and 0<=a<b<=len(body) and term in body[a:b] and body[a:b] in w:
                    result.append(dict(block=block['id'],order=ids.index(nxt),start=a,end=b,hash_matches=r.get("content_hash")==content_hash(body),revision=r.get("revision"),revision_matches=str(r.get("revision"))=="0",source_kind=r.get("source_kind")))
        return result
    writer=[]
    for t in expect["writer"]:
        matches=refs(t); is_relation=expect["group"]=='letter'
        writer.append(dict(term=t,in_message=t in w,valid_refs=matches,valid=(any(r["hash_matches"] and r["revision_matches"] for r in matches) if not is_relation else t in w and any(b.get('source_refs') and 'relation' in str(b.get('id','')) for b in manifest))))
    # Match only historical comparison region, not text in the draft or instructions.
    pos=v.find('【前文原文'); end=v.find('输出 JSON')
    draft=f["drafts"][0]
    hist=v[pos:end] if 0<=pos<end else v.replace(str(draft),'') if isinstance(draft,str) else v
    if pos<0 and end>0:pos=v.find("\n【历史对照】")
    if pos>=0 and end>pos:hist=v[pos:end]
    return dict(writer=writer,review=[dict(term=t,in_comparison=t in hist) for t in expect["review"]],
        forbidden=[dict(term=t,writer=t in w,reviewer=t in v) for t in expect["forbid"]],
        comparison_chars_legacy=len(hist) if pos>=0 and end>pos and "【前文原文" in hist else None,comparison_chars_new=len(hist.rstrip("\n")) if pos>=0 and end>pos and "【历史对照】" in hist else (0 if "【待审正文】" in v else None),review_remaining_after_removing_draft=len(v)-len(draft) if isinstance(draft,str) and draft in v else None,
        route_calls=dict(Counter(x['task'] for x in trace)))

def main():
    a=argparse.ArgumentParser();a.add_argument('--source',required=True,type=Path);a.add_argument('--fixtures',required=True,type=Path);a.add_argument('--output',required=True,type=Path)
    a.add_argument('--checks',choices=['true','false'],default='false');a.add_argument('--cases',nargs='*');a.add_argument('--replay',type=int,default=2); args=a.parse_args()
    cases=json.loads((args.fixtures/'inputs.json').read_text('utf8'));rules=json.loads((args.fixtures/'judgments.json').read_text('utf8'))
    if args.cases:cases=[c for c in cases if c['name'] in args.cases]
    args.output.mkdir(exist_ok=False,parents=True)
    with tempfile.TemporaryDirectory(prefix='weaver-public-metrics-') as tmp:
        info=setup(args.source,tmp,args.checks);write(args.output/'environment.json',info)
        from app.config import get_settings
        from app.db import create_engine_for,get_db,init_db
        from app.models import LLMCall
        from app.main import app
        from fastapi.testclient import TestClient
        from sqlalchemy.orm import sessionmaker
        from sqlalchemy import event,select
        engine=create_engine_for('sqlite:///'+(Path(tmp)/'measure.db').as_posix());init_db(engine)
        sess=sessionmaker(bind=engine,autoflush=False,expire_on_commit=False)
        def override():
            with sess() as s:yield s
        app.dependency_overrides[get_db]=override;client=TestClient(app);probe=Probe();sql=[]
        @event.listens_for(engine,'before_cursor_execute')
        def cap(conn,cursor,statement,pars,ctx,many):
            if statement.lstrip().upper().startswith('SELECT'):sql.append(re.sub(r'\s+',' ',statement).strip().split(' FROM ')[-1].split(' ')[0])
        summary=[]
        for f in cases:
            with sess() as s:pid,ids=seed(s,f)
            get_settings().context_budget_chars=f['budget']
            signatures=[]
            for run in range(args.replay):
                probe.reset(f);sql.clear();t=time.perf_counter()
                r=client.post(f"/api/v1/nodes/{ids[-1]}/content:generate",json=dict(preview=True,instruction=f['request']))
                elapsed=(time.perf_counter()-t)*1000;sqls=Counter(sql);res=r.json();manifest=res.get("context_manifest",[]);q=res.get('quality',{})
                sig=sha(json.dumps([[[c['task'],c['system'],c['user'],c.get("reply"),c.get("status")] for c in probe.calls],[(b['id'],b.get('dropped'),b.get('reason'),b.get('source_refs',[])) for b in manifest],q],ensure_ascii=False,sort_keys=True,default=str))
                signatures.append(sig)
                check=verify(f,rules[f['name']],manifest,probe.calls,ids)
                with sess() as s:db_calls=[dict(endpoint=x.endpoint,status=x.status,model=x.model) for x in s.scalars(select(LLMCall).where(LLMCall.project_id==pid)).all()]
                row=dict(case=f["name"],run=run,status=r.status_code,elapsed_ms=elapsed,sql=dict(sqls),select_count=sum(sqls.values()),output=res.get("content"),quality=q,
                     manifest=manifest,actual_calls=copy.deepcopy(probe.calls),call_log_cumulative=db_calls,digests=sig,checks=check,error=res if r.status_code!=200 else None)
                write(args.output/(f"{f['name']}-{run}.json"),row)
            report=dict(case=f['name'],status=r.status_code,signature=signatures,stable=len(set(signatures))==1,**check);summary.append(report)
            print(f["name"],r.status_code,report["stable"],[(x['valid'],x['in_message']) for x in check['writer']],[x['in_comparison'] for x in check['review']],check['comparison_chars_legacy'],check['route_calls'],flush=True)
        write(args.output/'summary.json',summary);app.dependency_overrides.pop(get_db,None);client.close();engine.dispose()
if __name__=='__main__':main()
