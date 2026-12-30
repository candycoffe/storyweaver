"""Public synthetic probe. Run under before OR work isolated backend/guard; never load real data."""
import json,sys
from pathlib import Path
from types import SimpleNamespace as N
from app.models import Project,Node
from app.services.semantic_audit import run_semantic_audit
from app.llm.providers import FakeProvider
from app.llm.context_manifest import estimate_tokens
from app.llm.continuation_fit import Part
from app.llm.continuation_selection import Passage
base=Path.cwd()
assert base.name=="backend" and base.parent.name in {"work","before"} and base.parent.parent.name=="completeness-20261229"
ev=base.parents[1]/"evidence"
class Trace(FakeProvider):
    def generate_json(self, **kw):
        self.kw=kw
        return super().generate_json(**kw)
class Invoke:
    def __init__(self):self.provider=Trace(model="fake-test");self.max_output_tokens=1400
    def generate_json(self,**kw):
        kw.pop("endpoint");result=self.provider.generate_json(**kw,max_tokens=self.max_output_tokens)
        return json.loads(result.text),result
origin="穆秋把藤匣里的银壳怀表交给袁禾保管。"
tail="百叶窗下垫着量杯和木塞。"
source=[origin,"石阶一层。","风来。","纸船在河里打转。"*70+tail]
p=Project(id="demo",title="匿名取件",user_id="synthetic")
path=[Node(id=str(i),title="小站"+str(i),content=b,project_id="demo") for i,b in enumerate(source)]
n=Node(id="last",title="潮来的时候",summary="等青砖场的车",project_id="demo")
draft="穆秋从衣袋取出银壳怀表，核对车站时间。"
from app.models import NarrativeFact
facts=[NarrativeFact(id="f"+str(i),subject_name=f"小工{i}",predicate="记录",value="完成另一批沙袋收放，表面未见磨损。",confidence="fact") for i in range(2050)]
facts+=[NarrativeFact(id="v",subject_name="穆秋",predicate="约定",value="去青砖场等车",confidence="fact")]
out=[]
for case,items in (("watch",[]),("pressure",facts)):
    svc=Invoke()
    if base.parent.name=="before":
        r=run_semantic_audit(service=svc,project=p,node=n,text=draft,facts=items,relations=[],events=[],active_path=path+[n])
        u=svc.provider.kw["user"];packet=u[u.index("【前文原文"):u.index("输出 JSON")]
        local_refs=[]
    else:
        from app.llm.continuation_checks import prepare_history
        from app.llm.continuation_visibility import Visibility
        from app.services.continuation_semantic import audited
        from app.services.continuation_review import inspect_draft
        from app.llm.context_pack import render_fact_block
        passages=[Passage(node.id,node.title,node.content,i,revision="1",content_hash="synthetic-"+node.id) for i,node in enumerate(path)]
        parts=[Part("ledger_facts",render_fact_block([f],path,include_evidence=False),
                    [{"type":"narrative_fact","id":f.id,"node_id":"0"}]) for f in items]
        ctx=N(checks_history=prepare_history(passages,parts,{"1","2","3"}),visibility=Visibility(),policy=None,source_stamp=("demo","0"))
        check=inspect_draft(ctx,draft)
        r=audited(svc,p,n,draft,ctx,check,False,None)
        u=svc.provider.kw["user"];packet=u[u.index("\n【历史对照】"):u.index("\n\n输出 JSON")]
        assert len(packet)==r["comparison_chars"] and origin in packet and tail in packet
        local_refs=[dict(kind=e.kind,ref=e.ref,body=e.body) for e in check.evidence]
    kw=svc.provider.kw
    summary=dict(case=case,phase=base.parent.name,source_count=len(items),
            full_message_chars=len(kw["system"])+len(u),prompt_tokens_est=estimate_tokens(kw["system"])+estimate_tokens(u),
            comparison_chars=len(packet),remote_in_comparison=origin in packet,near_tail_in_comparison=tail in packet,
            draft_in_body=draft in u,calls=1,response=r,raw_V=kw,local_refs=local_refs)
    out.append(summary)
log=ev/f"review-paired-V-{base.parent.name}.json"
log.write_text(json.dumps(out,ensure_ascii=False,indent=1),encoding="utf8")
for row in out:print({k:v for k,v in row.items() if k not in {"response","raw_V","local_refs"}})