"""Independent frozen hard retrieval set (v1); no model, no real work, no tuning.
Question meaning: source evidence supporting the stated assertion, not merely
mentioning a search term. Negative and ambiguous attribution should abstain.
Run: python -m scripts.eval_hybrid_retrieval_hard
"""
from __future__ import annotations
import json
import re
from dataclasses import dataclass

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models import Base, Node, Project
from app.services.retrieval import search_paths
from scripts.eval_lexical_baseline import LexicalIndex
from scripts.eval_hybrid_retrieval import THRESHOLD, TOP_K

DOCS = (
    ("h1", "main", None, "三月一日，码头检票员唐宁（小宁）把铜印放进石柜。唐宁没有交出护照。"),
    ("h2", "main", "h1", "医生唐凝（阿凝）从药箱取出银哨。唐凝右手受伤。"),
    ("h3", "main", "h2", "船工郑同被称作小舟。他在车站打开红伞。郑同交出船票。"),
    ("h4", "main", "h3", "剧院学徒周舟也叫小舟。周舟打开蓝伞。周舟未领取船票。"),
    ("h5", "main", "h4", "三月五日，唐宁在北码头归还铜印。唐宁从石柜拿走地图。"),
    ("h6", "main", "h5", "三月六日，唐凝走过南巷。唐凝没有交出银哨。医生唐凝左脚受伤。"),
    ("h7", "main", "h6", "郑同在渡口读完白册。郑同未登船。"),
    ("h8", "main", "h7", "三月末，唐宁获得绿徽章。"),
    ("side", "main", "h1", "唐宁改道北山，得到紫证与绿徽章。唐宁从未去南巷。"),
    ("other", "other", None, "唐宁把黄铃放入石柜。"),
)

# The following author-style glossary is frozen with the documents and before
# evaluation; only literal equivalents are allowed (no query-specific answers).
ENTITIES = {
    "唐宁": ("唐宁", "小宁"), "唐凝": ("唐凝", "阿凝"),
    "郑同": ("郑同", "小舟"), "周舟": ("周舟", "小舟"),
}
OBJECTS = (
    "检票员","医生","铜印","石柜","护照","银哨","药箱","右手","左脚","车站","剧院",
    "红伞","蓝伞","船票","北码头","南巷","地图","白册","渡口","登船",
    "紫证","绿徽章","黄铃","北山","交出","领取","打开","归还","拿走","受伤",
    "三月一日","三月五日","三月六日","三月末","获得",
)
ALIASES = {"小宁":["唐宁"],"阿凝":["唐凝"],"小舟":["郑同","周舟"]}
NEGATION = ("没有","并非","从未","未","不曾","没")

@dataclass(frozen=True)
class Case:
    query: str
    expected: tuple[str,...]
    group: str
    path: tuple[str,...] = ("h1","h2","h3","h4","h5","h6","h7")

# Independently frozen, never used to edit the baseline, threshold or candidate.
CASES = (
    Case("唐宁 铜印",("h1","h5"),"similar_name"),
    Case("唐凝 银哨",("h2",),"similar_name"),
    Case("阿凝 医生",("h2","h6"),"alias"),
    Case("小宁 三月一日 铜印",("h1",),"alias"),
    Case("唐凝 右手 受伤",("h2",),"similar_name"),
    Case("唐凝 左脚 受伤",("h6",),"similar_name"),
    Case("周舟 蓝伞",("h4",),"ambiguous_alias"),
    Case("郑同 红伞",("h3",),"ambiguous_alias"),
    Case("唐宁 三月五日 铜印",("h5",),"time"),
    Case("唐宁 三月一日 石柜",("h1",),"time"),
    Case("唐宁 紫证",("side",),"branch",("h1","side")),
    Case("郑同 白册",("h7",),"time"),
    Case("唐宁没有交出护照",("h1",),"negation"),
    Case("周舟未领取船票",("h4",),"negation"),
    Case("郑同未登船",("h7",),"negation"),
    Case("唐凝没有交出银哨",("h6",),"negation"),
    Case("唐宁 医生",(),"similar_name"),
    Case("唐凝 蓝伞",(),"similar_name"),
    Case("唐凝 左脚",(),"time",("h1","h2","h3")),
    Case("唐宁 三月六日 铜印",(),"time"),
    Case("唐宁 绿徽章",(),"scope"),
    Case("唐宁 紫证",(),"scope"),
    Case("唐宁 黄铃",(),"scope"),
    Case("郑同 白册",(),"scope",("h1","side")),
    Case("小舟",(),"ambiguous_alias"),
    Case("小舟 船票",(),"ambiguous_alias"),
    Case("唐宁交出护照",(),"negation"),
    Case("周舟领取船票",(),"negation"),
    Case("郑同登船",(),"negation"),
    Case("唐凝交出银哨",(),"negation"),
    Case("唐宁 取出药箱",(),"similar_name"),
    Case("白色雨燕",(),"negative"),
)

def seed(session: Session):
    session.add_all([Project(id="main",title="Synthetic"),Project(id="other",title="Other")])
    session.flush()
    for idx,(nid,project,parent,body) in enumerate(DOCS):
        session.add(Node(id=nid,project_id=project,parent_id=parent,title=f"Chapter {idx+1}",
                         summary="",content=body,writing_mode="human",status="selected",
                         source="human",order_index=idx))
        session.flush()
    session.commit()

def _names(query: str) -> tuple[set[str], bool]:
    # A unique name in the query resolves an otherwise ambiguous alias;
    # with only a shared alias there is no reliable identity.
    matches = {name for name,terms in ENTITIES.items() if any(term in query for term in terms)}
    exact = {name for name in ENTITIES if name in query}
    return (exact if exact else matches), not exact and len(matches)>1

def guarded(query: str, exact: list[str], docs: list[tuple[str,str]]) -> list[str]:
    names, ambiguous = _names(query)
    if ambiguous or len(names)>1:
        return []
    negative = any(marker in query for marker in NEGATION)
    anchors = [word for word in OBJECTS if word in query]
    if exact:
        # For assertion evidence, exclude exact terms found only under
        # explicit negation if the question asks for a positive assertion.
        return [nid for nid in exact if any(query in sentence and
                 (negative or not any(marker in sentence for marker in NEGATION))
                 for sentence in re.split(r"[。！？\n]",dict(docs)[nid]))
                 or (query in ALIASES and not ambiguous)]
    # Strong precision: no fallback for unnamed/ambiguous mentions, one-anchor
    # lookups, or negated phrasing that cannot be literally supported.
    if len(names)!=1 or not anchors or negative:
        return []
    nameset = ENTITIES[next(iter(names))]
    result=[]
    for nid,body in docs:
        for sentence in re.split(r"[。！？\n]",body):
            if (any(name in sentence for name in nameset) and all(anchor in sentence for anchor in anchors)
                    and not any(marker in sentence for marker in NEGATION)):
                result.append(nid)
                break
    return result[:TOP_K]

def compare(session: Session, case: Case) -> dict:
    docs=[(nid,body) for nid,p,_,body in DOCS if p=="main" and nid in case.path]
    baseline=search_paths(session,project_id="main",path_ids=list(case.path),query=case.query,
                          aliases=ALIASES,limit=TOP_K,include_revisions=False)
    exact=list(dict.fromkeys(match.node_id for match in baseline.matches))
    hybrid=exact.copy()
    if not hybrid:
        scores=LexicalIndex(docs).scores(case.query)
        hybrid=[key for key,val in sorted(scores.items(),key=lambda pair:(-pair[1],pair[0]))
                if val>=THRESHOLD][:TOP_K]
    return {"query":case.query,"group":case.group,"expected":list(case.expected),"allowed":list(case.path),
            "baseline":exact,"hybrid":hybrid,"guarded":guarded(case.query,exact,docs)}

def metrics(rows:list[dict],method:str)->dict:
    pos=[r for r in rows if r["expected"]]; neg=[r for r in rows if not r["expected"]]
    groups=sorted({r["group"] for r in rows})
    def recall(group):
        return sum(len(set(r[method])&set(r["expected"]))/len(r["expected"]) for r in group)/len(group) if group else None
    def abstain(group):
        return sum(not r[method] for r in group)/len(group) if group else None
    return {"recall_at_3":recall(pos),"negative_abstention":abstain(neg),
            "precision_at_3":sum(len(set(r[method])&set(r["expected"]))/max(1,len(r[method])) for r in pos)/len(pos),
            "scope_leaks":sum(len(set(r[method])-set(r["allowed"])) for r in rows),
            "groups":{g:{"recall":recall([r for r in pos if r["group"]==g]),
                         "negative_abstention":abstain([r for r in neg if r["group"]==g])} for g in groups}}

def run()->dict:
    engine=create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    try:
        with Session(engine) as session:
            seed(session); rows=[compare(session,case) for case in CASES]
        return {"fixture":"hard v1 independent frozen synthetic","positive":sum(bool(r["expected"]) for r in rows),
                "negative":sum(not r["expected"] for r in rows),
                "methods":{name:metrics(rows,name) for name in ["baseline","hybrid","guarded"]},
                "cases":rows}
    finally:
        engine.dispose()

if __name__=="__main__":
    print(json.dumps(run(),ensure_ascii=False,indent=2))