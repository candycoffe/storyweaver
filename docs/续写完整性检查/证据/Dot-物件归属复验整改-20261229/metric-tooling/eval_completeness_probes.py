"""Supplemental predeclared positive probes after original no-gap cases; retain original runs."""
import sys,copy,json
from pathlib import Path
from eval_completeness_fixtures import corpus,mixed,sha
def main(base):
    cases,rules=corpus(); sup=[];expected={}
    def add(f,origin,name,budget):
        f=copy.deepcopy(f); f["name"]=name;f["budget"]=budget;sup.append(f);expected[name]=copy.deepcopy(rules[origin])
        expected[name]['supplement_to']=origin
        return f,expected[name]
    # Fixed crossover: no changing evidence, prompts or classification after replay.
    for nm in ['home1-vow','home2-release','gate1-full','gate2-next','gate1-centred','gate2-tail']:
        orig=next(f for f in cases if f['name']==nm)
        for cap in (100,170,275,430,700,1050):
            add(orig,nm,nm+'-cap'+str(cap),cap)
    for nm in ['home1-vow','gate1-full','gate2-next']:
        orig=next(f for f in cases if f['name']==nm)
        for n in (18,40):
            f,e=add(orig,nm,nm+'-large'+str(n),20000)
            # Legitimate competing similar scenes, not excluded/forced/artificial failures.
            extra=[]
            for j in range(n):
                if nm.startswith("home"):
                    extra.append("林默到车站找人，又沿着铁道去检查村口的电线。"+mixed(j,1430))
                else:
                    extra.append(("守闸人沿着北闸走到卸货台，南岸的货船还要等待。" if nm.startswith("gate1") else "东堤的河工搬动绞盘，却还没看见货船来到渡口。")+mixed(j,1410))
            f["bodies"][-1:-1]=extra
    base.mkdir(exist_ok=False)
    for k,v in [('inputs',sup),('judgments',expected),('denominators',dict(total=len(sup),positive=list(expected),goals="全部原证据送达，组与额度独立；已知0预算不列入本组"))]:
        raw=(json.dumps(v,ensure_ascii=False,indent=1)+'\n').encode();(base/(k+'.json')).write_bytes(raw);print(k,len(raw),sha(raw))
if __name__=='__main__':main(Path(sys.argv[1]))
