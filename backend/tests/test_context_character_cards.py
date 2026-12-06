"""§3.9 补齐带来的两处 P0 缺失：人物设定进正文、core 为空时提示词降级。

两处都来自首轮盲评的同一个发现：正文 prompt 里既没有人物，也没有落点。
"""

from __future__ import annotations

import json

from sqlalchemy.orm import Session

from app.llm.context import build_content_prompt
from app.llm.context_pack import build_content_context
from app.models import Node, Project, SettingItem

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


def _project(session: Session) -> Project:
    project = Project(
        id="p",
        title="人物卡",
        writing_style_json=json.dumps(STYLE, ensure_ascii=False),
    )
    session.add(project)
    session.commit()
    return project


def _node(session: Session, project: Project, *, core: str | None = "她学会了等待") -> Node:
    node = Node(
        id="n",
        project_id=project.id,
        title="第十五章",
        summary="她一个人上到二楼",
        core=core,
        content="",
    )
    session.add(node)
    session.commit()
    return node


def _character(session: Session, project: Project, name: str, description: str) -> None:
    session.add(
        SettingItem(
            project_id=project.id,
            type="character",
            name=name,
            description=description,
            traits_json=json.dumps({"gender": "女"}, ensure_ascii=False),
        )
    )
    session.commit()


def test_character_card_enters_context_and_prompt(db_session: Session) -> None:
    project = _project(db_session)
    node = _node(db_session, project)
    _character(
        db_session,
        project,
        "向阳",
        "被造出来的少女，学习人类感受，叙述带生涩感",
    )

    context = build_content_context(
        session=db_session,
        project=project,
        node=node,
        active_path=[node],
        mode="generate",
    )
    block = context.block("character_cards")
    assert block is not None
    assert block.dropped is False
    assert block.priority == 0
    assert "被造出来的少女" in block.text
    assert "向阳" in context.user


def test_scene_card_does_not_enter_context(db_session: Session) -> None:
    """场景卡属于分镜层；进正文会变成第三份不同步的设定。"""
    project = _project(db_session)
    node = _node(db_session, project)
    db_session.add(
        SettingItem(
            project_id=project.id,
            type="scene",
            name="二楼空房间",
            description="没有书架的房间",
        )
    )
    db_session.commit()

    context = build_content_context(
        session=db_session,
        project=project,
        node=node,
        active_path=[node],
        mode="generate",
    )
    assert context.block("character_cards") is None
    assert "没有书架的房间" not in context.user


def test_no_character_card_leaves_no_empty_block(db_session: Session) -> None:
    project = _project(db_session)
    node = _node(db_session, project)
    context = build_content_context(
        session=db_session,
        project=project,
        node=node,
        active_path=[node],
        mode="generate",
    )
    assert context.block("character_cards") is None


def test_core_empty_degrades_prompt(db_session: Session) -> None:
    """core 为空时不能说「结尾落在（未填写）上」。"""
    project = _project(db_session)
    node = _node(db_session, project, core=None)
    _, user = build_content_prompt(
        project=project,
        node=node,
        active_path=[node],
        mode="generate",
    )
    assert "（未填写）" not in user
    assert "作者未指定" in user
    assert "结尾落在“结束时状态变化”上" not in user
    assert "让这一章结束时人物/局面的状态与开头不同" in user


def test_core_present_keeps_state_line(db_session: Session) -> None:
    project = _project(db_session)
    node = _node(db_session, project, core="她发现自己也能创造")
    _, user = build_content_prompt(
        project=project,
        node=node,
        active_path=[node],
        mode="generate",
    )
    assert "结束时状态变化：她发现自己也能创造" in user
    assert "作者未指定" not in user
