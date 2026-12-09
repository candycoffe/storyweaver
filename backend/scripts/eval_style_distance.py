"""留出稿的文风距离与结构指标（替代方案 A：自动代理指标）。

不评「写得好不好」——那需要人。这里只回答三个代码能回答的问题：

1. 它与作者前 14 章的统计特征差多少（句长 / 对白 / 第一人称 / 段落）；
2. 它有没有照抄前文（字符 n-gram 重合率）；
3. 它有没有碰到本章事件链的关键实体（关键词覆盖）。

指标全部可复现：同一份稿跑两次结果相同。结论只能写到「统计上接近 /
没有照抄 / 碰到了哪些物件」，不能写成「文学质量更好」。

用法：
    cd backend
    uv run python scripts/eval_style_distance.py
    uv run python scripts/eval_style_distance.py --json-out tests/eval/heldout_metrics.json
"""

from __future__ import annotations

import argparse
import json
import re
import statistics
import sys
from pathlib import Path
from typing import Any

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.llm.style_contract import StyleContract, audit_text  # noqa: E402

EVAL_DIR = Path(__file__).resolve().parents[1] / "tests" / "eval"
CANDIDATES = ("H", "C1b", "C2b", "C3b")
# 可选对照稿：存在就一起算（例如补了 core 之后生成的 C4）。
OPTIONAL = ("C4",)
NGRAM = 4
# 本章事件链的关键实体：来自 xy-15.summary（他睡着 / 一个人 / 二楼 / 积木 / 房间）
# 与标题（重拼帆船）。只作「有没有碰到」的弱检查，不判断写得好不好。
EVENT_TERMS = ("二楼", "积木", "房间", "睡着", "帆船")

# 统计口径与产品一致：复用 audit_text 的 stats，不另写一套。
EMPTY_CONTRACT = StyleContract(
    primary="",
    accent=None,
    granularity="scene",
    rules=(),
    sample="",
    narrative_voice="",
    syntax="",
    diction="",
    dialogue="",
    paragraph="",
    warnings=(),
)


def stats(text: str) -> dict[str, Any]:
    return audit_text(text, EMPTY_CONTRACT)["stats"]


def ngrams(text: str, n: int = NGRAM) -> set[str]:
    cleaned = re.sub(r"\s", "", text or "")
    return {
        cleaned[index : index + n] for index in range(max(0, len(cleaned) - n + 1))
    }


def overlap(candidate: str, reference: str) -> float:
    """候选稿的 n-gram 有多少也出现在参考文本里。

    高 = 像照抄前文；过低也不见得好，但本指标只回答「有没有照抄」。
    """
    own = ngrams(candidate)
    if not own:
        return 0.0
    return len(own & ngrams(reference)) / len(own)


def coverage(text: str, terms: tuple[str, ...]) -> tuple[int, list[str]]:
    hits = [term for term in terms if term in (text or "")]
    return len(hits), hits


def load() -> tuple[list[str], dict[str, str]]:
    fixture = json.loads(
        (EVAL_DIR / "story_fixture_holdout.json").read_text(encoding="utf-8")
    )
    prior = [
        node.get("content") or ""
        for node in fixture["nodes"]
        if node["id"] != "xy-15" and (node.get("content") or "").strip()
    ]
    answer = json.loads(
        (EVAL_DIR / "holdout_answer.json").read_text(encoding="utf-8")
    )
    drafts: dict[str, str] = {"H": answer["content"]}
    for label in CANDIDATES[1:] + OPTIONAL:
        path = EVAL_DIR / "holdout_drafts" / f"{label}.json"
        if not path.exists():
            continue
        drafts[label] = json.loads(path.read_text(encoding="utf-8"))["content"]
    return prior, drafts


def build_report() -> dict[str, Any]:
    prior, drafts = load()
    prior_stats = [stats(text) for text in prior]
    keys = (
        "avg_sentence_chars",
        "sentence_cv",
        "dialogue_ratio",
        "first_person_count",
        "simile_count",
        "paragraphs",
    )
    baseline = {
        key: round(statistics.median([item[key] for item in prior_stats]), 2)
        for key in keys
    }
    reference = "\n".join(prior)
    rows: list[dict[str, Any]] = []
    for label, text in drafts.items():
        own = stats(text)
        hits_count, hits = coverage(text, EVENT_TERMS)
        row: dict[str, Any] = {"label": label}
        row.update({key: own[key] for key in keys})
        row["chars"] = own["chars"]
        row["ngram_overlap"] = round(overlap(text, reference), 3)
        row["event_coverage"] = f"{hits_count}/{len(EVENT_TERMS)}"
        row["event_hits"] = hits
        # 相对基线的偏离（百分比）；只有前四项有可比性。
        row["deviation"] = {
            key: (
                round((own[key] - baseline[key]) / baseline[key] * 100, 1)
                if baseline[key]
                else None
            )
            for key in ("avg_sentence_chars", "sentence_cv", "dialogue_ratio")
        }
        rows.append(row)
    return {
        "baseline": baseline,
        "prior_chapters": len(prior),
        "rows": rows,
        "event_terms": list(EVENT_TERMS),
        "ngram": NGRAM,
    }


def to_markdown(report: dict[str, Any]) -> str:
    baseline = report["baseline"]
    lines = [
        "# 留出稿文风距离与结构指标",
        "",
        "> 自动代理指标，不评文学质量。同一份稿跑两次结果相同。",
        f"> 基线：作者前 {report['prior_chapters']} 章的统计量中位数。",
        f"> n-gram 重合：字符 {report['ngram']}-gram，与前 14 章全文比较；高 = 像照抄。",
        "",
        "| 稿 | 字数 | 段数 | 平均句长 | 句长变异 | 对白占比 | 第一人称 | 比喻 | 与原文重合 | 事件覆盖 |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for row in report["rows"]:
        lines.append(
            "| {label} | {chars} | {paragraphs} | {avg_sentence_chars} | {sentence_cv} | "
            "{dialogue_ratio} | {first_person_count} | {simile_count} | {ngram_overlap} | "
            "{event_coverage} |".format(**row)
        )
    lines += [
        "",
        "基线：平均句长 {avg_sentence_chars} · 句长变异 {sentence_cv} · 对白占比 "
        "{dialogue_ratio} · 第一人称 {first_person_count} · 比喻 {simile_count} · "
        "段数 {paragraphs}".format(**baseline),
        "",
    ]
    for row in report["rows"]:
        deviation = row["deviation"]
        lines.append(
            "- {label}：句长 {:+}% · 变异 {:+}% · 对白 {:+}% · 事件命中 {}".format(
                deviation["avg_sentence_chars"] or 0,
                deviation["sentence_cv"] or 0,
                deviation["dialogue_ratio"] or 0,
                "、".join(row["event_hits"]) or "（无）",
                label=row["label"],
            )
        )
    lines += [
        "",
        "**怎么读**：",
        "",
        "- 句长/变异/对白接近基线，说明「读起来像同一个人写的」有一半的统计依据；",
        "- 重合率显著高（例如 >0.2）要检查是不是照抄前文；",
        "- 事件覆盖只说明碰到了物件，不说明写对了。",
        "",
        "**不能怎么读**：这些数字不能替代人类盲评，也不能证明「AI 写得比作者好」。",
        "",
    ]
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description="留出稿文风距离与结构指标")
    parser.add_argument("--json-out", type=Path, default=None)
    args = parser.parse_args()
    report = build_report()
    print(to_markdown(report))
    if args.json_out:
        args.json_out.write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print(f"JSON: {args.json_out}")


if __name__ == "__main__":
    main()
