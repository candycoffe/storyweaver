"""Independent, publicly specified L/W groups only (no holding fixtures/imports)."""
import hashlib, json
from pathlib import Path
import pytest
from app.config import get_settings
from app.models import Project, Node, NodeSummary
from app.services import summaries as SS
from app.llm.base import LLMResult
from app.llm.providers import FakeProvider
from app.llm import context_pack as CP
from app.services.content_generation import generate_once

def pad(st, filler, n):
    return (st+filler*((n//len(filler))+2))[:n]

def seed(db,key,cfg,case):
    project=Project(title=cfg["project"]); db.add(project);db.flush();path=[]
    for i in range(1,cfg["target"]+1):
        body="";summary=None
        if i<cfg["target"]:
            if key=="suitcase":
                start=cfg["body_start"].format(mark=cfg["marks"][i-1])
                body=pad(start,cfg["pad"],case["length"][i-1])
                s=cfg["summary_forms"][case["summary"]]
                summary=s.format(mark=cfg["marks"][i-1]) if s else None
            else:
                a=cfg["anchor"] if i==cfg["anchor_i"] else ""
                body=pad(a,cfg["pad"],case["length"])
                summary=pad(a+cfg["summary_base"].format(i=i),cfg["summary_pad"],cfg["summary_length"])
        p=path[-1] if path else None
        n=Node(project_id=project.id,parent_id=p.id if p else None,title=cfg["title"].format(i=i),
              summary=cfg["node_summary"],content=body,writing_mode="human",status="selected",source="human",order_index=i-1)
        db.add(n);db.flush()
        if p:p.selected_child_id=n.id
        if summary: SS.store(db,project,n,summary=summary,revision_id=None)
        path.append(n)
    db.commit();return project,path

def call(db,project,path,mp,mode,q,cap,rewrite):
    mp.setattr(get_settings(),"continuation_strategy",mode)
    ctx=CP.build_content_context(session=db,project=project,node=path[-1],active_path=path,mode="generate",
        instruction=q,budget_chars=cap,use_author_preferences=True)
    if rewrite:CP.fit_context_user(ctx,rewrite)
    calls=[]
    class Capture(FakeProvider):
        def generate_text(self,*,system,user,**kw):
            calls.append((system,user))
            return LLMResult(text="雨水滴在草梢上。",model=self.model)
    generate_once(project=project,session=db,endpoint="content:generate",system=ctx.system,user=ctx.user,mode="generate",
        retry_truncated=False,provider_factory=lambda _:Capture(model="fake-independent"))
    assert calls==[(ctx.system,ctx.user)]
    return ctx,calls[0][0]+calls[0][1]

IDS=[("suitcase",f"L{i:02d}") for i in range(1,10)]+[("window",f"W{i:02d}") for i in range(1,5)]
@pytest.mark.parametrize("key,case_id",IDS)
def test_public_matrix(key,case_id,db_session,monkeypatch):
    cfg=json.loads((Path(__file__).resolve().parents[2]/"docs/续写上下文/验收样本.json").read_text(encoding="utf-8"))[key]
    case=next(c for c in cfg["cases"] if c["id"]==case_id)
    p,path=seed(db_session,key,cfg,case)
    cap=case.get("optional_chars",20000)
    rewrite=pad("",cfg.get("retry_pad","修订。"),case.get("retry_chars",0))
    markers=cfg["marks"] if key=="suitcase" else [cfg["anchor"].strip()]
    logs={}; legacy=None
    for mode in ("legacy","shadow","candidate"):
        ctx,text=call(db_session,p,path,monkeypatch,mode,cfg["instruction"],cap,rewrite)
        present=[i+1 for i,m in enumerate(markers) if m in text]
        refs=[(b,r) for b in ctx.blocks if not b.dropped for r in b.source_refs if r.get("node_id") and "start" in r and "end" in r]
        if mode=="legacy": legacy=text
        if mode=="shadow": assert text==legacy
        if mode=="candidate":
            assert ctx.strategy=="candidate" and len(present)==len(markers),(case_id,present)
            for i,m in enumerate(markers):
                n=path[i if key=="suitcase" else cfg["anchor_i"]-1]
                valid=False
                for b,r in refs:
                    if r["node_id"]!=n.id: continue
                    raw=n.content if r.get("source_kind")=="node" else db_session.get(NodeSummary,r["summary_id"]).summary
                    s,e=r["start"],r["end"]
                    assert 0<=s<e<=len(raw)
                    seg=raw[s:e]
                    if m in seg and seg in text and seg in b.text:
                        assert r["content_hash"]==hashlib.sha256(n.content.encode()).hexdigest()
                        assert str(r["revision"])==str(n.content_generation)
                        valid=True
                assert valid,(case_id,mode,n.title,m)
            if key=="window":
                assert not ("这天晚上大家在屋外散步。" in text)
                assert any(r.get("node_id")==path[-2].id and r["end"]==len(path[-2].content) for b,r in refs)
            if case_id=="L06":
                assert any(r.get("node_id")==path[-2].id and r["end"]==len(path[-2].content) for b,r in refs)
        logs[mode]={"chars":len(text),"hits":present,"sha256":hashlib.sha256(text.encode()).hexdigest(),
           "summary_refs":sum(len(b.source_refs) for b in ctx.blocks if b.id=="chapter_summaries" and not b.dropped)}
    print("EVIDENCE",case_id,json.dumps(logs,sort_keys=True))


