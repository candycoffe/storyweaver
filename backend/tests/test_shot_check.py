"""分镜门禁：枚举校验、覆盖检查、锁定词、误报边界。"""

from __future__ import annotations

from app.llm.shot_options import (
    NEGATIVE_BASELINE,
    merge_negative,
    size_span,
    validate_slot,
)
from app.services.shot_check import check_shots

CHARS = {"c1": "林默"}
SCENES = {"s1": "旧书店"}
LOCKS = {
    "c1": [
        {
            "id": "LOCK-COAT",
            "label": "藏青大衣",
            "words": "navy wool overcoat",
            "controls": ["服装"],
        }
    ]
}

BLOCKS = {
    "aspect": "9:16 竖幅",
    "style": "35mm 胶片",
    "framing": "中近景，平视",
    "subject": "林默半身入画，navy wool overcoat",
    "expression": "下颌收紧",
    "environment": "前景书堆，中景柜台",
    "light": "侧光",
    "exclusions": ["文字", "水印"],
}


def _shot(index: int, node_id: str = "n1", **overrides) -> dict:
    shot = {
        "id": f"shot{index}",
        "node_id": node_id,
        "shot_type": "中近景" if index % 2 else "全景",
        "angle": "平视",
        "composition": "三分",
        "camera_motion": "固定",
        "focal_length": "35mm",
        "lighting": "侧光",
        "mood": "压抑",
        "beat": "action",
        "narration": f"第{index}镜旁白。",
        "character_ids": ["c1"],
        "scene_id": "s1",
        "start_state": "站在柜台后",
        "end_state": "抬头看门",
        "lock_ids": ["LOCK-COAT"],
        "positive_prompt": "9:16 竖幅，35mm 胶片，中近景平视，林默半身入画 navy wool overcoat。",
        "negative_prompt": "文字，水印，签名，logo，字幕，边框",
        "prompt_blocks": dict(BLOCKS),
    }
    shot.update(overrides)
    return shot


def _codes(report) -> set[str]:
    return {issue.code for issue in report.issues}


# ---------- 词表 ----------


def test_validate_slot_rejects_mixed_text() -> None:
    ok, reason = validate_slot("shot_type", "中近景偏特写")
    assert ok is False
    assert "不在枚举内" in reason
    assert "中近景" in reason


def test_validate_slot_accepts_enum_and_empty() -> None:
    assert validate_slot("shot_type", "中近景")[0] is True
    assert validate_slot("shot_type", "")[0] is True
    assert validate_slot("angle", None)[0] is True
    assert validate_slot("beat", "establish")[0] is True


def test_validate_slot_rejects_unknown_slot() -> None:
    ok, reason = validate_slot("no_such_slot", "x")
    assert ok is False
    assert "未知槽位" in reason


def test_size_span_counts_steps() -> None:
    assert size_span("全远景", "全景") is None  # 「全远景」不在枚举里
    assert size_span("大远景", "全景") == 2
    assert size_span("中景", "中景") == 0
    assert size_span("全景", "空镜") is None  # 空镜不占档位


def test_merge_negative_dedupes_and_keeps_order() -> None:
    merged = merge_negative(
        existing="文字, 额外词", prohibitions=["水印"], medium="写实"
    )
    assert merged[0] == NEGATIVE_BASELINE[0]
    assert merged.count("文字") == 1
    assert merged.count("水印") == 1
    assert "额外词" in merged
    assert "anime" in merged  # 写实媒介追加的互斥项


def test_merge_negative_is_deterministic() -> None:
    runs = [merge_negative(prohibitions=["甲", "乙"], medium="日漫") for _ in range(5)]
    assert all(run == runs[0] for run in runs)


# ---------- 覆盖 ----------


def test_e01_reports_every_uncovered_node() -> None:
    shots = [_shot(1, node_id="n1")]
    report = check_shots(
        shots=shots,
        path_node_ids=["n1", "n2", "n3"],
        characters=CHARS,
        scenes=SCENES,
        locks_by_item=LOCKS,
    )
    coverage = [i for i in report.issues if i.code == "E01_COVERAGE"]
    assert len(coverage) == 2
    assert {i.message for i in coverage} == {
        "路径第 2 个节点没有任何镜头",
        "路径第 3 个节点没有任何镜头",
    }


def test_e01_flags_empty_shot_list() -> None:
    report = check_shots(shots=[], path_node_ids=["n1"])
    assert "E01_COVERAGE" in _codes(report)
    assert report.ok is False


def test_e01_flags_node_outside_path() -> None:
    shots = [_shot(1, node_id="n9")]
    report = check_shots(
        shots=shots,
        path_node_ids=["n1"],
        characters=CHARS,
        scenes=SCENES,
        locks_by_item=LOCKS,
    )
    assert "E01_COVERAGE" in _codes(report)


# ---------- 引用与枚举 ----------


def test_e02_unknown_character_and_scene() -> None:
    shots = [_shot(1, character_ids=["c99"], scene_id="s99")]
    report = check_shots(
        shots=shots,
        path_node_ids=["n1"],
        characters=CHARS,
        scenes=SCENES,
        locks_by_item=LOCKS,
    )
    e02 = [i for i in report.issues if i.code == "E02_UNKNOWN_REF"]
    assert len(e02) == 2


def test_e02_still_fires_when_project_has_no_settings() -> None:
    """零设定 + 有引用 = 必脏。`{}` 不能当成「不校验」。"""
    shots = [_shot(1, character_ids=["c99"], scene_id="s99")]
    report = check_shots(
        shots=shots,
        path_node_ids=["n1"],
        characters={},
        scenes={},
        locks_by_item=LOCKS,
    )
    assert len([i for i in report.issues if i.code == "E02_UNKNOWN_REF"]) == 2


def test_e02_skipped_when_collections_not_provided() -> None:
    """不传集合表示「这次不校验引用」，不能凭空报警。"""
    shots = [_shot(1, character_ids=["c99"], scene_id="s99")]
    report = check_shots(shots=shots, path_node_ids=["n1"], locks_by_item=LOCKS)
    assert "E02_UNKNOWN_REF" not in _codes(report)


def test_e03_free_text_shot_type_is_blocked() -> None:
    shots = [_shot(1, shot_type="中近景偏特写")]
    report = check_shots(
        shots=shots,
        path_node_ids=["n1"],
        characters=CHARS,
        scenes=SCENES,
        locks_by_item=LOCKS,
    )
    e03 = [i for i in report.issues if i.code == "E03_ENUM"]
    assert len(e03) == 1
    assert e03[0].field == "shot_type"
    assert "中近景" in (e03[0].fix_hint or "")


# ---------- 状态与块 ----------


def test_e04_missing_end_state() -> None:
    shots = [_shot(1, end_state="")]
    report = check_shots(
        shots=shots,
        path_node_ids=["n1"],
        characters=CHARS,
        scenes=SCENES,
        locks_by_item=LOCKS,
    )
    assert "E04_STATE" in _codes(report)


def test_e04_legacy_downgrades_to_warning() -> None:
    shots = [_shot(1, end_state="")]
    report = check_shots(
        shots=shots,
        path_node_ids=["n1"],
        characters=CHARS,
        scenes=SCENES,
        locks_by_item=LOCKS,
        legacy=True,
    )
    assert report.ok is True
    assert "E04_STATE" in {i.code for i in report.warnings}


def test_e05_missing_block() -> None:
    blocks = {**BLOCKS, "light": ""}
    shots = [_shot(1, prompt_blocks=blocks)]
    report = check_shots(
        shots=shots,
        path_node_ids=["n1"],
        characters=CHARS,
        scenes=SCENES,
        locks_by_item=LOCKS,
    )
    e05 = [i for i in report.issues if i.code == "E05_BLOCKS"]
    assert len(e05) == 1
    assert "light" in e05[0].message


def test_e06_prompt_and_block_budget() -> None:
    shots = [
        _shot(1, positive_prompt="很" * 700),
        _shot(2, prompt_blocks={**BLOCKS, "subject": "很长" * 120}),
    ]
    report = check_shots(
        shots=shots,
        path_node_ids=["n1"],
        characters=CHARS,
        scenes=SCENES,
        locks_by_item=LOCKS,
    )
    e06 = [i for i in report.issues if i.code == "E06_LENGTH"]
    assert len(e06) >= 2


def test_w04_near_limit_is_only_warning() -> None:
    shots = [_shot(1, positive_prompt="很" * 560)]
    report = check_shots(
        shots=shots,
        path_node_ids=["n1"],
        characters=CHARS,
        scenes=SCENES,
        locks_by_item=LOCKS,
    )
    assert "W04_LONG" in _codes(report)
    assert "E06_LENGTH" not in _codes(report)


# ---------- 锁定词：必须按词检查 ----------


def test_e07_passes_when_words_present_verbatim() -> None:
    shots = [_shot(1)]
    report = check_shots(
        shots=shots,
        path_node_ids=["n1"],
        characters=CHARS,
        scenes=SCENES,
        locks_by_item=LOCKS,
    )
    assert "E07_LOCK" not in _codes(report)


def test_e07_blocks_when_only_lock_id_written() -> None:
    blocks = {**BLOCKS, "subject": "林默半身入画，见 LOCK-COAT"}
    shots = [_shot(1, prompt_blocks=blocks)]
    report = check_shots(
        shots=shots,
        path_node_ids=["n1"],
        characters=CHARS,
        scenes=SCENES,
        locks_by_item=LOCKS,
    )
    e07 = [i for i in report.issues if i.code == "E07_LOCK"]
    assert len(e07) == 1
    assert "navy wool overcoat" in e07[0].message


def test_e07_blocks_when_words_rewritten() -> None:
    blocks = {**BLOCKS, "subject": "林默半身入画，深蓝色呢大衣"}
    shots = [_shot(1, prompt_blocks=blocks)]
    report = check_shots(
        shots=shots,
        path_node_ids=["n1"],
        characters=CHARS,
        scenes=SCENES,
        locks_by_item=LOCKS,
    )
    assert "E07_LOCK" in _codes(report)


def test_e07_blocks_undefined_lock() -> None:
    shots = [_shot(1, lock_ids=["LOCK-NOT-EXIST"])]
    report = check_shots(
        shots=shots,
        path_node_ids=["n1"],
        characters=CHARS,
        scenes=SCENES,
        locks_by_item=LOCKS,
    )
    e07 = [i for i in report.issues if i.code == "E07_LOCK"]
    assert len(e07) == 1
    assert "未定义" in e07[0].message


# ---------- E08 误报边界：这是探针抓到的真实缺陷 ----------


def test_e08_does_not_fire_across_nodes() -> None:
    """跨节点四字段相同是导演手法（新场次用全景+平视重建），不能报错。"""
    shots = [
        _shot(1, node_id="n1", shot_type="全景", angle="平视"),
        _shot(2, node_id="n2", shot_type="全景", angle="平视"),
        _shot(3, node_id="n3", shot_type="全景", angle="平视"),
    ]
    report = check_shots(
        shots=shots,
        path_node_ids=["n1", "n2", "n3"],
        characters=CHARS,
        scenes=SCENES,
        locks_by_item=LOCKS,
    )
    assert "E08_SAME" not in _codes(report)


def test_e08_fires_within_same_node() -> None:
    quad = {"shot_type": "中景", "angle": "平视", "composition": "三分", "lighting": "侧光"}
    shots = [
        _shot(1, node_id="n1", **quad),
        _shot(2, node_id="n1", **quad),
    ]
    report = check_shots(
        shots=shots,
        path_node_ids=["n1"],
        characters=CHARS,
        scenes=SCENES,
        locks_by_item=LOCKS,
    )
    assert "E08_SAME" in _codes(report)


def test_clean_batch_has_no_errors() -> None:
    """完整合规数据必须零阻断——这是原设计最大的坑。"""
    shots = [
        _shot(1, node_id="n1", shot_type="全景"),
        _shot(2, node_id="n1", shot_type="中近景"),
        _shot(3, node_id="n2", shot_type="全景"),
    ]
    report = check_shots(
        shots=shots,
        path_node_ids=["n1", "n2"],
        characters=CHARS,
        scenes=SCENES,
        locks_by_item=LOCKS,
    )
    assert report.errors == [], [i.message for i in report.errors]


# ---------- 顺序与旁白 ----------


def test_e09_node_order_must_be_monotonic() -> None:
    shots = [
        _shot(1, node_id="n2"),
        _shot(2, node_id="n1"),
    ]
    report = check_shots(
        shots=shots,
        path_node_ids=["n1", "n2"],
        characters=CHARS,
        scenes=SCENES,
        locks_by_item=LOCKS,
    )
    assert "E09_ORDER" in _codes(report)


def test_e10_narration_required() -> None:
    shots = [_shot(1, narration="")]
    report = check_shots(
        shots=shots,
        path_node_ids=["n1"],
        characters=CHARS,
        scenes=SCENES,
        locks_by_item=LOCKS,
    )
    assert "E10_NARRATION" in _codes(report)


def test_e11_scene_lighting_consistency() -> None:
    shots = [
        _shot(1, scene_id="s1", lighting="侧光"),
        _shot(2, scene_id="s1", lighting="顺光"),
        _shot(3, scene_id="s1", lighting="逆光"),
    ]
    report = check_shots(
        shots=shots,
        path_node_ids=["n1"],
        characters=CHARS,
        scenes=SCENES,
        locks_by_item=LOCKS,
    )
    e11 = [i for i in report.issues if i.code == "E11_SCENE_LIGHT"]
    assert len(e11) == 1
    assert "3 种光线" in e11[0].message


def test_e11_two_lightings_allowed() -> None:
    shots = [
        _shot(1, scene_id="s1", lighting="侧光"),
        _shot(2, scene_id="s1", lighting="顺光"),
    ]
    report = check_shots(
        shots=shots,
        path_node_ids=["n1"],
        characters=CHARS,
        scenes=SCENES,
        locks_by_item=LOCKS,
    )
    assert "E11_SCENE_LIGHT" not in _codes(report)


# ---------- 警告 ----------


def test_w03_consecutive_insert_shots() -> None:
    shots = [
        _shot(1, shot_type="空镜"),
        _shot(2, shot_type="插入镜"),
    ]
    report = check_shots(
        shots=shots,
        path_node_ids=["n1"],
        characters=CHARS,
        scenes=SCENES,
        locks_by_item=LOCKS,
    )
    assert "W03_INSERT_CHAIN" in _codes(report)


def test_w05_missing_mood() -> None:
    shots = [_shot(1, mood="")]
    report = check_shots(
        shots=shots,
        path_node_ids=["n1"],
        characters=CHARS,
        scenes=SCENES,
        locks_by_item=LOCKS,
    )
    assert "W05_NO_MOOD" in _codes(report)


def test_w07_negative_missing_baseline() -> None:
    shots = [_shot(1, negative_prompt="只要好看")]
    report = check_shots(
        shots=shots,
        path_node_ids=["n1"],
        characters=CHARS,
        scenes=SCENES,
        locks_by_item=LOCKS,
    )
    assert "W07_NEGATIVE" in _codes(report)


def test_report_summary_counts_codes() -> None:
    shots = [_shot(1, mood="", narration="")]
    report = check_shots(
        shots=shots,
        path_node_ids=["n1"],
        characters=CHARS,
        scenes=SCENES,
        locks_by_item=LOCKS,
    )
    summary = report.summary()
    assert summary["errors"] >= 1
    assert summary["codes"]["W05_NO_MOOD"] == 1
    assert summary["ok"] is False