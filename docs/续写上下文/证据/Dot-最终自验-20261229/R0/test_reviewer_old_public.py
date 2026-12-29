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
    if hasattr(get_settings(),"continuation_strategy"): mp.setattr(get_settings(),"continuation_strategy",mode)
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


CASES=[("suitcase",f"L{i:02d}") for i in range(1,10)]+[("window",f"W{i:02d}") for i in range(1,5)]
@pytest.mark.parametrize("group,cid",CASES)
def test_baseline(group,cid,db_session,monkeypatch):
    cfg=json.loads((Path(__file__).resolve().parents[2]/"docs/续写上下文/验收样本.json").read_text(encoding="utf-8"))[group]
    case=next(c for c in cfg["cases"] if c["id"]==cid)
    p,path=seed(db_session,group,cfg,case)
    retry=pad("",cfg.get("retry_pad","修订。"),case.get("retry_chars",0))
    ctx,t=call(db_session,p,path,monkeypatch,"legacy",cfg["instruction"],case.get("optional_chars",20000),retry)
    if group=="suitcase":
        missing=[i for i,m in enumerate(cfg["marks"],1) if m not in t]
        print("B02",cid,"system+user chars",len(t),"missing",missing)
        assert missing==case["before_missing"]
    else:
        count=sum(len(b.source_refs) for b in ctx.blocks if b.id=="chapter_summaries" and not b.dropped)
        found=cfg["anchor"].strip() in t
        print("B02",cid,"system+user chars",len(t),"summary_refs",count,"found",found)
        assert count==case["before_summaries"] and found==case["before_found"]

