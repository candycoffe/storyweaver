"""正文方向建议 prompt 的回归测试：起草与润色必须给出不同性质的方向。

两种模式都要读当前正文；润色把它当待改稿，起草把它当旧稿。
"""

from __future__ import annotations

import json

from app.llm.context import build_content_directions_prompt
from app.models import Node, Project

CONTENT = "手机靠在镜面上，取景框卡住下半张脸。他咧开嘴，牙尖反着光。"


def _project() -> Project:
    writing_style = {
        "presets": ["白描"],
        "custom_presets": [],
        "style": {
            "primary": "白描",
            "narrative_voice": "第三人称限知",
            "syntax": "短句，事件链推进",
            "diction": "日常物件",
            "dialogue": "少量",
            "paragraph": "一段一件事",
            "prohibitions": "形容词堆叠",
            "granularity": "summary",
        },
        "sample": None,
    }
    return Project(
        id="project-directions",
        title="怪物",
        writing_style_json=json.dumps(writing_style, ensure_ascii=False),
    )


def _node() -> Node:
    return Node(
        id="node-directions",
        project_id="project-directions",
        title="02 獠牙",
        summary="他睡醒发现长出了尖牙。",
        core="建立异常。",
        content=CONTENT,
    )


def test_both_modes_include_current_content() -> None:
    project, node = _project(), _node()
    for mode in ("generate", "polish"):
        _, user = build_content_directions_prompt(
            project=project, node=node, mode=mode
        )
        assert CONTENT in user


def test_content_is_capped_at_1200_for_both_modes() -> None:
    project, node = _project(), _node()
    node.content = "正" * 1500
    for mode in ("generate", "polish"):
        _, user = build_content_directions_prompt(
            project=project, node=node, mode=mode
        )
        assert "正" * 1200 in user
        assert "正" * 1201 not in user


def test_polish_directions_are_language_only() -> None:
    _, user = build_content_directions_prompt(
        project=_project(), node=_node(), mode="polish"
    )
    assert "【待润色正文" in user
    assert "只改语言，不改情节" in user
    assert "删冗余" in user
    assert "禁止建议新增事件、人物或信息" in user


def test_generate_directions_are_rewrite_strategy() -> None:
    _, user = build_content_directions_prompt(
        project=_project(), node=_node(), mode="generate"
    )
    assert "【旧稿" in user
    assert "重新起草" in user
    assert "重写策略" in user
    # 明确禁止逐句润色式建议
    assert "把某句改得更" in user


def test_modes_produce_different_prompts_and_keep_json_shape() -> None:
    project, node = _project(), _node()
    generate_system, generate_user = build_content_directions_prompt(
        project=project, node=node, mode="generate"
    )
    polish_system, polish_user = build_content_directions_prompt(
        project=project, node=node, mode="polish"
    )
    assert generate_user != polish_user
    assert generate_system != polish_system
    for user in (generate_user, polish_user):
        assert '{"directions"' in user
        assert "3–5 个" in user