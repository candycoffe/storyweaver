"""篇幅自适应：目标从前文的中位数算，不再是固定字数。

背景（盲评暴露）：三份稿被要求写 1000–1800 字，而作者前 3 章是 430/752/647
字——模型服从命令只能注水。这里把「配额」换成「前文体量 × 倍率 + 停手规则」。
"""

from __future__ import annotations

import json

from app.llm.context import build_content_prompt
from app.llm.length_target import chapter_baseline, target_range
from app.models import Node, Project

STYLE = {
    "presets": ["白描"],
    "custom_presets": [],
    "style": {
        "primary": "白描",
        "narrative_voice": "第三人称限知",
        "syntax": "短句",
        "diction": "日常物件",
        "dialogue": "少量",
        "paragraph": "一段一件事",
        "prohibitions": "形容词堆叠",
        "granularity": "scene",
    },
    "sample": None,
}


def test_baseline_is_median_of_last_five() -> None:
    texts = ["一" * n for n in (100, 200, 300, 400, 500, 900)]
    # 只看最近 5 章：200/300/400/500/900 -> 中位数 400
    assert chapter_baseline(texts) == 400


def test_baseline_ignores_empty_chapters() -> None:
    assert chapter_baseline(["", "   ", "一" * 100]) == 100
    assert chapter_baseline([]) is None


def test_scene_target_follows_baseline() -> None:
    low, high = target_range(granularity="scene", baseline=666)
    assert (low, high) == (533, 799)


def test_summary_and_mixed_ratios() -> None:
    assert target_range(granularity="summary", baseline=666) == (333, 466)
    assert target_range(granularity="mixed", baseline=666) == (466, 666)


def test_short_baseline_hits_floor() -> None:
    low, high = target_range(granularity="scene", baseline=200)
    assert low == 250
    assert low <= high <= 400


def test_no_baseline_falls_back_to_old_defaults() -> None:
    assert target_range(granularity="scene", baseline=None) == (1000, 1800)
    assert target_range(granularity="summary", baseline=None) == (400, 700)
    assert target_range(granularity="mixed", baseline=None) == (800, 1400)


def test_fixed_mode_uses_target_chars() -> None:
    assert target_range(
        granularity="scene", length_mode="fixed", fixed_chars=900, baseline=666
    ) == (810, 990)


def _project() -> Project:
    return Project(
        id="p",
        title="篇幅",
        writing_style_json=json.dumps(STYLE, ensure_ascii=False),
    )


def _node() -> Node:
    return Node(
        id="n",
        project_id="p",
        title="第一章",
        summary="摘要",
        content="",
    )


def _user(mode: str = "generate", **kwargs) -> str:
    node = _node()
    _, user = build_content_prompt(
        project=_project(),
        node=node,
        active_path=[node],
        mode=mode,
        **kwargs,
    )
    return user


def test_prompt_uses_adaptive_range_and_stop_rule() -> None:
    user = _user(granularity="scene", length_hint=(533, 799))
    assert "目标约 533–799 字（与前几章体量相当）" in user
    assert "写不到目标不要注水" in user
    # 固定字数必须消失，不能和自适应区间同时出现。
    assert "1000–1800" not in user


def test_prompt_without_hint_keeps_reference_defaults() -> None:
    # 直接调用（没有前文时）行为与旧版一致，只是多了一句停手规则。
    user = _user(granularity="scene")
    assert "目标 1000–1800 字" in user
    assert "写不到目标不要注水" in user


def test_polish_has_no_length_target() -> None:
    user = _user(mode="polish", granularity="scene", length_hint=(533, 799))
    assert "【篇幅】" not in user
