"""R03 eight-factor real Fake writer audit, using only the supplied holdout inputs."""
from pathlib import Path
from itertools import product
from sqlalchemy import select
import json
import pytest

from app.config import get_settings
from app.llm.providers import FakeProvider
from app.llm.base import LLMResult
from app.llm.context_manifest import estimate_tokens
from app.models import Node, NodeSummary
from app.services.ledger_sync import content_hash
from scripts.run_holdout_draft import _seed, _seed_ledger_from_history, DEFAULT_INSTRUCTION

DATA=Path(__file__).parent/"eval"
FIXTURE=DATA/"story_fixture_holdout.json"
HISTORY=DATA/"ledger_history.json"

# Expected evidence only for assertions (never supplied to writer/selector).
EXPECT={
    "xy-08": ("我也能够像他一样的玩积木就好了",),
    "xy-10": ("风都能够通过摇动风铃来创造音乐","而我却什么都创造不了"),
    "xy-14": ("我明天正午就会死了",),
}


def extract_summary(body):
    """Deterministic three-position extract from authorized confirmed body only;
    no model, no plan field, no diagnostic-specific filtering."""
    paras=[p.strip() for p in body.split("\n\n") if p.strip()]
    if not paras:
        return body
    indexes=sorted({0,len(paras)//2,len(paras)-1})
    return "\n".join(paras[i] for i in indexes)


@pytest.mark.parametrize("summaries,ledger,core",list(product((False,True),repeat=3)),
                         ids=[f"S{int(s)}L{int(l)}C{int(c)}" for s,l,c in product((False,True),repeat=3)])
def test_r03_holdout_actual_writer(client,session_factory,monkeypatch,summaries,ledger,core):
    settings=get_settings()
    assert settings.llm_provider=="fake"
    monkeypatch.setattr(settings,"continuation_strategy","candidate")
    raw=json.loads(FIXTURE.read_text(encoding="utf-8"))
    assert len(raw["nodes"])==15 and not raw["nodes"][-1]["content"] and raw["nodes"][-1]["core"] is None
    with session_factory() as session:
        project=_seed(session,FIXTURE)
        nodes=session.scalars(select(Node).where(Node.project_id==project.id)).all()
        source={}
        summary_sources={}
        if ledger:
            imported=_seed_ledger_from_history(session,project.id,HISTORY)
        else:
            imported={"facts":0,"relations":0,"events":0}
        for n in nodes:
            if not core:
                n.core=None
            elif n.id=="xy-15":
                # The explicitly supplied scene event, not a missing ending
                # or inferred new outcome, is the only target core variant.
                n.core=raw["nodes"][-1]["event"]
            if not n.content:
                continue
            source[n.id]=n.content
            if summaries:
                row=NodeSummary(project_id=project.id,node_id=n.id,summary=extract_summary(n.content),
                    source_hash=content_hash(n.content),content_generation=n.content_generation,status="active")
                session.add(row)
                session.flush()
                summary_sources[row.id]=row.summary
        session.commit()
    calls=[]
    def capture(self,*,system,user,max_tokens,**kwargs):
        calls.append((system,user))
        return LLMResult(text="她抬起手，静静地望着积木。",model=self.model)
    monkeypatch.setattr(FakeProvider,"generate_text",capture)
    r=client.post("/api/v1/nodes/xy-15/select")
    assert r.status_code==200,r.text
    r=client.post("/api/v1/nodes/xy-15/content:generate",json={"preview":True,"instruction":DEFAULT_INSTRUCTION})
    assert r.status_code==200,r.text
    assert len(calls)>=1
    final=calls[-1][0]+calls[-1][1]
    blocks=r.json()["context_manifest"]
    used_refs=[ref for b in blocks if not b.get("dropped") for ref in b.get("source_refs",[])
               if "start" in ref and "end" in ref]
    observed=[]
    for ref in used_refs:
        n_id=ref["node_id"]
        assert n_id in source
        body=summary_sources[ref["summary_id"]] if ref.get("type")=="summary" else source[n_id]
        assert 0<=ref["start"]<ref["end"]<=len(body)
        span=body[ref["start"]:ref["end"]]
        assert span in final
        assert ref["content_hash"]==content_hash(source[n_id])
        for term in EXPECT.get(n_id,()):
            if term in span:
                observed.append((n_id,term,ref["type"],ref["start"],ref["end"]))
    coverage={i:all(any(row[0]==i and row[1]==q for row in observed) for q in terms)
              for i,terms in EXPECT.items()}
    ledger_chars=sum(b["chars"] for b in blocks if not b.get("dropped") and b["id"] in
                     ("ledger_facts","ledger_relations","open_events"))
    print(f"R03 S{int(summaries)}L{int(ledger)}C{int(core)} import={imported} ledger_chars={ledger_chars} "
          f"writer_calls={len(calls)} actual_chars={len(final)} estimated_tokens={estimate_tokens(final)} "
          f"coverage={coverage} refs={[(n,k,a,b) for n,_,k,a,b in observed]}")
    assert all(coverage.values()),coverage

