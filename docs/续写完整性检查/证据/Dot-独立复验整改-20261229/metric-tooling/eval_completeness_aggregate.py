"""Pair the actual original and enhanced trace. All stored material must be public synthetic only."""
import argparse, collections, csv, json, math, statistics
from pathlib import Path

def events(p):return [json.loads(l) for l in (p/'events.jsonl').read_text('utf8').splitlines()]
def calls(events):return [r for r in events if r.get('kind')=='call']
def counters(rows):
    groups={}
    for x in rows:
        t=x['task'];g=groups.setdefault(t,dict(calls=0,chars=0,tokens=0,failures=0));g['calls']+=1;g['chars']+=x['system_chars']+x['user_chars'];g['tokens']+=x['tokens'];g['failures']+=not x['ok']
    return groups
def rates(a,b):return None if not a else round((b-a)*100/a,3)
def compare(old,new):
    a,b=events(old),events(new); ca,cb=calls(a),calls(b)
    assert len(ca)==len(cb)
    assert all(x['task']==y['task'] and x['reply_sha']==y['reply_sha'] and x['reserve']==y['reserve'] for x,y in zip(ca,cb))
    def ranked(items):
        hs=[h for h in items if h['kind']=='http' and h['path'].endswith(('content:generate','content:generate:stream'))]
        cs=calls(items);out=[]
        for h in hs:
            rr=[c for c in cs if c['http_id']==h['http_id']]
            out.append(dict(chars=sum(c['user_chars']+c['system_chars'] for c in rr),calls=len(rr),sql=sum(h['sql'].values()),task_breakdown=counters(rr),request=h['request'],local_counts=h.get('local_counts'),actual_budget=h.get('actual_budget'),quality=h.get('quality'),HTTP=h.get('status')))
        return out
    ro,rn=ranked(a),ranked(b);assert len(ro)==len(rn)==8
    chapter=[dict(chapter=i+1,baseline=x,enhanced=y,delta=y['chars']-x['chars'],pct=rates(x['chars'],y['chars'])) for i,(x,y) in enumerate(zip(ro,rn))]
    def categories(hs):
        summary={}
        for h in hs:
            if h.get('kind')!='http':continue
            path=h['path']; rs=[r for r in calls(hs) if r['http_id']==h['http_id']]
            if path.endswith(('content:generate:stream','content:generate')):cat='preview'
            elif h['method'] in ('PUT','PATCH') and '/nodes/' in path:cat='save'
            else:cat='other'
            s=summary.setdefault(cat,dict(requests=0,calls=0,chars=0,tokens=0,SQL=0))
            s['requests']+=1;s['calls']+=len(rs);s['chars']+=sum(r['system_chars']+r['user_chars'] for r in rs);s['tokens']+=sum(r['tokens'] for r in rs);s['SQL']+=sum(h['sql'].values())
        return summary
    all0=sum(c['user_chars']+c['system_chars'] for c in ca);all1=sum(c['user_chars']+c['system_chars'] for c in cb)
    preview0=sum(x['chars'] for x in ro);preview1=sum(x['chars'] for x in rn)
    return dict(baseline=str(old.name),enhanced=str(new.name),actual_call_counts=[len(ca),len(cb)],outputs_identical=True,
      groups_before=counters(ca),groups_after=counters(cb),full_chars=[all0,all1],full_pct=rates(all0,all1),preview_and_review_chars=[preview0,preview1],preview_pct=rates(preview0,preview1),
      categories_before=categories(a),categories_after=categories(b),
      provider_usage_prompt=[sum(x.get('provider_reported_prompt_tokens') or 0 for x in z) for z in (ca,cb)],
      provider_usage_completion=[sum(x.get('provider_reported_completion_tokens') or 0 for x in z) for z in (ca,cb)],
      per_chapter=chapter,worst_increase_pct=max(c['pct'] for c in chapter))
def cost_scenarios(b,n):
    rows=[]
    for f in sorted(x for x in b.glob('gatecase-*-0.json')):
        old=json.loads(f.read_text('utf8'));new=json.loads((n/f.name).read_text('utf8'))
        def stats(rr):return dict(HTTP=rr['status'],calls=[{'task':x['task'],'ok':x['status'],'chars':x['system_chars']+x['user_chars'],'reserve':x['max_output'],'reply':x.get('output_sha'),'error':x.get('exception')} for x in rr['actual_calls']],
           SELECTs=rr['select_count'],db_records=rr['call_log_cumulative'],blocked=rr['quality'].get('blocked'),degraded=rr['quality'].get('degraded'),semantic=rr['quality'].get('semantic'),notes=rr['quality'].get('notes',[]))
        rows.append(dict(case=old['case'],base=stats(old),new=stats(new),delta=len(new['actual_calls'])-len(old['actual_calls'])))
    return rows
def main():
    a=argparse.ArgumentParser();a.add_argument('--journey',nargs=2,type=Path,required=True);a.add_argument('--preview',nargs=2,type=Path,required=True);a.add_argument('--cases',nargs=2,type=Path,required=True);a.add_argument('--out',type=Path,required=True);args=a.parse_args()
    result=dict(full_journey=compare(*args.journey),preview_only=compare(*args.preview),by_scenario=cost_scenarios(*args.cases))
    for key,path in zip(('baseline','enhanced'),args.journey):
        logfile=path.parent/(path.name+'.log')
        if logfile.exists():
            logtext=logfile.read_text('utf-8-sig')
            row=next((l.split('AUTHOR_JOURNEY_METRICS ',1)[1] for l in logtext.splitlines() if l.startswith('AUTHOR_JOURNEY_METRICS ')),None)
            if row:
                metrics=json.loads(row)
                result['full_journey'][key+'_business_usage']=metrics['usage']
    with args.out.open('x',encoding='utf8') as out:json.dump(result,out,ensure_ascii=False,indent=2)
    print('Full',result['full_journey']['full_chars'],'preview only',result['preview_only']['full_chars'],'Worst chapter',result['full_journey']['worst_increase_pct'])
if __name__=='__main__':main()
