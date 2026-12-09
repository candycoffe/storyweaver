"""词法向量基线：锁住评测脚本的口径与主要结论。

断言刻意留松：语料或案例一改，这里要失败并提醒复跑报告，而不是悄悄漂移。
"""

from __future__ import annotations

from scripts.eval_lexical_baseline import (
    LexicalIndex,
    evaluate,
    load_cases,
    load_documents,
    summarize,
    threshold_row,
)


def test_lexical_baseline_keeps_its_conclusions() -> None:
    results = evaluate(LexicalIndex(load_documents()), load_cases(), 5)
    summary = summarize(results)

    assert summary["standard"]["recall"] == 1.0
    assert summary["hard"]["recall"] >= 0.9
    # 关键事实：不设阈值时向量检索永远会给答案，负例正确率为 0。
    assert threshold_row(results, 0.0)["negative_pass"] == 0.0
    # 抬高阈值能压负例，但召回会崩——这正是报告里「不可用」的那条曲线。
    assert threshold_row(results, 0.1)["negative_pass"] >= 0.8
    assert threshold_row(results, 0.1)["standard_recall"] < 0.5
    assert summary["critical_misses"] == 2
