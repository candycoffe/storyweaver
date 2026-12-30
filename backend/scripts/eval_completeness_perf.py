"""Paired offline measurement, C04. Source ordinal, original+selected hashes and queries preserved.

Run only against isolated final sources; 3 warmup pairs, >=20 measured pairs per
size AND hit density. Reversal each pair, anonymous SQL data, fixed Fake return.
"""
from __future__ import annotations
import argparse,collections,contextlib,functools,hashlib,importlib,json,math,os,statistics,sys,tempfile,time
from pathlib import Path
from eval_completeness_fixtures import mixed,fixture
from eval_completeness_baseline import setup,seed,Probe,write,sha

class Clock:
    def __init__(self): self.durations=collections.Counter();self.calls=collections.Counter();self.active=collections.Counter()
    def wrap(self,obj,key,name):
        old=getattr(obj,key,None)
        if old is None or hasattr(old,'_measure_wrapped'):return
        @functools.wraps(old)
        def observed(*a,**kw):
            outer=self.active[name]==0;self.active[name]+=1
            if outer:self.calls[name]+=1
            t=time.perf_counter_ns()
            try:return old(*a,**kw)
            finally:
                self.active[name]-=1
                if outer:self.durations[name]+=(time.perf_counter_ns()-t)/1e6
        observed._measure_wrapped=True;setattr(obj,key,observed)
    def apply(self,module,functions):
        try:mod=importlib.import_module(module)
        except ModuleNotFoundError as e:
            if e.name!=module:raise
            return
        for expr,tag in functions:
            if '.' in expr:
                cls,key=expr.split('.');obj=getattr(mod,cls,None)
            else:obj,key=mod,expr
            if obj:self.wrap(obj,key,tag)
    def install(self):
        for m,fn in {
          'app.routers.tree':[('build_content_context','assemble'),('fit_context_user','fit_overall'),('inspect_draft','reverse'),('load_review_state','state')],
          'app.llm.continuation_limits':[('prepare_input','lastfit')],
          'app.llm.continuation_checks':[('prepare_history','history_prepare'),('HistorySnapshot.select','history_select'),('select_history','history_eval'),('allocate_evidence','allocate'),('final_coverage','coverage')],
          'app.llm.continuation_selection':[('_weights','weight_scan')],
          'app.llm.continuation_fit':[('prepare_history','history_prepare')],
          'app.llm.context_pack':[('prepare_history','history_prepare')],
          'app.services.continuation_review':[('inspect_draft','reverse'),('prepare_history','history_prepare')],
          'app.services.continuation_semantic':[('_fit','review_fit')],
          'app.services.semantic_audit':[('build_semantic_prompt','review_legacy')],
          'app.services.content_review':[('inspect_draft','reverse')],
          'app.llm.providers':[('FakeProvider.generate_text','provider'),('FakeProvider.generate_json','provider')]
        }.items(): self.apply(m,fn)
    def clear(self):self.calls.clear();self.durations.clear()

def make(n,records,density,long_ch=False):
    f=fixture(f"C04_{n}_{records}_{density}"+("_long" if long_ch else ''),n)
    f["plan"]="陆谦到旧车站，打算取出铜壳罗盘，接着走沿岸的路。"; f['drafts']=["陆谦从衣袋里拿出铜壳罗盘，仍决定走沿岸的路。他把车票收好，回头看了一眼。"]
    for i in range(n-1):
        ln=22350 if long_ch and i==1 else 1490+(i%13)*2
        text=mixed(i,ln); relevant=density=="many" and i%2==0 or i in (0,n-3)
        if relevant:
            s=("陆谦把铜壳罗盘交给姚姐保管。" if i==0 else "陆谦走到旧车站，收好铜壳罗盘，换了一条沿岸的小路。")
            pivot=(i*109) % len(text); text=text[:pivot]+s+text[pivot+len(s):]
        f['bodies'][i]=text
    f['stress_records']=records-1
    f['facts']=[[0,"铜壳罗盘","先前状态","外壳有一道旧划痕。"]]
    return f

def summary(times):return dict(median_ms=statistics.median(times),p95_ms=sorted(times)[math.ceil(.95*len(times))-1])
def main():
    a=argparse.ArgumentParser();a.add_argument('--source',type=Path,required=True);a.add_argument('--output',type=Path,required=True)
    a.add_argument('--sizes',nargs='*',default=['10:20','10:200','100:20','100:200','300:20','300:200','100:2001','22k'])
    a.add_argument('--densities',nargs='*',default=['few','many']);a.add_argument('--pairs',type=int,default=20);a.add_argument('--cold-mode',choices=['off','on'])
    a.add_argument('--allow-incomplete',action='store_true');args=a.parse_args();out=args.output;out.mkdir(parents=True,exist_ok=False)
    with tempfile.TemporaryDirectory(prefix='weaver-metrics-perf-') as tmp:
        meta=setup(args.source,tmp,'false');meta.update(python_hash_seed=os.environ.get('PYTHONHASHSEED'),timing='outer preview wall minus local Fake provider span incl serialization and database; source data and input setup excluded; stage timings may overlap; crossover controls legacy→enhanced and enhanced→legacy alternating')
        write(out/'env.json',meta)
        from app.config import get_settings
        from app.db import create_engine_for,init_db,get_db
        from app.main import app
        from fastapi.testclient import TestClient
        from sqlalchemy import event
        from sqlalchemy.orm import sessionmaker
        engine=create_engine_for('sqlite:///'+(Path(tmp)/'perf.db').as_posix());init_db(engine)
        fac=sessionmaker(bind=engine,autoflush=False,expire_on_commit=False)
        def db():
            with fac() as sess:yield sess
        app.dependency_overrides[get_db]=db;client=TestClient(app);pr=Probe();clock=Clock();clock.install();settings=get_settings();assert hasattr(settings,'continuation_checks')
        sql=collections.Counter();params=collections.defaultdict(list)
        @event.listens_for(engine,'before_cursor_execute')
        def capture(conn,cursor,stmt,args,ctx,many):
            if stmt.lstrip().upper().startswith('SELECT'):
                import re
                ts=re.search(r'\bFROM\s+([\w.]+)',stmt,re.I);label=ts.group(1) if ts else 'scalar';sql[label]+=1
                params[label].append(len(args) if hasattr(args,'__len__') else None)
        results=[]
        for raw in args.sizes:
            for density in args.densities:
                n,k=(10,20) if raw=='22k' else map(int,raw.split(':'))
                f=make(n,k,density,raw=='22k'); uid,ids=None,None
                with fac() as s:uid,ids=seed(s,f)
                cold_warm=[]
                for pos in range(-4,args.pairs):
                    pair={}
                    for mode in ((args.cold_mode=='on',) if args.cold_mode else ((False,True) if pos%2==0 else (True,False))):
                        settings.continuation_checks=mode;sql.clear();params.clear();clock.clear();pr.reset(f)
                        start=time.perf_counter_ns()
                        response=client.post(f"/api/v1/nodes/{ids[-1]}/content:generate",json=dict(preview=True,instruction=f["request"]))
                        rawms=(time.perf_counter_ns()-start)/1e6
                        if response.status_code!=200:raise RuntimeError((response.status_code,response.text[:160]))
                        data=response.json();q=data.get('quality',{}); calls={key:dict(num=clock.calls[key],ms=round(val,4)) for key,val in clock.durations.items()}
                        stages={"assemble_ms":clock.durations['assemble'],"reverse_ms":clock.durations['reverse'],"semantic_preparation_ms":clock.durations['review_fit']+clock.durations['review_legacy']}
                        elapsed=rawms-clock.durations['provider']; packet=[c for c in pr.calls if c['task']=='semantic_audit']
                        writing=[c for c in pr.calls if c['task']=='writer'];assert len(writing)==1 and len(packet)==1 and q['semantic']=='pass',(f['name'],q)
                        if mode and not args.allow_incomplete:
                            assert clock.calls['reverse']>0 and clock.calls['review_fit']>0, f"enhanced stage missing: {calls}"
                        budget=[r for b in data.get('context_manifest',[]) for r in b.get('source_refs',[]) if r.get('type')=='input_budget']
                        record=dict(pair=pos,cold=pos==-4,warmup=-4<pos<0,checks=mode,raw_ms=rawms,local_ms=elapsed,stages=stages,timers=calls,selects=dict(sql),
                             select_count=sum(sql.values()),max_bind_params={tab:max(arr) for tab,arr in params.items()},W=len(writing[0]['system'])+len(writing[0]['user']),
                             V=len(packet[0]['system'])+len(packet[0]['user']),calls=len(pr.calls),actual_budget=budget,article_chars=sum(map(len,f['bodies'])),
                             content_sha=sha(data['content']),input_sha=[sha(c['system']+c['user']) for c in pr.calls])
                        pair[str(mode)]=record
                    if args.cold_mode:
                        assert pos==-4
                        write(out/'cold-process.json',dict(size=raw,density=density,**pair))
                        client.close();engine.dispose()
                        print("COLD_PROCESS",args.cold_mode,raw,density,pair[str(args.cold_mode=='on')]['local_ms'],flush=True)
                        return
                    pair['increment_ms']=pair['True']['local_ms']-pair['False']['local_ms'];cold_warm.append(pair)
                    with (out/'raw.jsonl').open('a',encoding='utf-8') as o:o.write(json.dumps(dict(size=raw,density=density,**pair),ensure_ascii=False,default=str)+'\n')
                arr=cold_warm[4:];summ=dict(size=raw,chapters=n,mixed_records=k,density=density,article_chars=sum(map(len,f['bodies'])),pairs=len(arr),cold=cold_warm[0],off=summary([x['False']['local_ms'] for x in arr]),on=summary([x['True']['local_ms'] for x in arr]),delta=summary([x['increment_ms'] for x in arr]),
                    stage_off={k:summary([x['False']['stages'][k] for x in arr]) for k in ['assemble_ms','reverse_ms','semantic_preparation_ms']},
                    stage_on={k:summary([x['True']['stages'][k] for x in arr]) for k in ['assemble_ms','reverse_ms','semantic_preparation_ms']},
                    sql_bounds={m:[min(x[m]['select_count'] for x in arr),max(x[m]['select_count'] for x in arr)] for m in ['False','True']})
                results.append(summ);print(raw,density,summ['delta'],summ['sql_bounds'],flush=True)
        write(out/'result.json',results);client.close();engine.dispose()
if __name__=='__main__':main()
