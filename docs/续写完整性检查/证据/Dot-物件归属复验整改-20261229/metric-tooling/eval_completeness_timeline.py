"""Freeze legitimate event recovery through service before paired replay."""
import sys,json,copy
from pathlib import Path
from eval_completeness_fixtures import corpus,sha
def freeze(d):
    inputs,rules=corpus();cases=[];expect={}
    for nm in ('letter1-recovered','letter2-recovered'):
        f=copy.deepcopy(next(x for x in inputs if x['name']==nm));f['name']+='-valid-timeline';f['events'][0]['recovery_at']=4;cases.append(f)
        expect[f['name']]=dict(rules[nm],notes="通过 write_event 先在根章绑定揭示事件，再在第5章完成真实同ID回收；目标第12章只整理来信")
    d.mkdir(exist_ok=False)
    for k,v in [('inputs',cases),('judgments',expect),('denominators',list(expect))]:
        raw=(json.dumps(v,ensure_ascii=False,indent=1)+'\n').encode();(d/(k+'.json')).write_bytes(raw);print(k,sha(raw))
if __name__=='__main__':freeze(Path(sys.argv[1]))
