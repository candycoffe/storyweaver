"""B-final evidence audit: original frozen denominators retained, qualified interpretation separately.
Uses captured W/V + source spans and independent finite public input/judgment files.
"""
import argparse,json,math,re,hashlib,csv
from pathlib import Path
def load(p):return json.loads(p.read_text('utf-8-sig'))
def sha(s):return hashlib.sha256(s.encode()).hexdigest()
def main():
    a=argparse.ArgumentParser();a.add_argument('--base',type=Path,required=True);a.add_argument('--final',type=Path,required=True);a.add_argument('--output',type=Path,required=True);a.add_argument('--previous',type=Path);a.add_argument('--serialized',type=Path)
    args=a.parse_args();allrows=[];totals={};serialized={x["case"]:x for x in load(args.serialized or (args.final/"B-budget-exact-serialized.json"))};base_for=lambda mode: args.previous if args.previous and mode=='before' else args.final
    for group in ('completeness-public','completeness-public-supplement','completeness-timeline'):
        inputs=load(args.base/group/'inputs.json');rules=load(args.base/group/'judgments.json')
        summaries={m:{s['case']:s for s in load(base_for(m)/f'B-{m}-{group}'/'summary.json')} for m in ('before','off','on')}
        for f in inputs:
            nm=f['name'];r=rules[nm]
            raw={m:load(base_for(m)/f'B-{m}-{group}'/(nm+'-0.json')) for m in summaries}
            got={m:s[nm] for m,s in summaries.items()}
            def metrics(m):
                x=raw[m];w=next((c['user'] for c in x['actual_calls'] if c['task']=='writer'),'');v=next((c['user'] for c in x['actual_calls'] if c['task']=='semantic_audit'),'')
                refs=[ref for b in x['manifest'] if not b.get('dropped') for ref in b.get('source_refs',[])]
                bud=next((z for z in refs if z.get('type')=='input_budget'),{})
                sem=[]
                for item in r['review']:
                    matches=[]
                    if '【待审正文】' in v and '【历史对照】' in v:
                        block=v.split('【历史对照】',1)[1].split('\n\n输出 JSON',1)[0]
                        for ref in re.finditer(r'\[E\d+ ([^\]\n]*)\] ([\s\S]*?)(?=\n\[E\d+ |$)',block):
                            label=ref[1];txt=ref[2]
                            if item not in txt:continue
                            match=re.search(r'河岸纪事·(\d+)',label)
                            if match and 0<=int(match[1])-1<len(f['bodies']):
                                source=f['bodies'][int(match[1])-1]
                                matches.append(dict(label=label,excerpt=txt,source_matches=txt in source,term_matches=item in source))
                            else:
                                matches.append(dict(label=label,excerpt=txt,source_matches=any(z[-1]==item and item in txt for z in f['facts']),term_matches=item in txt))
                    elif item in v:matches.append(dict(legacy=True,excerpt=item,source_matches=any(item in b for b in f['bodies']) or any(item==z[-1] for z in f['facts'])))
                    sem.append(dict(term=item,evidence=matches))
                return dict(HTTP=x['status'],stable=got[m]['stable'],W=got[m]['writer'],V=got[m]['review'],V_bound_evidence=sem,forbidden=got[m]['forbidden'],calls=got[m]['route_calls'],
                            sql=x['select_count'],budget=bud,notes=x['quality'].get('notes',[]),review_complete=x['quality'].get('review_complete'),
                            input_chars=sum(c['system_chars']+c['user_chars'] for c in x['actual_calls']),writer_msg=w,reviewer_msg=v,source_refs=refs)
            m0,m1,m2=(metrics(m) for m in ('before','off','on'))
            exact=bool(r['writer']) and all(x['valid'] for x in m2['W'])
            missing=[x['term'] for x in m2['W'] if not x['valid']]
            qclass='not writing-positive' if not r['writer'] else 'exact original spans delivered' if exact else 'unresolved'
            supplement=[]
            if missing and r['variant']=='summary_ledger':
                for i,text in f['summaries']:
                    for ref in m2['source_refs']:
                        if ref.get('source_kind')!='summary' or ref.get('title')!=f'河岸纪事·{i+1}':continue
                        if ref.get('start')==0 and ref.get('end')==len(text) and ref.get('content_hash')==sha(f['bodies'][i]) and str(ref.get('revision'))=='0' and text in m2['writer_msg']:
                            qclass='valid summary conveys old oath, but original quote remains absent'
                            supplement.append(dict(chapter=i+1,summary=text,ref=ref))
            if missing and r['variant']=='release' and len(m2['W'])==2 and m2['W'][1]['valid']:
                qclass='later explicit release carries both subject/destination and revoked oath; old quote omitted'
                supplement.append(m2['W'][1])
            if missing and f['budget'] in (100,170) and r['group']=='gate':
                bud=m2['budget']; absent=[x for x in m2['W'] if not x['valid']]
                w=m2['writer_msg'];ref0=m2['W'][0]['valid_refs'][0] if m2['W'][0]['valid_refs'] else None
                mincost=[]
                # Literal lowest additional body+identity header for the absent result; existing causal source + terminal excerpt already visible.
                for text in missing:
                    for i,body in enumerate(f['bodies']):
                        idx=body.find(text)
                        if idx!=-1:
                            segment=f'河岸纪事·{i+1}（节选 {idx}:{idx+len(text)}）\n{text}'
                            mincost.append(len(segment))
                spare=f['budget']-bud.get('optional_chars',0)
                proof=serialized.get(nm,{})
                if proof and proof["near_lengths_cost"]["10"]<=f['budget']:
                    qclass='UNRESOLVED legal cause+result with near continuity fits; actual result absent'
                    supplement.append(proof)
                elif proof and proof["far_chars_with_separator"]>f['budget'] and bud.get('history_coverage')=='partial' and 'action_result' in bud.get('missing_codes',[]) and mincost and ref0:
                    qclass='documented tight-budget partial; exact both-fragment serialization exceeds entire removable budget'
                    supplement.append(dict(budget=f['budget'],optional_chars=bud.get('optional_chars'),spare=spare,shortest_added_source=min(mincost),exact_serialization=proof,selected_ref=ref0,actual_optional= w.split('【故事事实】',1)[1].split('【当前节点】',1)[0]))
            flagged=any(z['writer'] or z['reviewer'] for z in m2['forbidden'])
            timeline='no valid recovery node in original direct ORM fixture; legitimate paired service timeline retained separately' if flagged and nm in ('letter1-recovered','letter2-recovered') else ''
            # Full W/V and refs already in immutable per-case source trace; include exact references rather than duplicating.
            for obj in (m0,m1,m2):
                obj.pop('writer_msg');obj.pop('reviewer_msg');obj.pop('source_refs')
            allrows.append(dict(case=nm,group=group,kind=r['variant'],budget=f['budget'],expectations=r,exact_w=exact,semantic_qualification=qclass,missing=missing,
                                qualification_evidence=supplement,forbidden_observed=flagged,timeline_caveat=timeline,observations=dict(before=m0,off=m1,on=m2),
                                trace_pattern=f'B-<before|off|on>-{group}/{nm}-<0|1>.json',baseline_trace_dir=str(base_for('before')),enhanced_trace_dir=str(base_for('on'))))
    for m in ('before','off','on'):
        x=[r['observations'][m] for r in allrows];wp=[v for v in x if v['W']];vp=[v for v in x if v['V']];fp=[v for v in x if v['forbidden']]
        totals[m]=dict(total=len(x),stable=sum(y['stable'] for y in x),HTTP200=sum(y['HTTP']==200 for y in x),writing_exact=sum(all(k['valid'] for k in y['W']) for y in wp),writing_denominator=len(wp),
                       review_literal=sum(all(k['in_comparison'] for k in y['V']) for y in vp),review_denominator=len(vp),
                       forbidden_case_denominator=len(fp),forbidden_case_observed=sum(any(k['writer'] or k['reviewer'] for k in y['forbidden']) for y in fp))
    result=dict(totals=totals,qualification_counts={k:sum(r['semantic_qualification']==k for r in allrows) for k in sorted(set(r['semantic_qualification'] for r in allrows))},
                unresolved=[r['case'] for r in allrows if r['semantic_qualification'].lower().startswith('unresolved')],cases=allrows,
                limitation='公开且重复变体工程探针，并非H组独立盲评，不作真实覆盖率推断。字面原句分母原样保留，合法替代和紧预算不足只另解释。')
    with args.output.open('x',encoding='utf8') as o:json.dump(result,o,ensure_ascii=False,indent=2)
    print(json.dumps({k:result[k] for k in ('totals','qualification_counts','unresolved')},ensure_ascii=False,indent=2))
if __name__=='__main__':main()
