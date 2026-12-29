"""Second untouched synthetic holdout variant: independent, offline Fake-only."""
import argparse,hashlib,json,os,sys,tempfile,time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
PADS=["灰云沿着廊柱移过去。","河面没有一点船影。","钟摆在空屋里轻轻摆动。","烛芯发出轻声。","院中人没有回头。"]
FACTS=["蓝蜡封记","乌檀折角","白线双结","银叶凹痕","纸边孔印"]
COUNTS=[17100,6500,23000,9100,18000]
OFFSETS=[8500,4100,21480,300,6200]
TITLE="候车厅的晚钟"
QUERY="动笔续写之前，核对临江站月票的五次状态变更。"

def pad(s,n):
    return (s*(n//len(s)+1))[:n]

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--source",type=Path,required=True)
    p.add_argument("--output",type=Path,required=True)
    a=p.parse_args()
    source=a.source.resolve()
    assert not (source/".env").exists()
    os.environ.update(STORYWEAVER_LLM_PROVIDER="fake",STORYWEAVER_LLM_MODEL="fake-variant",
        STORYWEAVER_DEEPSEEK_API_KEY="",STORYWEAVER_SUMMARY_REFRESH_ENABLED="false",
        STORYWEAVER_ACCESS_LOG_ENABLED="false",STORYWEAVER_CONTEXT_BUDGET_CHARS="20000",
        STORYWEAVER_CONTEXT_TOTAL_BUDGET_CHARS="30000")
    sys.path.insert(0,str(source))
    from sqlalchemy.orm import sessionmaker
    from app.db import create_engine_for,init_db
    from app.models import Project,Node
    from app.llm import context_pack
    from app.llm.providers import FakeProvider
    from app.services.content_generation import generate_once
    assert Path(context_pack.__file__).is_relative_to(source)
    with tempfile.TemporaryDirectory(prefix="continuation-variant-") as tmp:
        e=create_engine_for(f"sqlite:///{(Path(tmp)/'variant.db').as_posix()}");init_db(e)
        with sessionmaker(bind=e,expire_on_commit=False,autoflush=False)() as s:
            project=Project(title=TITLE);s.add(project);s.flush()
            path=[]
            for i in range(6):
                if i<5:
                    event=f"他核对临江站月票，发现{FACTS[i]}，于是把它放回信封。"
                    body=pad(PADS[i],OFFSETS[i])+event+pad(PADS[i],COUNTS[i]-OFFSETS[i]-len(event))
                else: body=""
                node=Node(project_id=project.id,parent_id=path[-1].id if path else None,title=f"候车簿{i+1}",
                    summary="夜间候车",content=body,writing_mode="human",status="selected",source="human",order_index=i)
                s.add(node);s.flush()
                if path:path[-1].selected_child_id=node.id
                path.append(node)
            s.commit()
            captures=[]
            class Capture(FakeProvider):
                def generate_text(self,**kw):
                    captures.append(kw["system"]+kw["user"]);return super().generate_text(**kw)
            t=time.perf_counter()
            ctxt=context_pack.build_content_context(session=s,project=project,node=path[-1],active_path=path,
                mode="generate",instruction=QUERY,budget_chars=19000,use_author_preferences=True)
            generate_once(project=project,session=s,endpoint="variant2:generate",system=ctxt.system,user=ctxt.user,
                retry_truncated=False,provider_factory=lambda _:Capture())
            assert len(captures)==1
            msg=captures[0]
            refs=[ref for block in ctxt.manifest() if block.get("included",True) for ref in block.get("source_refs",[])]
            findings=[]
            for i,n in enumerate(path[:-1]):
                matched=[]
                for r in refs:
                    if r.get("node_id")!=n.id or r.get("type")!="node" or "start" not in r:continue
                    start,end=r["start"],r["end"];frag=n.content[start:end]
                    if FACTS[i] not in frag:continue
                    matched.append({"start":start,"end":end,"range_valid":0<=start<end<=len(n.content),
                        "hash_valid":r.get("content_hash")==hashlib.sha256(n.content.encode()).hexdigest(),
                        "actual_text_present":frag in msg})
                findings.append({"chapter":i+1,"marker_delivered":FACTS[i] in msg,"source_matches":matched})
            report={"source":str(source),"strategy":os.environ.get("STORYWEAVER_CONTINUATION_STRATEGY","legacy"),
                "elapsed_ms":(time.perf_counter()-t)*1000,"chars":len(msg),"calls":len(captures),
                "message_sha":hashlib.sha256(msg.encode()).hexdigest(),"findings":findings,
                "all_verified":all(any(m["range_valid"] and m["hash_valid"] and m["actual_text_present"] for m in f["source_matches"]) for f in findings)}
        e.dispose()
    with a.output.open("x",encoding="utf-8") as f:json.dump(report,f,ensure_ascii=False,indent=2)
    print(json.dumps(report,ensure_ascii=False))
    return 0 if report["all_verified"] else 1

if __name__=="__main__":raise SystemExit(main())

