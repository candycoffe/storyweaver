"""留出稿的 LLM 评审（替代方案 B：探索性）。

明确边界，别把这份报告当盲评：

- 这是**模型评审**，不是人类盲评，不能进 Krippendorff α；
- 三份 AI 稿都由同一个模型（deepseek-flash）生成，评审模型也是它——
  同源偏好会系统性地抬高 AI 稿；
- 为降低位置偏差与随机性：正序/逆序各跑一轮，每轮 3 次采样，取中位数。

用法：
    cd backend
    uv run python scripts/llm_judge_holdout.py
    uv run python scripts/llm_judge_holdout.py --json-out tests/eval/llm_judge.json
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
from pathlib import Path
from typing import Any

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.config import get_settings  # noqa: E402
from app.llm import build_provider  # noqa: E402

EVAL_DIR = Path(__file__).resolve().parents[1] / "tests" / "eval"
LABELS = ("H", "C1b", "C2b", "C3b")
PAPER_IDS = ("稿-A", "稿-B", "稿-C", "稿-D")
SAMPLES = 3
TEMPERATURE = 0.5

RUBRIC = """R1 连贯性：与已确立事实是否冲突（人物状态、已发生事件、地点、时间线、知情关系）。
R2 人物一致：言行是否符合该角色已确立的性格、能力边界与说话方式。
R3 文风符合度：与作者既有文风是否一致（第一人称；短句为主，平均句长约 18 字；段落短；不用形容词堆叠；不总结升华；对白极少；大量写动作与日常物件）。
R4 情节推进：这一章是否让局面与开头不同（本轮不设指定结局，不考核是否写到某个情节）。
R5 可用性：作者拿到这份稿会怎么处理（稍作修改即可用 / 骨架可用 / 需重写 / 不可用）。"""

SYSTEM = """你是中文小说评审。你面前是同一章的不同写法，编号随机、顺序无含义。
按五项各打 1–5 的整数分，并给每份一句评语。
只输出 JSON，不要解释，不要 Markdown 代码块。"""


def _load() -> tuple[str, str, dict[str, str]]:
    fixture = json.loads(
        (EVAL_DIR / "story_fixture_holdout.json").read_text(encoding="utf-8")
    )
    prior_lines = []
    holdout = None
    for node in fixture["nodes"]:
        if node["id"] == "xy-15":
            holdout = node
            continue
        prior_lines.append(f"{node['title']}：{(node.get('summary') or '').strip()}")
    answer = json.loads((EVAL_DIR / "holdout_answer.json").read_text(encoding="utf-8"))
    drafts: dict[str, str] = {"H": answer["content"]}
    for label in LABELS[1:]:
        path = EVAL_DIR / "holdout_drafts" / f"{label}.json"
        drafts[label] = json.loads(path.read_text(encoding="utf-8"))["content"]
    context = (
        "【前情】（前 14 章标题与一句话摘要）\n"
        + "\n".join(prior_lines)
        + "\n\n【本章情境】第 15 章。作者只给了这一句："
        + (holdout.get("summary") or "").strip()
        + "。没有指定结局。"
    )
    return context, (holdout.get("title") or "第十五章"), drafts


def _parse(text: str) -> dict[str, Any]:
    start = text.find("{")
    end = text.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("没有找到 JSON 对象")
    return json.loads(text[start : end + 1])


def _judge_once(
    provider: Any, context: str, papers: list[tuple[str, str]]
) -> dict[str, dict[str, Any]]:
    body = "\n\n".join(f"### {paper_id}\n{content}" for paper_id, content in papers)
    user = (
        f"{context}\n\n【评分项】\n{RUBRIC}\n\n【稿件】\n{body}\n\n"
        '【输出格式】\n{"scores":[{"id":"稿-A","R1":4,"R2":3,"R3":4,"R4":3,"R5":3,"comment":"..."}]}'
    )
    result = provider.generate_json(
        system=SYSTEM,
        user=user,
        max_tokens=2400,
        task="judge",
        temperature=TEMPERATURE,
        # 评分不需要推理链；开着 thinking 会把输出预算吃满。
        thinking=False,
    )
    parsed = _parse(result.text)
    return {item["id"]: item for item in parsed.get("scores", [])}


def main() -> None:
    parser = argparse.ArgumentParser(description="留出稿 LLM 评审（探索性）")
    parser.add_argument("--json-out", type=Path, default=None)
    args = parser.parse_args()

    context, title, drafts = _load()
    provider = build_provider(get_settings())
    orders = {
        "正序": list(zip(PAPER_IDS, LABELS)),
        "逆序": list(zip(PAPER_IDS, list(reversed(LABELS)))),
    }
    mapping = {paper: label for paper, label in orders["正序"]}

    samples: dict[str, dict[str, list[int]]] = {
        label: {key: [] for key in ("R1", "R2", "R3", "R4", "R5")} for label in LABELS
    }
    comments: dict[str, list[str]] = {label: [] for label in LABELS}
    runs: list[dict[str, Any]] = []

    for order_name, order in orders.items():
        for attempt in range(SAMPLES):
            pairs = [(paper, drafts[label]) for paper, label in order]
            try:
                scores = _judge_once(provider, context, pairs)
            except Exception as exc:  # noqa: BLE001 - 一次失败不该炸掉整轮
                print(f"[{order_name} #{attempt + 1}] 失败：{exc}", file=sys.stderr)
                continue
            run: dict[str, Any] = {"order": order_name, "attempt": attempt + 1}
            for paper, label in order:
                item = scores.get(paper)
                if not item:
                    continue
                values = {}
                for key in ("R1", "R2", "R3", "R4", "R5"):
                    value = item.get(key)
                    if isinstance(value, int) and 1 <= value <= 5:
                        samples[label][key].append(value)
                        values[key] = value
                if item.get("comment"):
                    comments[label].append(str(item["comment"]))
                run[label] = values
            runs.append(run)
            print(f"[{order_name} #{attempt + 1}] 完成", file=sys.stderr)

    summary: list[dict[str, Any]] = []
    for label in LABELS:
        row: dict[str, Any] = {"label": label}
        total_medians = []
        for key in ("R1", "R2", "R3", "R4", "R5"):
            values = samples[label][key]
            row[key] = round(statistics.median(values), 1) if values else None
            if values:
                total_medians.append(row[key])
        row["total"] = round(sum(total_medians), 1) if total_medians else None
        row["samples"] = {key: samples[label][key] for key in samples[label]}
        row["comments"] = comments[label][:3]
        summary.append(row)

    ranked = sorted(
        [row for row in summary if row["total"] is not None],
        key=lambda row: row["total"],
        reverse=True,
    )
    report = {
        "mode": "llm_judge",
        "note": "模型评审，探索性；同源模型偏好，不能替代人类盲评，不进 α。",
        "title": title,
        "samples_per_order": SAMPLES,
        "orders": list(orders),
        "mapping": mapping,
        "summary": summary,
        "ranking": [row["label"] for row in ranked],
        "runs": runs,
    }

    print("# 留出稿 LLM 评审（探索性）")
    print()
    print(f"> {report['note']}")
    print(f"> 正序/逆序各 {SAMPLES} 次采样，取中位数。")
    print()
    print("| 稿 | R1 | R2 | R3 | R4 | R5 | 合计 |")
    print("|---|---:|---:|---:|---:|---:|---:|")
    for row in summary:
        print(
            "| {label} | {R1} | {R2} | {R3} | {R4} | {R5} | {total} |".format(**row)
        )
    print()
    print("排序（按合计）：" + " > ".join(report["ranking"]))
    print()
    for row in summary:
        if row["comments"]:
            print(f"- {row['label']}：{row['comments'][0]}")

    if args.json_out:
        args.json_out.write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print(f"\nJSON: {args.json_out}")


if __name__ == "__main__":
    main()
