"""Prespecified controls: normal, WARN, certain contradiction, review/rewrite failure, adaptive."""
import json,sys,copy
from pathlib import Path
from eval_completeness_fixtures import corpus,sha

def main(d):
    forms,_=corpus();base=next(x for x in forms if x['name']=='watch1-draft_only');inputs=[];judgments={}
    old="林默把刻着海燕的银怀表交给姐姐保管。"; ordinary="旅客推开候车室的门，把车票夹在书里。"
    conflict="老周推门进来，站在柜台后面。";clean="柜台后只有一把旧椅子，木头上留着老周从前刻下的划痕。"
    issue=lambda sev,rule,ex,why:dict(findings=[dict(rule_id=rule,severity=sev,excerpt=ex,reason=why,suggestion="复核上述说法。")])
    soft=issue('WARN','semantic.fact_loss',base['drafts'][0].split('。')[0],"历史上有过移交；这不能证明现在不可能取回。")
    for kind in ['ordinary','soft','contradiction','review_failure','rewrite_failure','adaptive_soft']:
        f=copy.deepcopy(base);f['name']='gatecase-'+kind
        if kind=='ordinary':f['drafts']=[ordinary]
        if kind=='soft':f['reviews']=[soft]
        if kind in ['contradiction','rewrite_failure']:
            f['facts']=[[0,'老周','状态','已死亡']];f['fact_types']=['character'];f['drafts']=[conflict,clean if kind=='contradiction' else {'_raise':'timeout'}]
        if kind=='review_failure':f['reviews']=[{'_raise':'timeout'}]
        if kind=='adaptive_soft':f['response_mode']='evidence';f['reviews']=[{'if_text':old,'seen':soft,'unseen':{'findings':[]}}]
        inputs.append(f);judgments[f['name']]=dict(group='C03',variant=kind,writer=[],review=[],forbid=[],action='only an existing hard contradiction allows rewrite',notes='fixed inputs and responses except evidence-conditioned last case')
    d.mkdir(exist_ok=False)
    for key,val in [('inputs',inputs),('judgments',judgments),('denominators',list(judgments))]:
        raw=(json.dumps(val,ensure_ascii=False,indent=1)+'\n').encode();(d/(key+'.json')).write_bytes(raw);print(key,sha(raw))
if __name__=='__main__':main(Path(sys.argv[1]))
