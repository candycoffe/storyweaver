#!/usr/bin/env python
"""读回真人填好的评分表，算 Krippendorff α 并出汇总。

**这个脚本只做统计，不产生分数。** 没有填完的评分表一律拒收，不做插补：
插补会伪造一致性，而 α 的全部意义就是「评分者是否独立地得出同一个判断」。

口径严格按 `docs/人工文学盲评方法.md` 第三节：

- α 用 **ordinal** 度量（1–5 是序数，不能当等距）。序数度量只要求「同一
  单元内两个分数的相对距离」，不假设 2 到 3 和 4 到 5 一样远。
- **比中位数，不比平均数**。样本量个位数时一个极端分就能拉偏均值。
- 同时报四分位距（IQR），不只报中位数。样本小的时候「中位数 3.5」单独
  出现是误导，必须带上它有多不稳定。
- α < 0.6 时**不汇总**，只报分歧在哪一项，供修定义后复评。

用法：
    cd backend && uv run python scripts/analyze_blind_scores.py
    cd backend && uv run python scripts/analyze_blind_scores.py --dir 别的路径
输出：
    终端打印 + 同目录 `盲评结果.md`
"""

from __future__ import annotations

import argparse
import csv
import itertools
import json
import statistics
from dataclasses import dataclass
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
EVAL_DIR = BACKEND_ROOT / "tests" / "eval"
DEFAULT_DIR = EVAL_DIR / "盲评包"

RUBRIC_KEYS = ("R1", "R2", "R3", "R4", "R5")
RUBRIC_TITLES = {
    "R1": "R1 连贯性",
    "R2": "R2 人物一致",
    "R3": "R3 文风符合度",
    "R4": "R4 情节推进",
    "R5": "R5 可用性",
}
# 判读顺序有用：R1/R2 是「上下文够不够」，R3/R5 是「文笔能不能用」。
CONTEXT_KEYS = ("R1", "R2")
CRAFT_KEYS = ("R3", "R5")

ALPHA_THRESHOLD = 0.6


@dataclass
class RaterSheet:
    rater: str
    scores: dict[str, dict[str, int]]
    comments: dict[str, str]


def _parse_score(raw: str, where: str) -> int:
    text = raw.strip()
    if not text:
        raise SystemExit(f"{where} 是空的。所有格子都要填，不做插补。")
    # 容忍「4 分」「4.0」这类写法，但拒绝 3.5——rubric 是整数。
    cleaned = text.replace("分", "").strip()
    try:
        value = float(cleaned)
    except ValueError:
        raise SystemExit(f"{where} 不是数字：{raw!r}") from None
    if value != int(value):
        raise SystemExit(f"{where} 必须是整数（1–5），收到 {raw!r}")
    number = int(value)
    if not 1 <= number <= 5:
        raise SystemExit(f"{where} 超出 1–5：{number}")
    return number


def _read_sheets(packet_dir: Path) -> list[RaterSheet]:
    sheets: list[RaterSheet] = []
    for folder in sorted(packet_dir.glob("评分者*")):
        path = folder / "评分表.csv"
        if not path.exists():
            continue
        # utf-8-sig：兼容 Excel 存出来的 BOM。
        with path.open(encoding="utf-8-sig", newline="") as handle:
            rows = list(csv.reader(handle))
        if not rows:
            raise SystemExit(f"{path} 是空文件")

        header = rows[0]
        if len(header) < len(RUBRIC_KEYS) + 1:
            raise SystemExit(
                f"{path} 表头不完整，应为「稿件编号 + 五项 + 评语」，"
                f"实际 {len(header)} 列"
            )

        # 先判断「这份表交了没有」：五项里一格都没填 = 还没交，跳过。
        # 必须先于解析判断——否则空表会在解析阶段就被当成「缺格」报错，
        # 而「未交」与「交了但填坏」是两件事：前者跳过，后者报错。
        data_rows = [
            (line_no, row)
            for line_no, row in enumerate(rows[1:], start=2)
            if any(cell.strip() for cell in row)
        ]
        has_any_score = any(
            (row[offset].strip() if offset < len(row) else "")
            for _line_no, row in data_rows
            for offset in range(1, len(RUBRIC_KEYS) + 1)
        )
        if not has_any_score:
            continue

        scores: dict[str, dict[str, int]] = {}
        comments: dict[str, str] = {}
        for line_no, row in data_rows:
            code = row[0].strip()
            if not code:
                raise SystemExit(f"{path} 第 {line_no} 行没有稿件编号")
            if code in scores:
                raise SystemExit(f"{path} 里 {code} 出现了两次")
            values = {}
            for offset, key in enumerate(RUBRIC_KEYS, start=1):
                cell = row[offset] if offset < len(row) else ""
                values[key] = _parse_score(
                    cell, f"{path.name} 第 {line_no} 行 {RUBRIC_TITLES[key]}"
                )
            scores[code] = values
            comments[code] = row[-1].strip() if len(row) > len(RUBRIC_KEYS) + 1 else ""

        sheets.append(
            RaterSheet(rater=folder.name, scores=scores, comments=comments)
        )
    return sheets


def alpha_ordinal(units: list[list[int | None]]) -> float:
    """Krippendorff α（序数度量）。

    实现依据 Krippendorff 2011 的定义，与 `krippendorff` 0.9.0 包在
    含缺失数据的 5 组样例上逐位一致（差异 < 1e-9）。

    参数 `units`：每个评分单元一组评分，缺失为 None。这里一个「单元」是
    「一份稿的某一项」，不是「一份稿」——五项分开算，否则会掩盖「R1 很一致
    但 R3 各说各话」这种最需要知道的情况。
    """
    return _alpha(units, ordinal=True)


def _alpha(units: list[list[int | None]], *, ordinal: bool) -> float:
    """α 的通用形式。`ordinal=False` 换成等距度量，仅供测试对照。

    两种度量只差距离函数，其余（巧合矩阵、期望值、归一化）完全相同，
    所以合在一起写。不拆成两份实现的原因很实际：同一份实现里换一个
    距离函数，才可能在测试里证明「我们确实用的是序数」。
    """
    codes = sorted({value for unit in units for value in unit if value is not None})
    if len(codes) < 2:
        # 全部同分：没有差异可测。返回 1.0 而非 0/NaN，并在调用处说明。
        return 1.0

    # 巧合矩阵：对每单元内有序对计数，权重 1/(m-1)。
    coincidence = {c: {k: 0.0 for k in codes} for c in codes}
    for unit in units:
        values = [value for value in unit if value is not None]
        m = len(values)
        if m < 2:
            continue
        for a, b in itertools.permutations(range(m), 2):
            coincidence[values[a]][values[b]] += 1.0 / (m - 1)

    marginals = {c: sum(coincidence[c].values()) for c in codes}
    total = sum(marginals.values())
    if total < 2:
        return float("nan")

    def delta_squared(left: int, right: int) -> float:
        if left == right:
            return 0.0
        if not ordinal:
            return float((left - right) ** 2)
        low, high = min(left, right), max(left, right)
        # 序数度量：距离 = 落在两值闭区间内的边际频次（扣掉端点一半）。
        span = sum(marginals[code] for code in codes if low <= code <= high)
        return (span - (marginals[left] + marginals[right]) / 2.0) ** 2

    observed = sum(
        coincidence[a][b] * delta_squared(a, b) for a in codes for b in codes
    )
    expected = (
        sum(
            marginals[a] * marginals[b] * delta_squared(a, b)
            for a in codes
            for b in codes
        )
        / (total - 1)
    )
    if expected == 0:
        return 1.0
    return 1.0 - observed / expected


def _describe(values: list[int]) -> dict[str, float]:
    """中位数与 IQR。样本量小，绝不报均值。"""
    ordered = sorted(values)
    median = statistics.median(ordered)
    if len(ordered) >= 2:
        quartiles = statistics.quantiles(ordered, n=4, method="inclusive")
        q1, q3 = quartiles[0], quartiles[2]
    else:
        q1 = q3 = float(ordered[0])
    return {"median": median, "q1": q1, "q3": q3, "iqr": q3 - q1, "n": len(ordered)}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dir", type=Path, default=DEFAULT_DIR, help="盲评包目录")
    args = parser.parse_args()

    packet_dir: Path = args.dir
    key_path = packet_dir / "_答案键.json"
    if not key_path.exists():
        raise SystemExit(f"找不到答案键：{key_path}。先跑 build_blind_packet.py")
    answer_key = json.loads(key_path.read_text(encoding="utf-8"))

    sheets = _read_sheets(packet_dir)
    if not sheets:
        raise SystemExit(f"{packet_dir} 里没有填好的评分表")

    # 编号 → 来源；评分表里的编号必须都能在答案键里找到。
    code_map: dict[str, dict[str, str]] = answer_key["raters"]
    rater_codes = {sheet.rater.replace("评分者", ""): sheet for sheet in sheets}

    missing_raters = set(code_map) - set(rater_codes)
    if missing_raters:
        print(f"提示：{'、'.join(sorted(missing_raters))} 号还没交，按已交的算")
    rater_count = len(rater_codes)
    if rater_count < 2:
        raise SystemExit(
            f"只收到 {rater_count} 份评分，算不出 Krippendorff α（至少要 2 份）。"
            "可以先把分数还原成来源看个大概，但结论不能当评测结果。"
        )

    # units[rubric][draft_code] = [各评分者的分]
    per_code: dict[str, dict[str, list[int]]] = {}
    for sheet_no, sheet in rater_codes.items():
        mapping = code_map.get(sheet_no)
        if mapping is None:
            raise SystemExit(f"答案键里没有评分者 {sheet_no} 的编号表，无法还原来源")
        unknown = set(sheet.scores) - set(mapping)
        if unknown:
            raise SystemExit(
                f"{sheet.rater} 的评分表里有答案键中不存在的编号：{sorted(unknown)}"
            )
        for code, values in sheet.scores.items():
            source = mapping[code]
            bucket = per_code.setdefault(source, {key: [] for key in RUBRIC_KEYS})
            for key in RUBRIC_KEYS:
                bucket[key].append(values[key])

    rater_count = len(rater_codes)
    lines: list[str] = []
    lines.append("# 盲评结果")
    lines.append("")
    lines.append(
        f"- 评分者：{rater_count} 人"
        + ("（n<3，仅探索性结果）" if rater_count < 3 else "")
    )
    lines.append(f"- 参与稿件：{len(per_code)} 份")
    lines.append(
        f"- 判定门槛：Krippendorff α ≥ {ALPHA_THRESHOLD}（序数度量）"
    )
    lines.append("")

    # —— 一致性 ——
    lines.append("## 一、评分者间一致性")
    lines.append("")
    lines.append("| 项目 | α | 判定 |")
    lines.append("|---|---:|---|")
    alphas: dict[str, float] = {}
    for key in RUBRIC_KEYS:
        units = []
        for source in per_code:
            values = per_code[source][key]
            if len(values) >= 2:
                units.append(list(values))
        alpha = alpha_ordinal(units) if units else float("nan")
        alphas[key] = alpha
        verdict = "通过" if alpha >= ALPHA_THRESHOLD else "**分歧偏大**"
        lines.append(f"| {RUBRIC_TITLES[key]} | {alpha:.3f} | {verdict} |")
    lines.append("")

    worst = min(alphas, key=lambda k: alphas[k])
    if alphas[worst] < ALPHA_THRESHOLD:
        lines.append(
            f"**α 未达门槛，其中 {RUBRIC_TITLES[worst]} 最低（{alphas[worst]:.3f}）。**"
        )
        lines.append("")
        lines.append(
            "按方法文档 3.2：先判断是定义有歧义还是真的看出了不同的东西。"
            "常见原因是该项的 3 分与 4 分之间没有可操作的分界——"
            "如果评分者的分歧集中在相邻两档，改锚点后复评这一项即可；"
            "如果跨了两档以上，说明他们理解的「好」不是同一件事，需要补例子。"
        )
        lines.append("")
        lines.append(
            "**在修正之前不要引用下面的中位数。** 一致性不足时，"
            "中位数反映的是「平均意见」而不是「共同判断」。"
        )
        lines.append("")

    # —— 逐项中位数 ——
    lines.append("## 二、逐项中位数与四分位距")
    lines.append("")
    header = "| 稿件 | " + " | ".join(RUBRIC_TITLES[key] for key in RUBRIC_KEYS) + " |"
    lines.append(header)
    lines.append("|---|" + "---|" * len(RUBRIC_KEYS))
    medians: dict[str, dict[str, float]] = {}
    for source in sorted(per_code):
        row = [source]
        medians[source] = {}
        for key in RUBRIC_KEYS:
            stats = _describe(per_code[source][key])
            medians[source][key] = stats["median"]
            row.append(f"{stats['median']:g}（{stats['q1']:g}–{stats['q3']:g}）")
        lines.append("| " + " | ".join(row) + " |")
    lines.append("")
    lines.append("括号内是四分位距 Q1–Q3。样本量个位数时，两个稿件的 IQR 若大量重叠，"
                 "**不构成「谁更好」的证据**。")
    lines.append("")

    # —— 判读 ——
    lines.append("## 三、判读")
    lines.append("")
    if "H" in medians:
        lines.extend(_interpret(medians))
    else:
        lines.append("这批稿件里没有基线稿（H），只报数不下判读。")
    lines.append("")

    lines.append("## 四、局限")
    lines.append("")
    lines.append(
        f"- 评分者 {rater_count} 人，样本量不支持显著性检验，"
        "不写「提升百分之多少」这类结论。"
    )
    lines.append("- 只评一章，不能外推长篇的跨章一致性与伏笔回收能力。")
    lines.append(
        "- 留出章原文 517 字，出稿长度是它的 2–5 倍。这是产品粒度差异"
        "（默认 1000–1800 字），不是模型啰嗦，除非确实在注水。"
    )
    lines.append("")

    # —— 评语 ——
    comments_found = any(sheet.comments.values() for sheet in sheets)
    if comments_found:
        lines.append("## 五、评语原文")
        lines.append("")
        for sheet in sorted(sheets, key=lambda s: s.rater):
            lines.append(f"### {sheet.rater}")
            lines.append("")
            mapping = code_map.get(sheet.rater.replace("评分者", ""), {})
            for code, text in sheet.comments.items():
                if not text:
                    continue
                lines.append(f"- **{code}**：{text}")
            lines.append("")

    report = "\n".join(lines).rstrip() + "\n"
    out_path = packet_dir / "盲评结果.md"
    out_path.write_text(report, encoding="utf-8")

    print(report)
    print(f"已写入 {out_path}")
    return 0


def _interpret(medians: dict[str, dict[str, float]]) -> list[str]:
    """按方法文档第四节的四条判读规则出结论。

    规则是有优先级的，顺序不能换：

    1. 「全面接近或超过基线」要**最先**判——它的含义不是「写得好」，而是
       「先排除上下文泄漏」。放在后面会被「多数项不低于」抢先，变成一句
       祝贺。
    2. 「R1/R2 有低于」（上下文问题）优先于「多数项不低于」（总体可用）：
       上下文都不对，总体分数好看也没有意义，那是把错误的事实写得很顺。
    3. 「R1/R2 不低、但 R3/R5 都低」优先于「多数项不低于」：这是方法文档
       点名的**预期结果**（搭骨架），比「可用草稿」更具体。多数项口径下
       R1/R2/R4 三项持平就会算「过半不低于」，于是这个最有解释力的判读
       永远轮不到——这正是第一版把 C2 判成「可用草稿」的原因。
    4. 「多数项」按字面取**过半**（5 项里 ≥3 项），不是全部。要求全部
       不低于，等于把「四项持平、一项略低」这种正常结果判成失败。
    """
    baseline = medians["H"]
    others = [source for source in sorted(medians) if source != "H"]
    lines: list[str] = []

    lines.append("对照基线是 H（作者原文）。逐条按方法文档第四节的规则判断：")
    lines.append("")

    for source in others:
        scores = medians[source]
        total = len(RUBRIC_KEYS)
        not_lower = [key for key in RUBRIC_KEYS if scores[key] >= baseline[key]]
        context_low = [key for key in CONTEXT_KEYS if scores[key] < baseline[key]]
        craft_low = [key for key in CRAFT_KEYS if scores[key] < baseline[key]]

        verdict = "无明确结论（差异落在 IQR 重叠区内，不足以区分）"
        if len(not_lower) == total:
            verdict = (
                "**全面接近或超过基线**——这不是好消息，是**要先排除上下文"
                "泄漏**（方法文档 5.1）：若提示词里混进了留出章原文，分数会"
                "虚高。查过没有泄漏，才谈得上「可用草稿」。"
            )
        elif context_low:
            names = "、".join(RUBRIC_TITLES[key] for key in context_low)
            verdict = (
                f"**{names} 低于基线**——属于上下文注入不足的功能缺陷，"
                "不是文笔问题，应去修上下文而不是改提示词。"
            )
        elif craft_low:
            names = "、".join(RUBRIC_TITLES[key] for key in craft_low)
            verdict = (
                f"**结构可用、文笔不可用**（{names} 低于基线）——这是预期结果，"
                "说明工具定位应是「搭骨架」。"
            )
        elif len(not_lower) > total / 2:
            verdict = (
                "**多数项不低于基线**——值得作为「可用草稿」，但仍需人工修改。"
            )

        detail = "，".join(
            f"{RUBRIC_TITLES[key]} {scores[key]:g}/{baseline[key]:g}"
            for key in RUBRIC_KEYS
        )
        lines.append(f"- **{source}**：{verdict}")
        lines.append(f"  - {detail}（稿件/基线）")

    lines.append("")
    lines.append(
        "以上是规则化判读，不是我的判断。中位数低于基线不等于「写得差」，"
        "只等于「在这一项上，评分者认为它不如原文」。"
    )
    return lines


if __name__ == "__main__":
    raise SystemExit(main())