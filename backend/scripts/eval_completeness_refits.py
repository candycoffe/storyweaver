"""C04 repeated model window refits over ONE prepared author context, no second source scan or send."""
from __future__ import annotations
import argparse, tempfile, time
from pathlib import Path
from eval_completeness_baseline import setup,seed,write,sha
from eval_completeness_perf import Clock,make
def main():
    a=argparse.ArgumentParser();a.add_argument('--source',type=Path,required=True);a.add_argument('--output',type=Path,required=True);args=a.parse_args()
    with tempfile.TemporaryDirectory(prefix='weaver-refits-') as tmp:
        setup(args.source,tmp,'true')
        from app.db import create_engine_for,init_db
        from app.config import get_settings
        from app.llm import context_pack
        from app.llm.continuation_limits import prepare_input
        from app.errors import AppError
        from app.path_service import compute_path_to_node
        from app.models import Project,Node
        from sqlalchemy import event
        from sqlalchemy.orm import sessionmaker
        engine=create_engine_for('sqlite:///'+(Path(tmp)/'isolated.db').as_posix());init_db(engine)
        factory=sessionmaker(bind=engine,autoflush=False,expire_on_commit=False);clk=Clock();clk.install();settings=get_settings();results=[]
        count=[0]
        @event.listens_for(engine,'before_cursor_execute')
        def qs(conn,cursor,sql,params,ctx,many):
            if sql.lstrip().upper().startswith('SELECT'):count[0]+=1
        for enabled in [False,True]:
            settings.continuation_checks=enabled;f=make(100,200,'many',True);f['name']+=str(enabled)
            with factory() as s:pid,nids=seed(s,f)
            with factory() as s:
                clk.clear();count[0]=0;project=s.get(Project,pid);node=s.get(Node,nids[-1]);path=compute_path_to_node(s,project,node)
                ctx=context_pack.build_content_context(session=s,project=project,node=node,active_path=path,mode='generate',instruction=f['request'],use_author_preferences=True)
                prepared=context_pack.fit_context_user(ctx);bs=dict(clk.calls);bc=count[0]
                profile=[]
                for window,output,note in [(65536,8000,''),(12000,2000,''),(8000,2000,''),(6500,2000,''),(6500,2400,'\n输出须完整，请接着根据已确认材料写。'),(12000,2000,''),(300,2000,'')]:
                    settings.content_model_windows={'fake-metrics':window};q=count[0];old=dict(clk.calls); t=time.perf_counter()
                    try:value=prepare_input(settings,'nodes:content:generate',ctx.system,prepared,note,output); err=None
                    except AppError as e:value='';err=e.code
                    profile.append(dict(window=window,reserve=output,note_length=len(note),chars=len(value)+len(ctx.system) if not err else None,sha=sha(value),error=err,
                        elapsed_ms=(time.perf_counter()-t)*1000,selects=count[0]-q,counts={k:v-old.get(k,0) for k,v in clk.calls.items() if v-old.get(k,0)}))
                results.append(dict(enabled=enabled,seed_chars=sum(map(len,f['bodies'])),baseline_selections=bs,baseline_sql=bc,profile=profile))
            settings.content_model_windows={'fake-metrics':65536}
        write(args.output,results);engine.dispose()
        for r in results:
            assert r['profile'][-1]['error']=='CONTEXT_HARD_WINDOW',r['profile'][-1]
            assert all(p['selects']==0 and not p['counts'].get('history_prepare') and not p['counts'].get('history_eval') and (not r['enabled'] or not p['counts'].get('weight_scan')) for p in r['profile']),r
            assert r['profile'][1]['sha']==r['profile'][5]['sha']
        print("two strategies: 7 refits, zero SQL, impossible window denied. Enhanced zero new history/weight scans; preexisting disabled weighting rescans separately tabulated.")
if __name__=='__main__':main()
