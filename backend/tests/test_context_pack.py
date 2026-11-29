"""ContextPack：P0 台账注入、P2 前 3 章全文、manifest 与预算降级。"""

from __future__ import annotations

import pytest
from sqlalchemy.orm import Session

from app.errors import AppError
from app.llm.context_pack import build_content_context
from app.models import Node, Project
from app.schemas import GenerationSettings
from app.services import ledger


def _project(session: Session) -> Project:
    project = Project(title="上下文测试")
    session.add(project)
    session.commit()
    return project


def _node(
    session: Session,
    project: Project,
    title: str,
    parent: Node | None,
    content: str,
) -> Node:
    node = Node(
        project_id=project.id,
        parent_id=parent.id if parent else None,
        title=title,
        summary=f"{title} 摘要",
        content=content,
    )
    session.add(node)
    session.commit()
    return node


def _setup(
    session: Session,
) -> tuple[Project, Node, list[Node]]:
    project = _project(session)
    root = _node(session, project, "01 开端", None, "第一段正文标记甲")
    second = _node(session, project, "02 发展", root, "第二段正文标记乙")
    third = _node(session, project, "03 转折", second, "第三段正文标记丙")
    fourth = _node(session, project, "04 高潮", third, "第四段正文标记丁")
    current = _node(session, project, "05 收束", fourth, "")
    path = [root, second, third, fourth, current]

    ledger.write_fact(
        session,
        project,
        second,
        {
            "subject_type": "character",
            "subject_name": "林默",
            "predicate": "status",
            "value": "右手受伤",
        },
        source="author",
    )
    expired, _, _ = ledger.write_fact(
        session,
        project,
        second,
        {
            "subject_type": "character",
            "subject_name": "苏眠",
            "predicate": "location",
            "value": "已离开的旧码头",
        },
        source="author",
    )
    expired.valid_to_node = third.id
    ledger.write_relation(
        session,
        project,
        second,
        {
            "a_name": "林默",
            "b_name": "苏眠",
            "surface": "信任",
            "true_relation": "卧底-伪装中",
            "known_by": {"林默": False, "读者": True},
            "facade": True,
        },
        source="author",
    )
    ledger.write_event(
        session,
        project,
        second,
        {
            "kind": "foreshadow",
            "description": "断剑的来历",
            "keywords": ["断剑", "来历"],
            "state": "planned",
            "planned_reveal_node": current.id,
        },
    )
    session.commit()
    return project, current, path


def _context(session: Session, project: Project, current: Node, path: list[Node], **kwargs):
    return build_content_context(
        session=session,
        project=project,
        node=current,
        active_path=path,
        mode="generate",
        **kwargs,
    )


def test_context_injects_ledger_and_last_three_chapters(
    db_session: Session,
) -> None:
    project, current, path = _setup(db_session)
    context = _context(
        db_session, project, current, path, budget_chars=100000
    )

    assert "林默｜status：右手受伤" in context.user
    assert "表面：信任" in context.user
    assert "演戏中：是（真实关系已隐藏；禁止提前暴露）" in context.user
    # 非揭示场景不把真实关系喂给模型
    assert "卧底-伪装中" not in context.user
    assert "断剑的来历" in context.user
    assert "计划回收：节点5" in context.user
    # 计划回收节点就是当前节点：软提醒
    assert "本章可考虑回收" in context.user

    # 前 3 章全文：第 2/3/4 章在，第 1 章被挤出
    assert "第二段正文标记乙" in context.user
    assert "第三段正文标记丙" in context.user
    assert "第四段正文标记丁" in context.user
    assert "第一段正文标记甲" not in context.user

    # 过期事实不注入
    assert "已离开的旧码头" not in context.user

    ids = {block.id for block in context.blocks}
    assert {
        "story_facts",
        "path_facts",
        "ledger_facts",
        "ledger_relations",
        "open_events",
        "style_contract",
        "current_node",
        "intent",
        "adjacent_chapters",
        "generation_settings",
    } <= ids
    for block in context.blocks:
        assert block.as_dict()["chars"] == len(block.text)
        assert block.source
    settings_block = next(
        block for block in context.blocks if block.id == "generation_settings"
    )
    assert settings_block.dropped is False
    assert context.degraded is False


def test_reveal_context_injects_true_relation(
    db_session: Session,
) -> None:
    project, current, path = _setup(db_session)
    ledger.write_event(
        db_session,
        project,
        current,
        {
            "kind": "reveal",
            "description": "苏眠身份揭穿",
            "keywords": ["苏眠", "卧底"],
            "related": ["林默", "苏眠"],
            "state": "planned",
            "planned_reveal_node": current.id,
        },
    )
    db_session.commit()

    context = _context(
        db_session, project, current, path, budget_chars=100000
    )
    assert "真实：卧底-伪装中" in context.user
    assert "本章为揭示场景" in context.user
    assert "真实关系已隐藏" not in context.user


def test_context_drops_p3_before_p2(db_session: Session) -> None:
    project, current, path = _setup(db_session)
    base = _context(db_session, project, current, path, budget_chars=100000)
    adjusted = _context(
        db_session,
        project,
        current,
        path,
        budget_chars=base.total_chars + 30,
        settings=GenerationSettings(reference_text="参" * 500),
    )

    assert adjusted.degraded is True
    assert "参" * 20 not in adjusted.user
    settings_block = next(
        block for block in adjusted.blocks if block.id == "generation_settings"
    )
    assert settings_block.dropped is True
    adjacent_block = next(
        block for block in adjusted.blocks if block.id == "adjacent_chapters"
    )
    assert adjacent_block.dropped is False
    assert "第四段正文标记丁" in adjusted.user


def test_context_drops_p2_and_keeps_p0_p1(db_session: Session) -> None:
    project, current, path = _setup(db_session)
    base = _context(db_session, project, current, path, budget_chars=100000)
    adjacent = next(
        block for block in base.blocks if block.id == "adjacent_chapters"
    )
    budget = base.total_chars - len(adjacent.text) + 20
    adjusted = _context(
        db_session, project, current, path, budget_chars=budget
    )

    assert adjusted.degraded is True
    assert "第四段正文标记丁" not in adjusted.user
    assert "林默｜status：右手受伤" in adjusted.user
    assert "断剑的来历" in adjusted.user
    adjacent_block = next(
        block for block in adjusted.blocks if block.id == "adjacent_chapters"
    )
    assert adjacent_block.dropped is True


def test_context_overflow_raises(db_session: Session) -> None:
    project, current, path = _setup(db_session)
    with pytest.raises(AppError) as excinfo:
        _context(db_session, project, current, path, budget_chars=50)
    assert excinfo.value.code == "CONTEXT_OVERFLOW"