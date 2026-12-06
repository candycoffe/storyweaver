"""C3 补：语义体检的前文对照与新规则（v1.21.0）。

首轮盲评的评语里有三类问题此前不在检查范围：
- 「什么是拼错的一只手」→ 指代不清；
- 「帆船怎么时大时小」→ 前后自相矛盾；
- 「积木变成是孩子拼的」→ 与前文原文冲突（此前只对照台账摘要）。
"""

from __future__ import annotations

import json

from app.services.semantic_audit import (
    SEMANTIC_RULES,
    build_semantic_prompt,
    normalize_semantic,
)
from app.models import Node, Project


def _project() -> Project:
    return Project(id="p", title="体检")


def _node() -> Node:
    return Node(
        id="n",
        project_id="p",
        title="第十五章",
        summary="她一个人上到二楼",
        core=None,
        content="",
    )


def _prior(title: str, content: str) -> Node:
    return Node(
        id=title,
        project_id="p",
        title=title,
        summary="",
        content=content,
    )


def test_prompt_contains_earlier_chapters() -> None:
    node = _node()
    prior = [
        _prior("第八章 积木帆船", "积木被组成了帆船的样子。是个非常大的船。"),
        _prior("第十三章 修复", "她在地下仓库醒来。"),
    ]
    system, user = build_semantic_prompt(
        project=_project(),
        node=node,
        text="她把积木拼起来。",
        facts=[],
        relations=[],
        events=[],
        active_path=[*prior, node],
    )
    assert "【前文原文摘录｜只对照，不要重写】" in user
    assert "第八章 积木帆船" in user
    assert "积木被组成了帆船的样子" in user
    assert "semantic.unclear_reference" in user
    assert "semantic.self_contradiction" in user


def test_prompt_without_path_has_no_earlier_section() -> None:
    _system, user = build_semantic_prompt(
        project=_project(),
        node=_node(),
        text="正文",
        facts=[],
        relations=[],
        events=[],
    )
    assert "【前文原文摘录" in user
    assert "（无）" in user


def test_new_rules_are_accepted() -> None:
    parsed = {
        "findings": [
            {
                "rule_id": "semantic.unclear_reference",
                "severity": "WARN",
                "excerpt": "拼错的那只手瘫在眼前",
                "reason": "前文出现过两只手，指代不明",
                "suggestion": "改写成具体是哪只手",
            },
            {
                "rule_id": "semantic.self_contradiction",
                "severity": "FAIL",
                "excerpt": "很久以前它是一艘帆船",
                "reason": "前文说它是积木拼的",
                "suggestion": "改回积木拼的帆船",
            },
        ]
    }
    result = normalize_semantic(parsed)
    assert result["status"] == "fail"
    assert len(result["findings"]) == 2
    assert {item["rule_id"] for item in result["findings"]} == {
        "semantic.unclear_reference",
        "semantic.self_contradiction",
    }
    assert "指代不清" in SEMANTIC_RULES.values()
