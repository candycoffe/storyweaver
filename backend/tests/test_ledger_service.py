"""叙事台账服务：版本化、节点有效性过滤、关系/事件写入与撤销。"""

from __future__ import annotations

from sqlalchemy.orm import Session

from app.models import Node, Project
from app.services import ledger


def _project(session: Session) -> Project:
    project = Project(title="台账测试")
    session.add(project)
    session.commit()
    return project


def _node(
    session: Session,
    project: Project,
    title: str,
    parent: Node | None = None,
) -> Node:
    node = Node(
        project_id=project.id,
        parent_id=parent.id if parent else None,
        title=title,
        summary=f"{title} 的事件",
    )
    session.add(node)
    session.commit()
    return node


def _fact(
    session: Session,
    project: Project,
    node: Node | None,
    **payload: object,
) -> ledger.NarrativeFact:
    entry, _, _ = ledger.write_fact(
        session,
        project,
        node,
        {
            "subject_type": "character",
            "subject_name": "林默",
            "predicate": "location",
            "value": "旧书店",
            **payload,
        },
        source="author",
    )
    session.commit()
    return entry


def test_fact_versioning_supersedes_old_value(db_session: Session) -> None:
    project = _project(db_session)
    root = _node(db_session, project, "01")
    second = _node(db_session, project, "02", root)
    third = _node(db_session, project, "03", second)
    path = [root, second, third]

    old = _fact(db_session, project, root)
    valid, _, _ = ledger.write_fact(
        db_session,
        project,
        third,
        {
            "subject_type": "character",
            "subject_name": "林默",
            "predicate": "location",
            "value": "码头",
        },
        source="confirmed_text",
    )
    db_session.commit()

    assert old.status == "superseded"
    assert old.valid_to_node == third.id
    active = ledger.list_facts(db_session, project.id)
    assert [item.id for item in active] == [valid.id]
    all_facts = ledger.list_facts(db_session, project.id, include_superseded=True)
    assert len(all_facts) == 2


def test_validity_filters_by_current_path(db_session: Session) -> None:
    project = _project(db_session)
    root = _node(db_session, project, "01")
    second = _node(db_session, project, "02", root)
    third = _node(db_session, project, "03", second)
    path = [root, second, third]

    _fact(db_session, project, root, predicate="location", value="旧书店")
    _fact(
        db_session,
        project,
        second,
        predicate="status",
        value="右手受伤",
    )
    expired = _fact(
        db_session,
        project,
        root,
        predicate="mood",
        value="紧张",
    )
    ledger.update_entry(db_session, project.id, "fact", expired.id, {"valid_to_node":second.id}, node_id=root.id)
    db_session.commit()

    facts_at_root, _, _ = ledger.collect_valid(
        db_session, project.id, path, root.id
    )
    predicates_at_root = {fact.predicate for fact in facts_at_root}
    assert predicates_at_root == {"location", "mood"}

    facts_at_third, _, _ = ledger.collect_valid(
        db_session, project.id, path, third.id
    )
    predicates_at_third = {fact.predicate for fact in facts_at_third}
    assert predicates_at_third == {"location", "status"}


def test_relation_writes_and_supersedes(db_session: Session) -> None:
    project = _project(db_session)
    root = _node(db_session, project, "01")

    old, created, _ = ledger.write_relation(
        db_session,
        project,
        root,
        {
            "a_name": "林默",
            "b_name": "苏眠",
            "surface": "朋友",
            "true_relation": "互相试探",
            "known_by": {"读者": True, "林默": False},
            "facade": False,
        },
        source="author",
    )
    db_session.commit()
    assert created is True

    new, created, superseded = ledger.write_relation(
        db_session,
        project,
        root,
        {
            "a_name": "林默",
            "b_name": "苏眠",
            "surface": "信任",
            "true_relation": "卧底-伪装中",
            "known_by": {"读者": True, "林默": False},
            "facade": True,
        },
        source="confirmed_text",
    )
    db_session.commit()

    assert created is True
    assert superseded is True
    assert old.status == "superseded"
    assert new.facade == 1
    assert ledger.list_relations(db_session, project.id) == [new]


def test_event_state_only_moves_forward(db_session: Session) -> None:
    project = _project(db_session)
    root = _node(db_session, project, "01")

    event, created = ledger.write_event(
        db_session,
        project,
        root,
        {
            "kind": "foreshadow",
            "description": "断剑的来历",
            "keywords": ["断剑", "来历"],
            "state": "planned",
        },
    )
    db_session.commit()
    assert created is True
    assert event.state == "planned"

    same, created = ledger.write_event(
        db_session,
        project,
        root,
        {
            "kind": "foreshadow",
            "description": "断剑的来历",
            "state": "planted",
        },
    )
    db_session.commit()
    assert created is False
    assert same.id == event.id
    assert same.state == "planted"
    assert same.planted_node == root.id

    same, _ = ledger.write_event(
        db_session,
        project,
        root,
        {
            "kind": "foreshadow",
            "description": "断剑的来历",
            "state": "recovered",
        },
    )
    db_session.commit()
    assert same.state == "recovered"

    # 回退不发生
    same, _ = ledger.write_event(
        db_session,
        project,
        root,
        {
            "kind": "foreshadow",
            "description": "断剑的来历",
            "state": "planned",
        },
    )
    db_session.commit()
    assert same.state == "recovered"


def test_resolve_void_and_restore(db_session: Session) -> None:
    project = _project(db_session)
    root = _node(db_session, project, "01")
    fact = _fact(db_session, project, root)

    ledger.resolve_entry(
        db_session, project.id, "fact", fact.id, "void", node_id=root.id
    )
    db_session.commit()
    assert fact.status == "superseded"
    assert fact.valid_to_node == root.id

    ledger.resolve_entry(db_session, project.id, "fact", fact.id, "restore")
    db_session.commit()
    assert fact.status == "active"
    assert fact.valid_to_node is None


def test_apply_extraction_writes_three_kinds(db_session: Session) -> None:
    project = _project(db_session)
    root = _node(db_session, project, "01")
    parsed = {
        "facts": [
            {
                "subject_type": "character",
                "subject_name": "林默",
                "predicate": "status",
                "value": "右手受伤",
                "confidence": "fact",
                "evidence": "他的手背裂开了。",
            }
        ],
        "relations": [
            {
                "a_name": "林默",
                "b_name": "苏眠",
                "surface": "同学",
                "true_relation": "互相利用",
                "known_by": {"读者": True, "林默": False},
                "facade": True,
                "evidence": "苏眠笑着递给他一杯水。",
            }
        ],
        "events": [
            {
                "kind": "foreshadow",
                "description": "断剑的来历",
                "keywords": ["断剑", "来历"],
                "state": "planted",
                "evidence": "柜台底下压着一截断剑。",
            }
        ],
    }

    counts = ledger.apply_extraction(db_session, project, root, parsed)
    db_session.commit()

    assert counts["facts"]["created"] == 1
    assert counts["relations"]["created"] == 1
    assert counts["events"]["created"] == 1
    assert len(ledger.list_facts(db_session, project.id)) == 1
    assert len(ledger.list_relations(db_session, project.id)) == 1
    assert len(ledger.list_events(db_session, project.id)) == 1


def test_due_event_marks_deferred(db_session: Session) -> None:
    project = _project(db_session)
    root = _node(db_session, project, "01")
    current = _node(db_session, project, "02", root)
    event, _ = ledger.write_event(
        db_session,
        project,
        root,
        {
            "kind": "foreshadow",
            "description": "断剑的来历",
            "keywords": ["断剑", "来历"],
            "state": "planned",
            "planned_reveal_node": current.id,
        },
    )
    db_session.commit()

    assert (
        ledger.mark_due_events_deferred(db_session, project.id, current.id)
        == 1
    )
    db_session.commit()
    assert event.review_count == 1
    assert event.last_reviewed_at
    assert event.defer_reason == "本章评估未回收"

    ledger.resolve_entry(db_session,project.id,"event",event.id,"recover",node_id=current.id)
    db_session.commit()
    assert (
        ledger.mark_due_events_deferred(db_session, project.id, current.id)
        == 0
    )


def test_apply_extraction_skips_invalid_entries(db_session: Session) -> None:
    project = _project(db_session)
    root = _node(db_session, project, "01")
    counts = ledger.apply_extraction(
        db_session,
        project,
        root,
        {
            "facts": [{"subject_name": "", "predicate": "", "value": ""}],
            "relations": [{"a_name": "林默", "b_name": "林默"}],
            "events": "not-a-list",
        },
    )
    db_session.commit()
    assert counts["facts"]["skipped"] == 1
    assert counts["relations"]["skipped"] == 1
    assert counts["events"] == {"created": 0, "updated": 0, "skipped": 0}

def test_same_transaction_repeated_predicate_supersedes(db_session: Session) -> None:
    """同事务内连续写同谓词：第二次必须 supersede 第一次（flush 回归）。

    回归背景：Session 以 autoflush=False 创建，`write_fact` 内的 select 在
    flush 之前看不到同事务刚 add 的行，导致两条矛盾取值同时 active。
    """
    project = _project(db_session)
    root = _node(db_session, project, "01")
    third = _node(db_session, project, "03", root)

    first, created_first, _ = ledger.write_fact(
        db_session,
        project,
        root,
        {
            "subject_type": "character",
            "subject_name": "林默",
            "predicate": "location",
            "value": "柜台前",
        },
    )
    second, created_second, superseded = ledger.write_fact(
        db_session,
        project,
        third,
        {
            "subject_type": "character",
            "subject_name": "林默",
            "predicate": "location",
            "value": "楼梯口",
        },
    )

    assert created_first is True
    assert created_second is True
    assert superseded is True
    assert first.status == "superseded"
    assert second.status == "active"
    db_session.commit()

    active = ledger.list_facts(db_session, project.id)
    assert [item.value for item in active] == ["楼梯口"]


def test_apply_extraction_dedupes_repeated_predicate_in_one_batch(
    db_session: Session,
) -> None:
    """单次提取里模型冗余输出同谓词两条：只应留最后一条 active。"""
    project = _project(db_session)
    root = _node(db_session, project, "01")
    counts = ledger.apply_extraction(
        db_session,
        project,
        root,
        {
            "facts": [
                {
                    "subject_type": "character",
                    "subject_name": "林默",
                    "predicate": "location",
                    "value": "门口",
                },
                {
                    "subject_type": "character",
                    "subject_name": "林默",
                    "predicate": "location",
                    "value": "柜台",
                },
            ],
            "relations": [],
            "events": [],
        },
    )
    db_session.commit()

    assert counts["facts"]["created"] == 2
    assert counts["facts"]["superseded"] == 1
    active = ledger.list_facts(db_session, project.id)
    assert [item.value for item in active] == ["柜台"]


def test_relationship_temporal_state_is_branch_specific(db_session):
    project=_project(db_session); root=_node(db_session,project,"起点"); one=_node(db_session,project,"甲支",root); two=_node(db_session,project,"乙支",root)
    entries=[]
    for node,surface in [(root,"陌生"),(one,"信任"),(two,"争执")]:
        row,_,_=ledger.write_relation(db_session,project,node,{"a_name":"甲","b_name":"乙","surface":surface},source="author")
        db_session.commit();entries.append(row)
    for node,path,expected in zip([root,one,two],[[root],[root,one],[root,two]],entries):
        _,actual,_=ledger.collect_valid(db_session,project.id,path,node.id)
        assert [x.id for x in actual]==[expected.id]
