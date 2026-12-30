"""Independent pre-change evidence: anonymous invented source/draft only."""
from pathlib import Path
from types import SimpleNamespace as N
from app.llm.base import LLMResult
from app.llm.providers import FakeProvider
from app.models import Project, Node, NarrativeFact
from app.services.semantic_audit import run_semantic_audit
from app.llm.context_manifest import estimate_tokens
import json
class Probe(FakeProvider):
    def generate_json(self, **kw):
        self.sent=kw
        return super().generate_json(**kw)
class Call:
    def __init__(self): self.provider=Probe()
    def generate_json(self,**kw):
        kw.pop("endpoint")
        result=self.provider.generate_json(**kw,max_tokens=1400)
        return json.loads(result.text),result
target=Node(id="last",title="潮来的时候",summary="等青砖场的车",project_id="demo")
origin="穆秋把藤匣里的银壳怀表交给袁禾保管。"
near="百叶窗下垫着量杯和木塞。"
def node(i,body):return Node(id=str(i),title="小站"+str(i),content=body,project_id="demo")
path=[node(0,origin),node(1,"石阶一层。"),node(2,"风来。"),node(3,"纸船在河里打转。"*70+near),target]
draft="穆秋从衣袋取出银壳怀表，核对车站时间。"
p=Project(id="demo",title="匿名取件")
rows=[NarrativeFact(subject_name=f"小工{i}",predicate="记录",value="完成另一批沙袋收放，表面未见磨损。",confidence="fact") for i in range(2050)]
rows.append(NarrativeFact(subject_name="穆秋",predicate="约定",value="去青砖场等车",confidence="fact"))
out=[]
for name,facts in (("watch",[]),("pressure",rows)):
    svc=Call(); report=run_semantic_audit(service=svc,project=p,node=target,text=draft,facts=facts,relations=[],events=[],active_path=path)
    s=svc.provider.sent; u=s["user"]; packet=u[u.index("【前文原文"):u.index("输出 JSON")]
    out.append(dict(case=name,draft=draft,expected_remote=origin,expected_near=near,source_count=len(facts),
                    remote_received=origin in u,near_after400_received=near in u,full_message_chars=len(s["system"])+len(u),
                    approx_input_tokens=estimate_tokens(s["system"])+estimate_tokens(u),comparison_chars=len(packet),
                    model_calls=1,verdict=report["status"],subset_around_earlier=packet[:115],correct_existing=draft in u,
                    expected={"remote_received":True,"near_after400_received":True,"comparison_max_chars":4000}))
print(json.dumps(out,ensure_ascii=False,indent=2))