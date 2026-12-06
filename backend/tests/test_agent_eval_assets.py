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
    MIN_HARD_CROSS_SCOPE,
    MIN_NEGATIVE_CASES,
    MIN_SEARCH_CASES,
    MIN_STANDARD_CASES,
    REQUIRED_CASE_FAMILIES,
    REQUIRED_SEARCH_AREAS,
    validate_case_fixture_binding,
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
    standard = [
        item
        for item in searches
        if not item.get("hard") and not item.get("expected_empty")
    ]
    assert len(standard) >= MIN_STANDARD_CASES
    assert len(hard) >= MIN_HARD_CASES
    assert len(negatives) >= MIN_NEGATIVE_CASES
    # 负样本不能同时声明期望节点，否则断言自相矛盾。
    assert all(not item.get("expected_node") for item in negatives)


def test_hard_cases_are_not_all_self_scope() -> None:
    """跨节点难例下限：防止用「在哪章搜那章」把 Recall 做成构造性通过。"""
    searches = _read_jsonl("search_cases.jsonl")
    hard = [item for item in searches if item.get("hard")]
    cross = [
        item
        for item in hard
        if item.get("context_node") != item.get("expected_node")
    ]
    assert len(cross) >= MIN_HARD_CROSS_SCOPE


def test_eval_assets_cover_required_search_areas() -> None:
    searches = _read_jsonl("search_cases.jsonl")
    covered = {item.get("area") for item in searches}
    assert REQUIRED_SEARCH_AREAS <= covered


def test_validate_search_cases_rejects_self_scope_only_hard() -> None:
    """把所有跨节点难例改成自作用域，校验必须拒绝。"""
    cases = _read_jsonl("search_cases.jsonl")
    broken = []
    for item in cases:
        copied = dict(item)
        if copied.get("hard") and copied.get("context_node") != copied.get(
            "expected_node"
        ):
            copied["context_node"] = copied["expected_node"]
        broken.append(copied)
    try:
        validate_search_cases(broken)
    except ValueError as exc:
        assert "跨节点难例" in str(exc)
    else:  # pragma: no cover
        raise AssertionError("难例全在自作用域时校验应当失败")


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


# --- 任务案例与故事 fixture 的绑定 ------------------------------------------
#
# 这一组守的是一个真实发生过的事故：`cases.jsonl` 为「雾港钟楼」而写
# （铜铃/雨夜/来客/旧信），却拿去跑「向阳之诗」，六个关键词一个都不在
# 故事里，目标节点又被解析成「第十六章 长椅上的告别」。20 例里 7 例
# 以反问收场并被判通过——错配不报错，只安静地产出一个假成功率。


def _fixture_blob(name: str) -> str:
    data = json.loads((EVAL_DIR / name).read_text(encoding="utf-8"))
    return "\n".join(str(node.get("content") or "") for node in data["nodes"])


def test_each_case_set_declares_its_own_story() -> None:
    """两份案例文件各自声明 story，且与文件名对应。"""
    assert {item["story"] for item in _read_jsonl("cases.jsonl")} == {"protocol"}
    assert {item["story"] for item in _read_jsonl("cases_xiangyang.jsonl")} == {
        "xiangyang"
    }


def test_xiangyang_cases_match_xiangyang_fixture() -> None:
    """向阳案例集的每个锚点都必须真实出现在向阳之诗原文里。

    `ambiguity-01` 曾把锚点写成「白发」，原文实际是「白头」——这条断言
    就是当场把它抓出来的那道检查。
    """
    cases = _read_jsonl("cases_xiangyang.jsonl")
    validate_case_fixture_binding(
        cases,
        EVAL_DIR / "story_fixture_xiangyang.json",
        story_id="xiangyang",
    )


def test_protocol_cases_match_protocol_fixture() -> None:
    cases = _read_jsonl("cases.jsonl")
    validate_case_fixture_binding(
        cases,
        EVAL_DIR / "story_fixture.json",
        story_id="protocol",
    )


def test_binding_validation_rejects_wrong_story() -> None:
    """把雾港案例拿去跑向阳之诗，必须在开跑前失败。"""
    cases = _read_jsonl("cases.jsonl")
    try:
        validate_case_fixture_binding(
            cases,
            EVAL_DIR / "story_fixture_xiangyang.json",
            story_id="xiangyang",
        )
    except ValueError as exc:
        assert "story" in str(exc)
    else:  # pragma: no cover - 校验失效时才会走到
        raise AssertionError("案例与故事错配时校验应当失败")


def test_binding_validation_rejects_forged_story_field() -> None:
    """只改 story 字段而不改内容，锚点校验必须拦住。

    这是第二道防线：第一道（story 字段）是显式声明，容易被「复制文件改
    一个字段」绕过；锚点查证的是故事原文里的事实，改字段改不掉它。
    """
    cases = [dict(item) for item in _read_jsonl("cases.jsonl")]
    for item in cases:
        item["story"] = "xiangyang"
    try:
        validate_case_fixture_binding(
            cases,
            EVAL_DIR / "story_fixture_xiangyang.json",
            story_id="xiangyang",
        )
    except ValueError as exc:
        assert "锚点" in str(exc)
    else:  # pragma: no cover
        raise AssertionError("伪造 story 字段时锚点校验应当失败")


def test_xiangyang_case_anchors_exist_in_fixture() -> None:
    """锚点必须逐字出现在原文里，否则就是案例写错了故事细节。"""
    blob = _fixture_blob("story_fixture_xiangyang.json")
    missing = [
        f"{item['id']}:{anchor}"
        for item in _read_jsonl("cases_xiangyang.jsonl")
        for anchor in item.get("anchors") or []
        if anchor not in blob
    ]
    assert not missing, f"锚点在向阳之诗原文里找不到：{missing}"


# --- 检索案例与故事 fixture 的绑定 ------------------------------------------


def test_xiangyang_search_cases_meet_plan_coverage() -> None:
    """向阳长篇检索集同样要过方案 §9.2 的数量与覆盖度下限。

    此前只有 protocol 集被 `validate_search_cases` 把关：向阳集被改坏、
    或难例被顺手删掉，也不会有任何测试失败——而方案 §7 的长篇门槛恰恰
    只靠这份集子撑着。
    """
    searches = _read_jsonl("search_cases_xiangyang.jsonl")
    validate_search_cases(searches)
    assert len({item["id"] for item in searches}) == len(searches)


def _fixture_node_ids(name: str) -> set[str]:
    data = json.loads((EVAL_DIR / name).read_text(encoding="utf-8"))
    return {node["id"] for node in data["nodes"]}


def test_search_cases_reference_nodes_in_their_own_fixture() -> None:
    """检索案例的 context_node / expected_node 必须存在于它自己的故事里。

    任务案例早就有一道「锚点必须在原文里」的绑定校验（见本文件上半部分
    注释里那次错配事故）；检索案例一直没有，于是把雾港的 `node-29` 拿去
    跑向阳之诗，只会在评测时安静地记成一条 `context_missing`，报告照样
    是「门槛通过」。
    """
    pairs = [
        ("search_cases.jsonl", "story_fixture.json"),
        ("search_cases_xiangyang.jsonl", "story_fixture_xiangyang.json"),
    ]
    for cases_name, fixture_name in pairs:
        node_ids = _fixture_node_ids(fixture_name)
        missing = [
            f"{item['id']}:{key}={item[key]}"
            for item in _read_jsonl(cases_name)
            for key in ("context_node", "expected_node")
            if item.get(key) and item[key] not in node_ids
        ]
        assert not missing, f"{cases_name} 引用了不存在的节点：{missing}"


def test_historical_search_cases_have_revisions() -> None:
    """声明 `historical_revision` 的案例，其目标节点必须真的有历史版本。

    否则这条用例期望的来源类型永远拿不到，Recall 会被算成漏召回——
    看起来像检索退化，实际是资产写错了。
    """
    pairs = [
        ("search_cases.jsonl", "story_fixture.json"),
        ("search_cases_xiangyang.jsonl", "story_fixture_xiangyang.json"),
    ]
    for cases_name, fixture_name in pairs:
        data = json.loads((EVAL_DIR / fixture_name).read_text(encoding="utf-8"))
        revision_nodes = {item["node_id"] for item in data["revisions"]}
        broken = [
            f"{item['id']}->{item['expected_node']}"
            for item in _read_jsonl(cases_name)
            if item.get("expected_source_kind") == "historical_revision"
            and item.get("expected_node") not in revision_nodes
        ]
        assert not broken, f"{cases_name} 期望历史版本却没有 revision：{broken}"