"""方向预检：5 项检查 + 否定/假设/转述跳过（设计说明 12.11 第 1 节）。"""

from __future__ import annotations

import json

from sqlalchemy.orm import Session

from app.models import Node, Project, SettingItem
from app.services import ledger
from app.services.consistency_audit import audit_draft
from app.services.direction_audit import audit_direction


def _setup(session: Session) -> tuple[Project, Node, list[Node]]:
    project = Project(title="方向预检测试")
    session.add(project)
    session.commit()
    root = Node(project_id=project.id, title="01", summary="旧书店打烊")
    session.add(root)
    session.commit()
    second = Node(
        project_id=project.id, parent_id=root.id, title="02", summary="断剑出现"
    )
    session.add(second)
    session.commit()
    current = Node(
        project_id=project.id,
        parent_id=second.id,
        title="03",
        summary="林默与苏眠对峙",
    )
    session.add(current)
    session.commit()
    path = [root, second, current]

    session.add_all(
        [
            SettingItem(
                project_id=project.id,
                type="character",
                name="林默",
                traits_json=json.dumps(
                    {"gender": "男", "signature": "左眉疤", "age": "27"},
                    ensure_ascii=False,
                ),
            ),
            SettingItem(
                project_id=project.id, type="scene", name="旧书店", traits_json=None
            ),
            SettingItem(
                project_id=project.id, type="scene", name="街道", traits_json=None
            ),
        ]
    )
    session.commit()

    ledger.write_fact(
        session,
        project,
        root,
        {
            "subject_type": "character",
            "subject_name": "老周",
            "predicate": "状态",
            "value": "已死亡",
            "confidence": "fact",
        },
        source="author",
    )
    ledger.write_fact(
        session,
        project,
        root,
        {
            "subject_type": "character",
            "subject_name": "林默",
            "predicate": "location",
            "value": "旧书店",
            "confidence": "fact",
        },
        source="author",
    )
    ledger.write_relation(
        session,
        project,
        root,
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
        root,
        {
            "kind": "foreshadow",
            "description": "断剑的来历",
            "keywords": ["断剑", "来历"],
            "related": ["断剑", "林默"],
            "state": "planned",
        },
    )
    session.commit()
    return project, current, path


def _ids(conflicts: list) -> set[str]:
    return {item.rule_id for item in conflicts}


def test_direction_dead_character_and_skip_negation_hypothesis_report(
    db_session: Session,
) -> None:
    project, current, path = _setup(db_session)

    detected = audit_direction(
        db_session, project, current, "老周推门进来，站在柜台后面。", path
    )
    assert "ledger.dead_character" in _ids(detected)
    assert detected[0].entity == "老周"

    # 否定只跳过所在小句；同一句里另起的「让老周推门」仍要报。
    mixed = audit_direction(
        db_session, project, current, "让老周推门进来，不要解释原因。", path
    )
    assert "ledger.dead_character" in _ids(mixed)

    for direction in (
        "不要写老周推门进来。",
        "别让老周推门进来。",
        "如果老周推门进来，会怎样？",
        "假如老周推门进来。",
        "他说老周推门进来。",
        "回忆里老周推门进来。",
    ):
        assert (
            "ledger.dead_character"
            not in _ids(
                audit_direction(db_session, project, current, direction, path)
            )
        ), direction


def test_direction_other_four_checks(db_session: Session) -> None:
    project, current, path = _setup(db_session)

    knowledge = audit_direction(
        db_session, project, current, "林默早就知道苏眠是卧底。", path
    )
    assert "ledger.knowledge_leak" in _ids(knowledge)

    foreshadow = audit_direction(
        db_session, project, current, "断剑的来历终于真相大白。", path
    )
    assert "ledger.foreshadow_premature" in _ids(foreshadow)

    location = audit_direction(
        db_session, project, current, "林默来到街道。", path
    )
    assert "ledger.location_jump" in _ids(location)

    gender = audit_direction(
        db_session, project, current, "林默其实是个女孩。", path
    )
    assert "ledger.setting_gender" in _ids(gender)


def test_direction_clean_text_matches_draft_mode(db_session: Session) -> None:
    project, current, path = _setup(db_session)
    text = "林默把断剑放到柜台上，走出旧书店。"
    assert audit_direction(db_session, project, current, text, path) == []
    assert audit_draft(db_session, project, current, text, path) == []