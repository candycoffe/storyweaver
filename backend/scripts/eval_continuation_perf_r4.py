"""Offline performance/holding evidence; use an isolated source snapshot without .env."""
from __future__ import annotations
import argparse, hashlib, json, os, re, statistics, sys, tempfile, time
from pathlib import Path

ROOT=Path(__file__).resolve().parents[2]
FROZEN=ROOT/".git/dot-takeover/continuation-20261229-baseline/source/backend"


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source",type=Path,default=FROZEN)
    parser.add_argument("--output",type=Path,required=True)
    args=parser.parse_args()
    source=args.source.resolve()
    if (source/".env").exists(): raise SystemExit("Refuse source with .env; create isolated copy")
    with tempfile.TemporaryDirectory(prefix="continuation-perf-") as tmp:
        os.environ.update(STORYWEAVER_LLM_PROVIDER="fake", STORYWEAVER_LLM_MODEL="fake-perf",
            STORYWEAVER_DEEPSEEK_API_KEY="", STORYWEAVER_DATABASE_URL=f"sqlite:///{(Path(tmp)/'default.db').as_posix()}",
            STORYWEAVER_UPLOAD_DIR=str(Path(tmp)/"uploads"), STORYWEAVER_SUMMARY_REFRESH_ENABLED="false",
            STORYWEAVER_LEDGER_SYNC_INLINE="true", STORYWEAVER_AGENT_INLINE="true", STORYWEAVER_ACCESS_LOG_ENABLED="false",
            STORYWEAVER_CONTEXT_BUDGET_CHARS="20000",STORYWEAVER_CONTEXT_TOTAL_BUDGET_CHARS="30000")
        sys.path.insert(0,str(source))
        from collections import Counter
        from fastapi.testclient import TestClient
        from sqlalchemy import event
        from sqlalchemy.orm import sessionmaker
        from app.db import create_engine_for, get_db, init_db
        from app.main import app
        from app.models import Project, Node, NarrativeFact, NodeSummary
        from app.services.ledger_sync import content_hash
        from app.llm import context_pack
        from app.llm.providers import FakeProvider
        from scripts.run_holdout_draft import _seed,_seed_ledger_from_history,DEFAULT_INSTRUCTION
        from app.path_service import compute_path_to_node
        assert Path(context_pack.__file__).is_relative_to(source)
        engine=create_engine_for(f"sqlite:///{(Path(tmp)/'perf.db').as_posix()}")
        init_db(engine)
        factory=sessionmaker(bind=engine,autoflush=False,expire_on_commit=False)
        sql=[]
        @event.listens_for(engine,"before_cursor_execute")
        def capture(conn,cursor,statement,parameters,context,executemany):
            if statement.lstrip().upper().startswith("SELECT"):
                sql.append(re.sub(r"\s+"," ",statement.strip()))
        calls=[]
        orig_text,orig_json=FakeProvider.generate_text,FakeProvider.generate_json
        def capture_call(original, kind):
            def wrapper(self, **kw):
                result=original(self, **kw)
                calls.append({"kind":kind,"task":kw.get("task"),"system_chars":len(kw.get("system","")),
                    "user_chars":len(kw.get("user","")),"prompt_tokens_est":result.prompt_tokens,
                    "message_sha256":hashlib.sha256((kw.get("system","")+kw.get("user","")).encode()).hexdigest()})
                return result
            return wrapper
        FakeProvider.generate_text=capture_call(orig_text,"text")
        FakeProvider.generate_json=capture_call(orig_json,"json")
        def override():
            with factory() as session: yield session
        app.dependency_overrides[get_db]=override
        client=TestClient(app)
        def seed(session,count,facts):
            project=Project(title=f"性能隔离样本{count}-{facts}")
            session.add(project); session.flush()
            path=[]
            for i in range(1,count+1):
                body=(f"第{i}章：夜行人从渡口去找银色钥匙。\n"+"河水沿着石壁流动。"*300) if i<count else ""
                node=Node(project_id=project.id,parent_id=path[-1].id if path else None,title=f"第{i}章",
                    summary=f"章节{i}的未完成旅程",content=body,writing_mode="human",status="selected",source="human",order_index=i-1)
                session.add(node);session.flush()
                if path: path[-1].selected_child_id=node.id
                path.append(node)
                if body: session.add(NodeSummary(project_id=project.id,node_id=node.id,source_hash=content_hash(body),
                    summary=f"第{i}章旅人沿河寻找钥匙",status="active"))
            for i in range(facts):
                session.add(NarrativeFact(project_id=project.id,subject_type="prop",
                    subject_name=f"物件{i}",predicate="位置",value=f"房间{i}",source="author",
                    evidence=f"无用户文本，测试条目{i}",valid_from_node=path[i%(count-1)].id))
            session.commit()
            return project.id,[n.id for n in path]
        rows=[]
        def measure(fn):
            sql.clear();calls.clear();start=time.perf_counter()
            value=fn(); elapsed=(time.perf_counter()-start)*1000
            return value,{"elapsed_ms":elapsed,"select_count":len(sql),"select_templates":[
                {"sql":k,"count":v} for k,v in Counter(sql).most_common()],
                "calls":list(calls),"total_call_chars":sum(x["system_chars"]+x["user_chars"] for x in calls)}
        def stats(samples):
            times=sorted(s["elapsed_ms"] for s in samples)
            return {"median_ms":statistics.median(times),"p95_nearest_rank_ms":times[max(0,__import__("math").ceil(.95*len(times))-1)],
                "samples":samples,"select_counts":[s["select_count"] for s in samples]}
        for n in (10,100,300):
            for f in (20,200):
                with factory() as session: pid,ids=seed(session,n,f)
                samples=[]
                for trial in range(7):
                    with factory() as session:
                        # Include path resolution so N+1 in path/assembly is visible.
                        from app.models import Project,Node
                        def work():
                            project=session.get(Project,pid); target=session.get(Node,ids[-1])
                            path=compute_path_to_node(session,project,target)
                            ctxt=context_pack.build_content_context(session=session,project=project,node=target,
                                active_path=path,mode="generate",instruction="沿河继续寻找银色钥匙。",use_author_preferences=True)
                            return ctxt
                        ctxt, metrics=measure(work)
                        metrics["chars"]=len(ctxt.system)+len(ctxt.user)
                        metrics["estimated_tokens"]=ctxt.total_estimated_tokens
                        record=getattr(ctxt,"selection_diagnostics",{})
                        metrics["strategy"]=getattr(ctxt,"strategy","legacy")
                        metrics["material_rounds"]=record.get("rounds",0)
                        metrics["optional_chars"]=record.get("optional_chars")
                        metrics["missing_count"]=len(record.get("missing",[]))
                        metrics["fallback"]=record.get("fallback")
                        samples.append(metrics)
                rows.append({"chapters":n,"facts":f,**stats(samples)})
                print(n,f,rows[-1]["select_counts"],round(rows[-1]["median_ms"],2))
        with factory() as session: pid,ids=seed(session,8,20)
        route=[]
        for idx,node in enumerate(ids,1):
            def request(): return client.post(f"/api/v1/nodes/{node}/content:generate",
                json={"instruction":"沿河继续寻找银色钥匙。","preview":True})
            response,metrics=measure(request)
            metrics.update(chapter=idx,status=response.status_code,call_breakdown=dict(Counter(
                x["task"] or x["kind"] for x in metrics["calls"])))
            if response.status_code != 200:
                metrics["failure"]=response.text[:250]
            else:
                manifest=response.json().get("context_manifest") or []
                current=next((b for b in manifest if b.get("id")=="current_node"),{})
                budget=next((r for r in current.get("source_refs",[]) if r.get("type")=="input_budget"),{})
                metrics["actual_strategy"]=budget.get("strategy")
                metrics["material_rounds"]=budget.get("material_rounds",0)
                metrics["optional_chars"]=budget.get("optional_chars")
                metrics["fallback"]=budget.get("candidate_fallback")
            route.append(metrics)
            print("route",idx,response.status_code,len(metrics["calls"]),metrics["total_call_chars"])
        # read only already-existing prior-14-chapter fixture and historical ledger; no answer.
        with factory() as session:
            rawpath=source/"tests/eval/story_fixture_holdout.json"
            raw=json.loads(rawpath.read_text(encoding="utf-8"))
            project=_seed(session,rawpath)
            target=session.get(Node,raw["holdout"]["holdout_node_id"])
            assert not target.content and not target.core
            _seed_ledger_from_history(session,project.id,source/"tests/eval/ledger_history.json")
            path=compute_path_to_node(session,project,target); assert len(path)==15
            ctxt=context_pack.build_content_context(session=session,project=project,node=target,active_path=path,
                mode="generate",instruction=DEFAULT_INSTRUCTION,use_author_preferences=True)
            from app.services.content_generation import generate_once
            captured=[]
            class Capture(FakeProvider):
                def generate_text(self, **kw):
                    captured.append(kw["system"]+kw["user"]); return super().generate_text(**kw)
            generate_once(project=project,session=session,endpoint="baseline:holding",system=ctxt.system,user=ctxt.user,
                retry_truncated=False,provider_factory=lambda _:Capture())
            assert len(captured)==1
            probes=[(8,"我也能够像他一样的玩积木就好了。"),(10,"风都能够通过摇动风铃来创造音乐。"),(14,"我明天正午就会死了。")]
            diagnostics=[{"chapter":i,"source_phrase":q,"source_offset":path[i-1].content.find(q),
                "found_in_final_fake_input":q in captured[0]} for i,q in probes]
            assert all(d["source_offset"]>=0 for d in diagnostics)
            print("holding diagnostic",[(d["chapter"],d["found_in_final_fake_input"]) for d in diagnostics])
        app.dependency_overrides.pop(get_db,None)
        engine.dispose()
        report={"source":str(source),"source_context_sha256":hashlib.sha256(Path(context_pack.__file__).read_bytes()).hexdigest(),
            "selection_scale":rows,"eight_chapter_preview_route":route,"holding_literal_diagnostics":diagnostics,
            "limitations":["7 measured repetitions, P95 nearest rank equals max; local timing includes path resolution.",
                           "Preview endpoint without adopting; Fake not proof of real literary quality or billing.",
                           "Same generated synthetic dataset across versions, no user work or holdout answers."]}
        with args.output.open("x",encoding="utf-8") as f: json.dump(report,f,ensure_ascii=False,indent=2)

if __name__=="__main__": main()

