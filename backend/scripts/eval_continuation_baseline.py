"""Offline frozen-source continuation baseline. Never opens holdout_answer.json."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[2]
FROZEN = ROOT / ".git/dot-takeover/continuation-20261229-baseline/source/backend"
SPEC = ROOT / "docs/续写上下文/验收样本.json"


def pad(start, unit, length):
    assert len(start) <= length
    return start + (unit * (length // len(unit) + 1))[:length-len(start)]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=FROZEN)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    source = args.source.resolve()
    if (source / ".env").exists():
        raise SystemExit("Refusing any source containing .env; use isolated frozen snapshot.")
    os.environ.update(STORYWEAVER_LLM_PROVIDER="fake", STORYWEAVER_LLM_MODEL="fake-continuation-baseline",
        STORYWEAVER_DEEPSEEK_API_KEY="", STORYWEAVER_SUMMARY_REFRESH_ENABLED="false",
        STORYWEAVER_LEDGER_SYNC_INLINE="true", STORYWEAVER_AGENT_INLINE="true",
        STORYWEAVER_ACCESS_LOG_ENABLED="false", STORYWEAVER_CONTEXT_BUDGET_CHARS="20000",
        STORYWEAVER_CONTEXT_TOTAL_BUDGET_CHARS="30000")
    sys.path.insert(0, str(source))
    from sqlalchemy.orm import sessionmaker
    from app.db import create_engine_for, init_db
    from app.models import Project, Node, NodeSummary
    from app.services.ledger_sync import content_hash
    from app.llm import context_pack
    from app.llm.providers import FakeProvider
    from app.services.content_generation import generate_once
    from app.path_service import compute_path_to_node
    from app.services import ledger
    from scripts.run_holdout_draft import _seed, _seed_ledger_from_history, DEFAULT_INSTRUCTION
    assert Path(context_pack.__file__).is_relative_to(source)
    spec = json.loads(SPEC.read_text(encoding="utf-8"))
    rows = []

    def summary(session, project, node, text):
        session.add(NodeSummary(project_id=project.id, node_id=node.id,
            source_hash=content_hash(node.content), summary=text, status="active"))

    def fixture(session, group, case, alternate=False):
        cfg = spec[group]
        project = Project(title=cfg["project"] if not alternate else "独立雨棚实验")
        session.add(project)
        session.flush()
        history = []
        markers = cfg.get("marks")
        if alternate:
            markers = ["静水纹", "旧铜铃", "远行舟", "云雀羽"]
        for i in range(1, cfg["target"]+1):
            if i == cfg["target"]:
                body = ""
            elif group == "suitcase":
                start = cfg["body_start"].format(mark=markers[i-1])
                if alternate:
                    start = f"石阶旁的铁匣内放着{markers[i-1]}。\n"
                body = pad(start, cfg["pad"], case["length"][i-1])
            else:
                body = pad(cfg["anchor"] if i==cfg["anchor_i"] else "", cfg["pad"], case["length"])
            parent = history[-1] if history else None
            node = Node(project_id=project.id, parent_id=parent.id if parent else None,
                title=cfg["title"].format(i=i), summary=cfg["node_summary"], content=body,
                writing_mode="human", status="selected", source="human", order_index=i-1)
            session.add(node)
            session.flush()
            if parent:
                parent.selected_child_id = node.id
            history.append(node)
            if i == cfg["target"]: continue
            if group == "suitcase":
                form = cfg["summary_forms"][case["summary"]]
                if form is not None:
                    text = form.format(mark=markers[i-1])
                    if alternate:
                        text = f"铁匣中留有{markers[i-1]}。"
                    summary(session, project, node, text)
            else:
                start = (cfg["anchor"] if i==cfg["anchor_i"] else "") + cfg["summary_base"].format(i=i)
                summary(session, project, node, pad(start, cfg["summary_pad"], cfg["summary_length"]))
        session.commit()
        return project, history, markers

    def invoke(session, project, path, instruction, budget, retry=0):
        captured=[]
        class Capture(FakeProvider):
            def generate_text(self, **kw):
                res=super().generate_text(**kw)
                captured.append((kw, res))
                return res
        start=time.perf_counter()
        ctxt=context_pack.build_content_context(session=session, project=project, node=path[-1],
            active_path=path, mode="generate", instruction=instruction, budget_chars=budget,
            use_author_preferences=True)
        assembly_ms=(time.perf_counter()-start)*1000
        if retry: context_pack.fit_context_user(ctxt,retry)
        generate_once(project=project,session=session,endpoint="baseline:generate",system=ctxt.system,
            user=ctxt.user, mode="generate", retry_truncated=False, provider_factory=lambda _:Capture(model="fake-baseline"))
        assert len(captured)==1
        kw, res=captured[0]
        assert kw["system"]==ctxt.system and kw["user"]==ctxt.user
        received=kw["system"]+kw["user"]
        manifest=ctxt.manifest()
        info={"assembly_ms":assembly_ms,"elapsed_ms":(time.perf_counter()-start)*1000,
              "total_chars":len(received),"system_chars":len(kw["system"]),"user_chars":len(kw["user"]),
              "estimated_tokens":res.prompt_tokens,"calls":len(captured),"provider":"fake",
              "message_sha256":hashlib.sha256(received.encode()).hexdigest(),
              "mode":"generate","budget_chars":budget,"manifest":manifest}
        return info, received, kw

    with tempfile.TemporaryDirectory(prefix="continuation-baseline-") as tmp:
        engine=create_engine_for(f"sqlite:///{(Path(tmp)/'baseline.db').as_posix()}")
        init_db(engine)
        factory=sessionmaker(bind=engine,autoflush=False,expire_on_commit=False)
        try:
            all_cases=[(group,case,False) for group in ("suitcase","window") for case in spec[group]["cases"]]
            all_cases.append(("suitcase",{"id":"VAR-1","length":[5700,10800,6300,14400],
                "optional_chars":17300,"summary":"variant","retry_chars":0},True))
            for group,case,alternate in all_cases:
                with factory() as session:
                    project,path,markers=fixture(session,group,case,alternate)
                    cfg=spec[group]
                    budget=case.get("optional_chars",spec["before"]["optional_chars"])
                    instruction=cfg["instruction"] if not alternate else "核查铁匣内物件的四次变化再续写。"
                    retry_chars=case.get("retry_chars",0)
                    retry=pad("",cfg.get("retry_pad","修订。"),retry_chars) if retry_chars else ""
                    info,received,kw=invoke(session,project,path,instruction,budget,retry)
                    info.update(id=case["id"],group=group,project_id=project.id,target_id=path[-1].id,
                                node_ids=[n.id for n in path], instruction=instruction,retry_chars=retry_chars,
                                actual_messages={"system":kw["system"], "user":kw["user"]})
                    if group=="suitcase":
                        info["missing"]=[i for i,mark in enumerate(markers,1) if mark not in received]
                        info["marker_observations"]=[{"node":i,"marker":mark,"present":mark in received,
                            "source_body_prefix":path[i-1].content.split("\n")[0],
                            "body_prefix_present":path[i-1].content.split("\n")[0] in received} for i,mark in enumerate(markers,1)]
                        if "before_missing" in case:
                            info["planned_before_missing"]=case["before_missing"]
                            info["planned_before_input"]=case["before_input"]
                    else:
                        # Summary refs are an independently checkable manifest claim; actual titles also inspected.
                        block=next((b for b in info["manifest"] if b["id"]=="chapter_summaries"), {})
                        summary_ids=[r.get("node_id") for r in block.get("source_refs",[]) if r.get("node_id")]
                        info["summary_ref_count"]=len(summary_ids) if block.get("included",True) else 0
                        info["actual_summary_titles"]=[i for i,n in enumerate(path[:-1],1) if f"「{n.title}」" in received]
                        info["found"]=cfg["anchor"].strip() in received
                        info["planned_before_found"]=case["before_found"]
                        info["planned_before_summaries"]=case["before_summaries"]
                    rows.append(info)
                    print(case["id"],info["total_chars"],info.get("missing",info.get("found")),info.get("summary_ref_count",""))
            with factory() as session:
                hold=spec["holding"]
                pre=source / "tests/eval/story_fixture_holdout.json"
                project=_seed(session,pre)
                raw=json.loads(pre.read_text(encoding="utf-8"))
                node=session.get(Node,raw["holdout"]["holdout_node_id"])
                assert not (node.content or "").strip()
                assert not node.core
                path=compute_path_to_node(session,project,node)
                assert len(path)==hold["target"], len(path)
                counts=_seed_ledger_from_history(session,project.id,source/"tests/eval/ledger_history.json")
                valid=ledger.collect_valid(session,project.id,path,node.id)
                info,received,kw=invoke(session,project,path,DEFAULT_INSTRUCTION,20000)
                info.update(id="holding",group="holding",target_id=node.id,project_id=project.id,
                            node_ids=[n.id for n in path],target_content_chars=len(node.content or ""),
                            seeded=counts,valid_counts=[len(v) for v in valid],
                            before=hold["before"],instruction=DEFAULT_INSTRUCTION)
                # No holdout answer file is opened. No full prior-story message is copied to report.
                info["manifest"]=[{k:v for k,v in b.items() if k!="excerpt"} for b in info["manifest"]]
                info["diagnostic_text"]=[{"label":q,"literal_full_label_present":q in received} for q in hold["diagnostics"]]
                rows.append(info)
                print("holding",info["total_chars"],info["valid_counts"])
        finally:
            engine.dispose()
    report={"source":str(source),"source_context_sha256":hashlib.sha256(Path(context_pack.__file__).read_bytes()).hexdigest(),
            "holdout_answer_opened":False,"rows":rows,
            "limitations":["Fake confirms delivery, not literary quality; token estimate not billing.",
                           "Holding diagnostics use exact full label only, not semantic evidence verification.",
                           "Message text included for synthetic fixtures only. Holding has final hash and manifest.",
                           "Variant is fixed before run and not selected for measured outcomes."]}
    if args.output:
        with args.output.open("x",encoding="utf-8") as f:
            json.dump(report,f,ensure_ascii=False,indent=2)
    return 0


if __name__=="__main__":
    raise SystemExit(main())

