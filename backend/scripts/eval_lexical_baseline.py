"""词法向量基线：同一批 110 条检索案例上的 char n-gram TF-IDF + 余弦。

为什么做这个：仓库里的检索评测证明「结构化 + 关键词」能到 100%，但一直
没有第二套检索器做对照。没有对照，「为什么不上向量」就只有论证没有数字。

这里刻意不下载 embedding 模型：一是不想为一个对照实验引入 100MB+ 依赖，
二是**先要看清楚上限**——如果连纯词法向量都打不过现有检索，那么问题不在
「有没有语义模型」，而在结构（分支隔离、历史版本、负例判定）。

统计口径与 tests/test_agent_retrieval_eval.py 一致：
- 标准集 40：area 不属于 hard / negative
- 难例集 45：case["hard"] 为真（hard-* 系列）
- 负例 25：expected_empty 为真，衡量「什么都不该返回」时会不会乱给
"""

from __future__ import annotations

import argparse
import json
import math
import re
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

EVAL_DIR = Path(__file__).resolve().parent.parent / "tests" / "eval"
FIXTURE = EVAL_DIR / "story_fixture_xiangyang.json"
CASES = EVAL_DIR / "search_cases_xiangyang.jsonl"
TOP_K = 5
THRESHOLDS = (0.0, 0.05, 0.1, 0.15, 0.2, 0.3)

_ASCII_WORD = re.compile(r"[a-z0-9_]+")
_CJK_RUN = re.compile(r"[\u4e00-\u9fff]+")


def tokens(text: str | None) -> list[str]:
    """CJK 单字 + 二元组，ASCII 词；单字保证「一字符查询」也有东西可匹配。"""
    value = (text or "").lower()
    out: list[str] = []
    for match in _ASCII_WORD.finditer(value):
        word = match.group(0)
        if len(word) >= 2:
            out.append("w:" + word)
    for run in _CJK_RUN.findall(value):
        for char in run:
            out.append("c:" + char)
        for index in range(len(run) - 1):
            out.append("b:" + run[index : index + 2])
    return out


def load_documents() -> list[tuple[str, str]]:
    """一份文档 = 一个节点或一条历史修订；返回 (node_id, text)。"""
    fixture = json.loads(FIXTURE.read_text(encoding="utf-8"))
    docs: list[tuple[str, str]] = []
    for node in fixture["nodes"]:
        text = " ".join(
            str(node.get(key) or "")
            for key in ("title", "summary", "event", "core", "content")
        )
        docs.append((str(node["id"]), text))
    for revision in fixture.get("revisions") or []:
        text = " ".join(
            str(revision.get(key) or "")
            for key in ("title", "summary", "content")
        )
        docs.append((str(revision["node_id"]), text))
    return docs


class LexicalIndex:
    def __init__(self, docs: list[tuple[str, str]]) -> None:
        self.docs = docs
        document_frequency: Counter[str] = Counter()
        for _, text in docs:
            document_frequency.update(set(tokens(text)))
        total = len(docs)
        self.idf = {
            term: math.log((total + 1) / (count + 1)) + 1.0
            for term, count in document_frequency.items()
        }
        self.vectors = [self._vector(text) for _, text in docs]

    def _vector(self, text: str | None) -> dict[str, float]:
        counts = Counter(tokens(text))
        weighted = {
            term: (1.0 + math.log(count)) * self.idf.get(term, 0.0)
            for term, count in counts.items()
        }
        norm = math.sqrt(sum(value * value for value in weighted.values())) or 1.0
        return {term: value / norm for term, value in weighted.items() if value}

    def scores(self, query: str) -> dict[str, float]:
        """每个节点取它所有文档里的最高分（当前正文或历史修订命中都算）。"""
        query_vector = self._vector(query)
        best: dict[str, float] = {}
        for (node_id, _), vector in zip(self.docs, self.vectors):
            score = sum(
                weight * vector.get(term, 0.0)
                for term, weight in query_vector.items()
            )
            if score > best.get(node_id, 0.0):
                best[node_id] = score
        return best


def load_cases() -> list[dict[str, Any]]:
    return [
        json.loads(line)
        for line in CASES.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def group_of(case: dict[str, Any]) -> str:
    if case.get("expected_empty"):
        return "negative"
    return "hard" if case.get("hard") else "standard"


def evaluate(index: LexicalIndex, cases: list[dict[str, Any]], top_k: int) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    for case in cases:
        scores = index.scores(str(case["query"]))
        ranked = sorted(scores.items(), key=lambda item: item[1], reverse=True)[:top_k]
        top_nodes = [node_id for node_id, _ in ranked]
        best = ranked[0][1] if ranked else 0.0
        expected = case.get("expected_node")
        results.append(
            {
                "id": case["id"],
                "area": case.get("area"),
                "group": group_of(case),
                "query": case["query"],
                "expected": expected,
                "critical": bool(case.get("critical")),
                "top": top_nodes,
                "score": round(best, 4),
                "hit": (expected in top_nodes) if expected else None,
            }
        )
    return results


def summarize(results: list[dict[str, Any]]) -> dict[str, Any]:
    summary: dict[str, Any] = {}
    for group in ("standard", "hard", "negative"):
        rows = [row for row in results if row["group"] == group]
        if group == "negative":
            summary[group] = {
                "cases": len(rows),
                "always_returns_something": len(rows),
            }
        else:
            hits = sum(1 for row in rows if row["hit"])
            summary[group] = {
                "cases": len(rows),
                "hits": hits,
                "recall": round(hits / len(rows), 4) if rows else None,
            }
    critical = [row for row in results if row["critical"] and row["hit"] is False]
    summary["critical_misses"] = len(critical)
    summary["critical_miss_ids"] = [row["id"] for row in critical]
    return summary


def threshold_row(results: list[dict[str, Any]], tau: float) -> dict[str, Any]:
    """tau 以上才回答；负例只有在最高分低于 tau 时才算「正确地什么都没给」。"""
    positives = [row for row in results if row["group"] != "negative"]
    negatives = [row for row in results if row["group"] == "negative"]
    answered_hits = sum(
        1 for row in positives if row["hit"] and row["score"] >= tau
    )
    negatives_passed = sum(1 for row in negatives if row["score"] < tau)
    return {
        "tau": tau,
        "standard_recall": round(
            sum(
                1
                for row in positives
                if row["group"] == "standard" and row["hit"] and row["score"] >= tau
            )
            / 40,
            4,
        ),
        "hard_recall": round(
            sum(
                1
                for row in positives
                if row["group"] == "hard" and row["hit"] and row["score"] >= tau
            )
            / 45,
            4,
        ),
        "all_positive_recall": round(answered_hits / len(positives), 4),
        "negative_pass": round(negatives_passed / len(negatives), 4),
    }


def per_area(results: list[dict[str, Any]]) -> list[dict[str, Any]]:
    areas: dict[str, list[dict[str, Any]]] = {}
    for row in results:
        if row["group"] == "negative":
            continue
        areas.setdefault(str(row["area"]), []).append(row)
    rows = []
    for area, items in sorted(areas.items()):
        hits = sum(1 for item in items if item["hit"])
        rows.append(
            {
                "area": area,
                "cases": len(items),
                "hits": hits,
                "recall": round(hits / len(items), 4),
            }
        )
    return rows


def render_markdown(report: dict[str, Any]) -> str:
    lines = [
        "char n-gram TF-IDF 基线，Top-5；语料 = 16 个节点（标题/摘要/事件/核心/正文）+ 2 条历史修订。",
        "",
        "| 阈值 tau | 标准集 Recall@5 | 难例集 Recall@5 | 负例正确空返回 |",
        "|---:|---:|---:|---:|",
    ]
    for row in report["thresholds"]:
        lines.append(
            f"| {row['tau']:.2f} | {row['standard_recall']:.1%} | "
            f"{row['hard_recall']:.1%} | {row['negative_pass']:.1%} |"
        )
    lines += [
        "",
        "| 类别 | 案例 | 命中 | Recall@5 |",
        "|---|---:|---:|---:|",
    ]
    for row in report["areas"]:
        lines.append(
            f"| {row['area']} | {row['cases']} | {row['hits']} | {row['recall']:.1%} |"
        )
    summary = report["summary"]
    lines += [
        "",
        f"关键漏召回：{summary['critical_misses']} 条"
        + (f"（{', '.join(summary['critical_miss_ids'])}）" if summary["critical_miss_ids"] else ""),
    ]
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description="词法向量检索基线")
    parser.add_argument("--top-k", type=int, default=TOP_K)
    parser.add_argument("--json-out", default=None)
    args = parser.parse_args()

    index = LexicalIndex(load_documents())
    cases = load_cases()
    results = evaluate(index, cases, args.top_k)
    report = {
        "generated_at": datetime.now(timezone.utc)
        .replace(microsecond=0)
        .isoformat()
        .replace("+00:00", "Z"),
        "method": "char n-gram TF-IDF + cosine",
        "top_k": args.top_k,
        "documents": len(index.docs),
        "summary": summarize(results),
        "thresholds": [threshold_row(results, tau) for tau in THRESHOLDS],
        "areas": per_area(results),
        "results": results,
    }

    print(render_markdown(report))
    if args.json_out:
        output = Path(args.json_out)
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        print(f"\n已写入 {output}")


if __name__ == "__main__":
    main()
