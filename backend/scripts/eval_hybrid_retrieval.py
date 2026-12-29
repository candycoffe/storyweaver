"""Synthetic, offline hybrid retrieval audit. No real stories or model APIs.
Run from backend: python -m scripts.eval_hybrid_retrieval
Threshold and questions frozen before first run. No tuning on these cases.
"""
from __future__ import annotations

import json
import time
from dataclasses import dataclass
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models import Base, Node, Project
from app.services.retrieval import search_paths
from scripts.eval_lexical_baseline import LexicalIndex

TOP_K = 3
THRESHOLD = 0.16
ALIASES = {"怀表": ["袋表"], "纸鹤": ["折纸鸟"], "灯塔": ["航标塔"]}
CHAPTERS = [
    ("c1", "第一章", "岑宁从书架后取出一只银色袋表，表针停在十一点，背面刻着燕子。"),
    ("c2", "第二章", "南渡口停班，林桥把船票折成折纸鸟，塞在窗棂里，约好雨停再走。"),
    ("c3", "第三章", "仓库大门挂着铁锁，钥匙藏在墙脚的空花盆下，梁叔只告诉岑宁。"),
    ("c4", "第四章", "航标塔顶层的红灯熄灭了。值夜者扭伤左脚，扶着木栏下楼。"),
    ("c5", "第五章", "岑宁翻开账册，发现三月十日的煤油记录被人刮掉，剩下一条蓝色墨痕。"),
    ("c6", "第六章", "暴雨冲垮石桥，岑宁只好沿河堤绕路；她把写好的道歉信留在门缝。"),
    ("c7", "第七章", "林桥在车站看见远行的母亲，终于张口挽留。母亲没有回头，只放下一把雨伞。"),
    ("c8", "第八章", "月末取出刻有海鸥的木盒，里头藏着一张船员名册。"),
]
OUT_OF_SCOPE = [
    ("side", "旁支", "月末未去车站，而在北山发现紫晶钥匙和银色袋表。"),
    ("other", "他作", "紫晶钥匙，海鸥木盒，白色雪狐。"),
]

@dataclass(frozen=True)
class Case:
    query: str
    relevant: tuple[str, ...]
    group: str
    upto: int = 7

# 第八章作为当前范围以外的未来资料；另有显式旁支及越项目记录。
CASES = (
    Case("银色袋表", ("c1",), "exact"),
    Case("怀表", ("c1",), "alias"),
    Case("纸鹤", ("c2",), "alias"),
    Case("灯塔", ("c4",), "alias"),
    Case("空花盆", ("c3",), "exact"),
    Case("蓝色墨痕", ("c5",), "exact"),
    Case("袋表的指针为何停住", ("c1",), "overlap"),
    Case("渡口为何暂停渡船", ("c2",), "overlap"),
    Case("花盆下面放了什么", ("c3",), "overlap"),
    Case("值夜的人脚部受伤", ("c4",), "overlap"),
    Case("账册上被擦掉的煤油条目", ("c5",), "overlap"),
    Case("石桥损毁之后绕道而行", ("c6",), "overlap"),
    Case("舍不得亲人远去", ("c7",), "paraphrase"),
    Case("把歉意藏在住处入口处", ("c6",), "paraphrase"),
    Case("信物背部雕着候鸟", ("c1",), "paraphrase"),
    Case("未经对方同意的借款", (), "negative"),
    Case("飞行器引擎故障", (), "negative"),
    Case("紫晶钥匙", (), "scope"),
    Case("船员名册", (), "scope"),
    Case("白色雪狐", (), "scope"),
    Case("煤油记录尚未出现", (), "scope", 4),
    Case("值夜者右手骨折", (), "negative"),
    Case("海边红灯一直亮着", (), "negative"),
    Case("母亲因何答应留下", (), "negative"),
)


def seed(session: Session) -> None:
    session.add_all([Project(id="synthetic", title="anonymous"), Project(id="other-work", title="other")])
    session.flush()
    previous = None
    for i, (node_id, title, content) in enumerate(CHAPTERS):
        session.add(Node(id=node_id, project_id="synthetic", parent_id=previous,
                         title=title, summary="", content=content, writing_mode="human",
                         status="selected", source="human", order_index=i))
        session.flush()
        previous = node_id
    for node_id, title, content in OUT_OF_SCOPE:
        session.add(Node(id=node_id, project_id="other-work" if node_id == "other" else "synthetic",
                         parent_id=None if node_id == "other" else "c1",
                         title=title, summary="", content=content,
                         writing_mode="human", status="branch", source="human", order_index=10))
    session.commit()


def compare(session: Session, case: Case) -> dict:
    ids = [row[0] for row in CHAPTERS[:case.upto]]
    started = time.perf_counter()
    baseline = search_paths(session, project_id="synthetic", path_ids=ids,
                            query=case.query, aliases=ALIASES,
                            limit=TOP_K, include_revisions=False)
    exact = list(dict.fromkeys(match.node_id for match in baseline.matches))
    baseline_ms = (time.perf_counter() - started) * 1000
    # Strong exact/alias results have priority. Only back off to the lexical
    # proxy when the existing engine abstains. Index strictly the allowed path.
    started = time.perf_counter()
    hybrid = exact.copy()
    scores = {}
    if not exact:
        docs = [(node_id, title + " " + content)
                for node_id, title, content in CHAPTERS[:case.upto]]
        scores = LexicalIndex(docs).scores(case.query)
        hybrid = [node_id for node_id, score in sorted(scores.items(), key=lambda p: (-p[1], p[0]))
                  if score >= THRESHOLD][:TOP_K]
    hybrid_ms = baseline_ms + (time.perf_counter() - started) * 1000
    return {
        "query": case.query, "group": case.group, "expected": list(case.relevant),
        "allowed": ids, "baseline": exact, "hybrid": hybrid,
        "fallback_max_score": round(max(scores.values(), default=0.0), 4),
        "baseline_ms": round(baseline_ms, 4), "hybrid_ms": round(hybrid_ms, 4)
    }


def summarize(rows: list[dict], name: str) -> dict:
    positive = [r for r in rows if r["expected"]]
    negative = [r for r in rows if not r["expected"]]
    def recall(data):
        return sum(len(set(r[name]) & set(r["expected"])) / len(r["expected"]) for r in data) / len(data)
    def precision(data):
        return sum(len(set(r[name]) & set(r["expected"])) / max(len(r[name]), 1) for r in data) / len(data)
    groups = sorted({r["group"] for r in positive})
    return {
        "positive_count": len(positive), "negative_count": len(negative),
        "recall_at_3": round(recall(positive), 4),
        "precision_at_3": round(precision(positive), 4),
        "mrr_at_3": round(sum(next((1 / i for i, hit in enumerate(r[name], 1)
                                   if hit in r["expected"]), 0) for r in positive) / len(positive), 4),
        "negative_abstention": round(sum(not r[name] for r in negative) / len(negative), 4),
        "scope_leaks": sum(len(set(r[name]) - set(r["allowed"])) for r in rows),
        "recall_by_group": {g: round(recall([r for r in positive if r["group"] == g]), 4) for g in groups},
        "scope_abstention": round(sum(not r[name] for r in negative if r["group"] == "scope")
                                  / sum(r["group"] == "scope" for r in negative), 4),
        "median_ms": round(sorted(r[name + "_ms"] for r in rows)[len(rows) // 2], 4)
    }


def run() -> dict:
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    try:
        with Session(engine) as session:
            seed(session)
            rows = [compare(session, case) for case in CASES]
        return {
            "dataset": "synthetic eight chapters, not representative of real literature",
            "proxy": "character n-gram TF-IDF; NOT semantic embeddings",
            "top_k": TOP_K, "threshold": THRESHOLD, "baseline": summarize(rows, "baseline"),
            "hybrid": summarize(rows, "hybrid"), "cases": rows
        }
    finally:
        engine.dispose()


if __name__ == "__main__":
    print(json.dumps(run(), ensure_ascii=False, indent=2))
