"""Replay exact serialized costs from the frozen public gate probes (no model call).
Used to distinguish the four genuine 170-character allocation omissions from 100-character limits.
"""
import argparse,json,os,sys
from pathlib import Path
def main():
    a=argparse.ArgumentParser();a.add_argument('--source',type=Path,required=True);a.add_argument('--inputs',type=Path,required=True);a.add_argument('--judgments',type=Path,required=True);a.add_argument('--observations',type=Path,required=True);a.add_argument('--output',type=Path,required=True);args=a.parse_args()
    source=args.source.resolve()
    assert source == Path(r'D:\故事编织机\.git\dot-takeover\completeness-20261229-independent-fix01\work\backend').resolve() and not (source/'.env').exists()
    sys.path.insert(0,str(source))
    from app.llm.continuation_selection import Passage,Fragment,_render,_TEXT_HEADER,_DISTANT_HEADER
    from app.llm.context_manifest import content_hash
    base=json.loads(args.inputs.read_text('utf8'));rules=json.loads(args.judgments.read_text('utf8'));result=[]
    for f in base:
        n=f['name']
        if not n.startswith('gate') or f['budget'] not in (100,170):continue
        x=json.loads((args.observations/(n+'-0.json')).read_text('utf8'))
        frags=[]
        for t in rules[n]['writer']:
            idx,body=next((i,b) for i,b in enumerate(f['bodies']) if t in b)
            p=Passage(str(idx),f'河岸纪事·{idx+1}',body,idx,content_hash=content_hash(body),revision='0',source_length=len(body));start=body.index(t)
            frags.append(Fragment(p,start,start+len(t),'history_evidence'))
        far=_render(frags)[0].replace(_TEXT_HEADER,_DISTANT_HEADER,1)
        body=f['bodies'][-1];i=len(f['bodies'])-1
        near=Passage(str(i),f'河岸纪事·{i+1}',body,i,content_hash=content_hash(body),revision='0',source_length=len(body))
        profile={}
        for length in (0,1,5,10,15,20,25):
            neartxt=_render([Fragment(near,len(body)-length,len(body),'continuity')])[0] if length else ''
            profile[str(length)]=len(far)+2+(len(neartxt)+2 if neartxt else 0)
        record=dict(case=n,cap=f['budget'],exact_far=far,far_chars_with_separator=len(far)+2,near_lengths_cost=profile,
             actual_optional=next(z['optional_chars'] for b in x['manifest'] for z in b.get('source_refs',[]) if z.get('type')=='input_budget'))
        result.append(record);print(n,record['cap'],profile)
    with args.output.open('x',encoding='utf8') as o:json.dump(result,o,ensure_ascii=False,indent=2)
if __name__=='__main__':main()
