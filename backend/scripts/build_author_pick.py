"""作者盲选材料（替代方案 C）。

不需要第三个人：把作者原文与三份 AI 稿匿名混排，作者自己回答两个问题。
它不是统计意义上的盲评（n=1，且作者可能认出自己的稿），但它测的是
「可接受度」——作者愿意保留哪一份，比任何 rubric 分数都直接。

产出（backend/tests/eval/作者盲选/）：
    README.md      使用说明
    稿件包.md      4 份匿名稿
    填写表.csv     两个问题 + 一句理由
    _答案键.json   编号 → 来源，不随包发出
"""

from __future__ import annotations

import csv
import json
import random
from pathlib import Path

EVAL_DIR = Path(__file__).resolve().parents[1] / "tests" / "eval"
OUT_DIR = EVAL_DIR / "作者盲选"
LABELS = ("H", "C1b", "C2b", "C3b")


def load() -> dict[str, str]:
    answer = json.loads((EVAL_DIR / "holdout_answer.json").read_text(encoding="utf-8"))
    drafts: dict[str, str] = {"H": answer["content"]}
    for label in LABELS[1:]:
        path = EVAL_DIR / "holdout_drafts" / f"{label}.json"
        drafts[label] = json.loads(path.read_text(encoding="utf-8"))["content"]
    return drafts


def main() -> None:
    drafts = load()
    rng = random.SystemRandom()
    used: set[str] = set()
    mapping: dict[str, str] = {}
    for label in LABELS:
        while True:
            code = f"稿-{rng.randint(100, 999)}"
            if code not in used:
                used.add(code)
                mapping[code] = label
                break

    OUT_DIR.mkdir(parents=True, exist_ok=True)

    readme = """# 作者盲选

4 份稿是同一章（第十五章）的不同写法，编号与顺序无含义。
其中一份是你自己写的，另外三份是 AI 写的。

不要先看 _答案键.json——先读完稿再回答，答案才有意义。

## 怎么填

打开 填写表.csv（Excel 或文本编辑器都行），只填两列：

1. 最想保留哪一份：如果只能留一份进正文，你留哪一份。
2. 最像你写的：哪一份最像出自你自己的手。

第三列「理由」可选，一句话即可。

填完把文件名改成带日期的版本保存，再来看答案键。

> 说明：这是 n=1 的作者自评，不是统计意义上的盲评，不能替代 3 人独立评分。
> 它只回答一个问题：AI 稿有没有达到「作者愿意保留」的门槛。
"""
    (OUT_DIR / "README.md").write_text(readme, encoding="utf-8")

    lines = ["# 稿件包", "", "同一部小说的第十五章，共 4 份不同写法。", ""]
    for code, label in mapping.items():
        lines += ["---", "", f"## {code}", "", drafts[label].strip(), ""]
    (OUT_DIR / "稿件包.md").write_text("\n".join(lines), encoding="utf-8")

    with (OUT_DIR / "填写表.csv").open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["最想保留哪一份", "最像你写的", "理由"])
        writer.writerow(["", "", ""])

    (OUT_DIR / "_答案键.json").write_text(
        json.dumps(mapping, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(f"已生成：{OUT_DIR}")
    print("编号已写入 _答案键.json（不要随材料发出）")


if __name__ == "__main__":
    main()
