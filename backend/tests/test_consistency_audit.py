"""草稿冲突检测：死亡/知情/伏笔/位置/设定卡 5 项。"""

from __future__ import annotations

import json

from sqlalchemy.orm import Session

from app.models import Node, Project, SettingItem
from app.services import ledger
from app.services.consistency_audit import audit_draft, audit_ledger_update


def _setup(session: Session) -> tuple[Project, Node, list[Node]]:
    project = Project(title="冲突测试")
    session.add(project)
    session.commit()
    root = Node(project_id=project.id, title="01", summary="旧书店打烊")
    session.add(root)
    session.commit()
    second = Node(
        project_id=project.id,
        parent_id=root.id,
        title="02",
        summary="断剑出现",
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
                    {
                        "gender": "男",
                        "signature": "左眉疤",
                        "age": "27",
                        "aliases": ["小林"],
                    },
                    ensure_ascii=False,
                ),
            ),
            SettingItem(
                project_id=project.id,
                type="scene",
                name="旧书店",
                traits_json=None,
            ),
            SettingItem(
                project_id=project.id,
                type="scene",
                name="街道",
                traits_json=None,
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


def test_dead_character_appearing_in_present_action(db_session: Session) -> None:
    project, current, path = _setup(db_session)
    conflicts = audit_draft(
        db_session, project, current, "老周推门进来，站在柜台后面。", path
    )
    assert "ledger.dead_character" in _ids(conflicts)
    assert conflicts[0].severity == "error"
    assert "已死亡" in conflicts[0].ledger_entry


def test_dead_character_in_flashback_is_allowed(db_session: Session) -> None:
    project, current, path = _setup(db_session)
    conflicts = audit_draft(
        db_session,
        project,
        current,
        "他想起那年老周推门进来，把伞放在门口。",
        path,
    )
    assert "ledger.dead_character" not in _ids(conflicts)


def test_knowledge_leak_detected_and_negation_allowed(
    db_session: Session,
) -> None:
    project, current, path = _setup(db_session)
    leak = audit_draft(
        db_session, project, current, "林默早就知道苏眠是卧底。", path
    )
    assert "ledger.knowledge_leak" in _ids(leak)

    safe = audit_draft(
        db_session, project, current, "林默不知道苏眠是卧底。", path
    )
    assert "ledger.knowledge_leak" not in _ids(safe)


def test_planned_foreshadow_revealed_too_early(db_session: Session) -> None:
    project, current, path = _setup(db_session)
    conflicts = audit_draft(
        db_session,
        project,
        current,
        "断剑的来历终于真相大白。",
        path,
    )
    assert "ledger.foreshadow_premature" in _ids(conflicts)

    safe = audit_draft(
        db_session,
        project,
        current,
        "柜台底下压着一截断剑，来历不明。",
        path,
    )
    assert "ledger.foreshadow_premature" not in _ids(safe)


def test_location_jump_and_transition_exception(db_session: Session) -> None:
    project, current, path = _setup(db_session)
    jump = audit_draft(
        db_session, project, current, "林默来到街道。", path
    )
    assert "ledger.location_jump" in _ids(jump)

    safe = audit_draft(
        db_session,
        project,
        current,
        "后来，林默来到街道。",
        path,
    )
    assert "ledger.location_jump" not in _ids(safe)


def test_setting_hard_fields_gender_signature_age_alias(
    db_session: Session,
) -> None:
    project, current, path = _setup(db_session)

    gender = audit_draft(
        db_session, project, current, "林默其实是个女孩。", path
    )
    assert "ledger.setting_gender" in _ids(gender)

    alias = audit_draft(
        db_session, project, current, "小林其实是个女孩。", path
    )
    assert "ledger.setting_gender" in _ids(alias)

    signature = audit_draft(
        db_session, project, current, "他看见林默右眉疤上的汗。", path
    )
    assert "ledger.setting_signature" in _ids(signature)

    age = audit_draft(
        db_session, project, current, "林默40岁那年离开了旧书店。", path
    )
    assert "ledger.setting_age" in _ids(age)


def test_clean_sentence_has_no_conflicts(db_session: Session) -> None:
    project, current, path = _setup(db_session)
    conflicts = audit_draft(
        db_session,
        project,
        current,
        "林默把断剑放到柜台上，走出旧书店。",
        path,
    )
    assert conflicts == []


def test_superseded_death_fact_does_not_block(db_session: Session) -> None:
    project, current, path = _setup(db_session)
    ledger.write_fact(
        db_session,
        project,
        current,
        {
            "subject_type": "character",
            "subject_name": "老周",
            "predicate": "状态",
            "value": "重伤但活着",
        },
        source="confirmed_text",
    )
    db_session.commit()

    # 写前不可误用同章已确认旧稿的结论，下一章才看得到本章实变。
    assert "ledger.dead_character" in _ids(audit_draft(
        db_session, project, current, "老周推门进来，站在柜台后面。", path
    ))
    following = Node(project_id=project.id,parent_id=current.id,title="04",summary="重逢")
    db_session.add(following); db_session.commit()
    conflicts = audit_draft(
        db_session, project, following, "老周推门进来，站在柜台后面。", path+[following]
    )
    assert "ledger.dead_character" not in _ids(conflicts)


def test_audit_ledger_update_reports_version_changes(
    db_session: Session,
) -> None:
    project, current, _ = _setup(db_session)
    conflicts = audit_ledger_update(
        db_session,
        project,
        {
            "facts": [
                {
                    "subject_type": "character",
                    "subject_name": "老周",
                    "predicate": "状态",
                    "value": "活着",
                }
            ],
            "relations": [
                {
                    "a_name": "林默",
                    "b_name": "苏眠",
                    "surface": "敌人",
                    "true_relation": "追杀",
                }
            ],
        }, node=current,
    )
    assert any(item.label == "事实版本更新" for item in conflicts)
    assert any(item.label == "关系版本更新" for item in conflicts)
    assert all(item.severity == "info" for item in conflicts)

def test_dialogue_and_action_in_same_clause_is_checked(
    db_session: Session,
) -> None:
    """闭合引号不能把对白后的动作句整句吞掉。"""
    project, current, path = _setup(db_session)
    conflicts = audit_draft(
        db_session,
        project,
        current,
        "「你回来了？」她说，老周推门进来。",
        path,
    )
    assert "ledger.dead_character" in _ids(conflicts)


def test_single_character_name_is_checked(db_session: Session) -> None:
    project, current, path = _setup(db_session)
    ledger.write_fact(
        db_session,
        project,
        current,
        {
            "subject_type": "character",
            "subject_name": "岚",
            "predicate": "状态",
            "value": "已死亡",
            "confidence": "fact",
        },
        source="author",
    )
    db_session.commit()

    conflicts = audit_draft(db_session, project, current, "岚走进来。", path)
    assert "ledger.dead_character" in _ids(conflicts)
