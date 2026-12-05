"""阶段 0 评测资产完整性。

资产校验刻意不用「精确条数」：条数会随用例增补而变，真正该守住的是
覆盖度与难例/负样本的存在性。
"""

from __future__ import annotations

import json
from pathlib import Path

from scripts.eval_agent_cases import (
    MIN_CASES,
    MIN_HARD_CASES,
    MIN_NEGATIVE_CASES,
    MIN_SEARCH_CASES,
    REQUIRED_CASE_FAMILIES,
    validate_cases,
    validate_search_cases,
)


EVAL_DIR = Path(__file__).resolve().parent / "eval"


def _read_jsonl(name: str) -> list[dict]:
    path = EVAL_DIR / name
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def test_eval_assets_have_expected_coverage() -> None:
    cases = _read_jsonl("cases.jsonl")
    searches = _read_jsonl("search_cases.jsonl")
    assert len(cases) >= MIN_CASES
    assert len(searches) >= MIN_SEARCH_CASES
    assert len({item["id"] for item in cases}) == len(cases)
    assert len({item["id"] for item in searches}) == len(searches)
    assert any("branch" in item["id"] for item in cases)
    assert any(item.get("area") == "two-char" for item in searches)
    assert any(item.get("area") == "old-version" for item in searches)
    assert sum(bool(item.get("critical")) for item in searches) >= 10


def test_eval_assets_cover_required_families() -> None:
    cases = _read_jsonl("cases.jsonl")
    covered = {item["family"] for item in cases}
    assert REQUIRED_CASE_FAMILIES <= covered


def test_eval_assets_include_hard_and_negative_cases() -> None:
    """难例与负样本是 Recall@5 不注水的下限保证。"""
    searches = _read_jsonl("search_cases.jsonl")
    hard = [item for item in searches if item.get("hard")]
    negatives = [item for item in searches if item.get("expected_empty")]
    assert len(hard) >= MIN_HARD_CASES
    assert len(negatives) >= MIN_NEGATIVE_CASES
    # 负样本不能同时声明期望节点，否则断言自相矛盾。
    assert all(not item.get("expected_node") for item in negatives)


def test_validate_cases_rejects_missing_family() -> None:
    cases = _read_jsonl("cases.jsonl")
    dropped = [dict(item) for item in cases]
    # 把 cancellation 并入 continue，覆盖度断言必须报错。
    for item in dropped:
        if item["family"] == "cancellation":
            item["family"] = "continue"
    try:
        validate_cases(dropped)
    except ValueError as exc:
        assert "覆盖场景" in str(exc)
    else:  # pragma: no cover - 覆盖度校验失效时才会走到
        raise AssertionError("缺少 family 时校验应当失败")


def test_validate_search_cases_rejects_negative_with_expected_node() -> None:
    cases = _read_jsonl("search_cases.jsonl")
    broken = [dict(item) for item in cases]
    for item in broken:
        if item.get("expected_empty"):
            item["expected_node"] = "node-01"
            break
    try:
        validate_search_cases(broken)
    except ValueError as exc:
        assert "负样本" in str(exc)
    else:  # pragma: no cover
        raise AssertionError("负样本声明 expected_node 时校验应当失败")