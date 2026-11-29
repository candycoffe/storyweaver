"""LedgerPatch 校验、overlay 审计、提交与提取防误写（设计说明 12.11）。"""

from __future__ import annotations

import pytest
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.errors import AppError
from app.models import CharacterRelation, NarrativeEvent, NarrativeFact, Node, Project
from app.services import ledger
from app.services.consistency_audit import audit_draft
from app.services.ledger_patch import (
    AddEventOperation,
    AddFactOperation,
    AllowedConflict,
    FramingOperation,
    LedgerPatch,
    PatchEvidence,
    SupersedeFactOperation,
    UpdateKnownByOperation,
    build_overlay,
    cleanup_orphan_committed_patches,
    clear_committed_patch,
    clear_committed_patch_if_matches,
    commit_overlay,
    filter_extraction_for_patch,
    find_unapplied_patch_events,
    load_committed_patch,
    patch_hash,
    render_patch_note,
    save_committed_patch,
)


def _evidence(quote: str = "让老周出场", entry: str = "老周｜状态：已死亡"):
    return {"direction_quote": quote, "ledger_entry": entry}


def _setup(session: Session) -> tuple[Project, Node, Node, list[Node]]:
    project = Project(title="补丁测试")
    session.add(project)
    session.commit()
    root = Node(project_id=project.id, title="01", summary="旧书店打烊")
    session.add(root)
    session.commit()
    current = Node(
        project_id=project.id, parent_id=root.id, title="02", summary="老周出现"
    )
    session.add(current)
    session.commit()
    path = [root, current]
    session.commit()
    return project, root, current, path


def _dead_fact(session: Session, project: Project, node: Node) -> NarrativeFact:
    fact, _, _ = ledger.write_fact(
        session,
        project,
        node,
        {
            "subject_type": "character",
            "subject_name": "老周",
            "predicate": "状态",
            "value": "已死亡",
        },
        source="author",
    )
    session.commit()
    return fact


def _relation(session: Session, project: Project, node: Node) -> CharacterRelation:
    relation, _, _ = ledger.write_relation(
        session,
        project,
        node,
        {
            "a_name": "林默",
            "b_name": "苏眠",
            "surface": "信任",
            "true_relation": "卧底-伪装中",
            "known_by": {"林默": False},
            "facade": True,
        },
        source="author",
    )
    session.commit()
    return relation


def test_patch_requires_evidence_and_max_five_operations() -> None:
    with pytest.raises(ValidationError):
        LedgerPatch.model_validate(
            {
                "operations": [
                    {
                        "type": "add_event",
                        "description": "假死伏笔",
                    }
                ]
            }
        )

    operations = [
        {
            "type": "framing",
            "description": f"幻觉 {index}",
            "evidence": _evidence(),
        }
        for index in range(6)
    ]
    with pytest.raises(ValidationError):
        LedgerPatch.model_validate({"operations": operations})

    with pytest.raises(ValidationError):
        LedgerPatch.model_validate({"operations": []})


def test_overlay_allows_dead_character_and_keeps_other_conflicts(
    db_session: Session,
) -> None:
    project, root, current, path = _setup(db_session)
    _dead_fact(db_session, project, root)
    patch = LedgerPatch.model_validate(
        {
            "operations": [
                {
                    "type": "add_event",
                    "kind": "foreshadow",
                    "description": "老周假死",
                    "related": ["老周"],
                    "keywords": ["老周", "假死"],
                    "state": "planned",
                    "evidence": _evidence(),
                }
            ],
            "allow_conflicts": [
                {"rule_id": "ledger.dead_character", "entity": "老周"}
            ],
            "prompt_note": "只写老周出现，不解释原因。",
            "summary": "老周是假死伏笔",
        }
    )
    overlay = build_overlay(db_session, project, patch, node_id=current.id)
    text = "老周推门进来，站在柜台后面。"

    without = audit_draft(db_session, project, current, text, path)
    assert any(item.rule_id == "ledger.dead_character" for item in without)

    with_overlay = audit_draft(
        db_session, project, current, text, path, overlay=overlay
    )
    assert with_overlay == []
    assert "只写老周出现" in overlay.prompt_text()
    assert "老周假死" in overlay.prompt_text()
    assert "老周是假死伏笔" in render_patch_note(
        patch, direction="让老周出场", diff={"added_events": ["新增伏笔"]}
    )


def test_build_overlay_rejects_bad_ids_and_evidence(db_session: Session) -> None:
    project, root, current, path = _setup(db_session)
    _dead_fact(db_session, project, root)
    relation = _relation(db_session, project, root)

    bad_supersede = LedgerPatch.model_validate(
        {
            "operations": [
                {
                    "type": "supersede_fact",
                    "target_fact_id": "missing",
                    "evidence": _evidence(),
                }
            ]
        }
    )
    with pytest.raises(AppError):
        build_overlay(db_session, project, bad_supersede, node_id=current.id)

    bad_relation = LedgerPatch.model_validate(
        {
            "operations": [
                {
                    "type": "update_known_by",
                    "relation_id": "missing",
                    "known_by": {"林默": True},
                    "evidence": _evidence(),
                }
            ]
        }
    )
    with pytest.raises(AppError):
        build_overlay(db_session, project, bad_relation, node_id=current.id)

    bad_quote = LedgerPatch.model_validate(
        {
            "operations": [
                {
                    "type": "framing",
                    "description": "幻觉",
                    "evidence": _evidence(quote="方向里没有这句"),
                }
            ]
        }
    )
    with pytest.raises(AppError):
        build_overlay(
            db_session,
            project,
            bad_quote,
            direction="让老周出场",
            node_id=current.id,
        )

    # 合法关系 id 能通过。
    ok = LedgerPatch.model_validate(
        {
            "operations": [
                {
                    "type": "update_known_by",
                    "relation_id": relation.id,
                    "known_by": {"林默": True},
                    "evidence": _evidence(),
                }
            ]
        }
    )
    build_overlay(db_session, project, ok, node_id=current.id)


def test_commit_overlay_writes_event_fact_supersede_and_known_by(
    db_session: Session,
) -> None:
    project, root, current, path = _setup(db_session)
    dead = _dead_fact(db_session, project, root)
    relation = _relation(db_session, project, root)
    patch = LedgerPatch.model_validate(
        {
            "operations": [
                {
                    "type": "add_event",
                    "kind": "foreshadow",
                    "description": "断剑来历",
                    "related": ["断剑"],
                    "keywords": ["断剑"],
                    "state": "planted",
                    "evidence": _evidence(entry="断剑｜伏笔"),
                },
                {
                    "type": "add_fact",
                    "subject_name": "老周",
                    "predicate": "状态",
                    "value": "重伤但活着",
                    "evidence": _evidence(entry="老周｜状态：已死亡"),
                },
                {
                    "type": "supersede_fact",
                    "target_fact_id": dead.id,
                    "evidence": _evidence(entry="老周｜状态：已死亡"),
                },
                {
                    "type": "update_known_by",
                    "relation_id": relation.id,
                    "known_by": {"林默": True},
                    "evidence": _evidence(entry="林默：不知情"),
                },
                {
                    "type": "framing",
                    "description": "老周只是幻觉",
                    "evidence": _evidence(entry="老周｜状态：已死亡"),
                },
            ]
        }
    )
    overlay = build_overlay(db_session, project, patch, node_id=current.id)
    commit_overlay(db_session, project, current, overlay)
    db_session.commit()

    dead_row = db_session.get(NarrativeFact, dead.id)
    assert dead_row.status == "superseded"
    assert dead_row.valid_to_node == current.id

    facts = db_session.scalars(
        select(NarrativeFact).where(NarrativeFact.project_id == project.id)
    ).all()
    assert any(
        fact.value == "重伤但活着" and fact.status == "active" for fact in facts
    )

    event = db_session.scalar(
        select(NarrativeEvent).where(
            NarrativeEvent.project_id == project.id,
            NarrativeEvent.description == "断剑来历",
        )
    )
    assert event is not None and event.state == "planted"

    updated = db_session.get(CharacterRelation, relation.id)
    assert "true" in (updated.known_by_json or "")


def test_filter_extraction_does_not_turn_foreshadowed_appearance_into_alive(
    db_session: Session,
) -> None:
    patch = LedgerPatch.model_validate(
        {
            "operations": [
                {
                    "type": "add_event",
                    "kind": "foreshadow",
                    "description": "老周假死",
                    "related": ["老周"],
                    "keywords": ["老周"],
                    "evidence": _evidence(),
                },
                {
                    "type": "add_fact",
                    "subject_name": "苏眠",
                    "predicate": "状态",
                    "value": "已死亡",
                    "evidence": _evidence(entry="苏眠｜状态：存活"),
                },
            ],
            "summary": "假死伏笔",
        }
    )
    parsed = {
        "facts": [
            {
                "subject_type": "character",
                "subject_name": "老周",
                "predicate": "status",
                "value": "活着",
                "confidence": "fact",
            },
            {
                "subject_type": "character",
                "subject_name": "苏眠",
                "predicate": "状态",
                "value": "存活",
                "confidence": "fact",
            },
            {
                "subject_type": "character",
                "subject_name": "林默",
                "predicate": "location",
                "value": "旧书店",
                "confidence": "fact",
            },
        ]
    }
    filtered, dropped = filter_extraction_for_patch(parsed, patch)
    assert dropped == 2
    assert [item["subject_name"] for item in filtered["facts"]] == ["林默"]
    assert parsed["facts"][0]["subject_name"] == "老周"


def test_patch_hash_and_committed_marker_roundtrip(db_session: Session) -> None:
    project, root, current, path = _setup(db_session)
    patch = LedgerPatch.model_validate(
        {
            "operations": [
                {
                    "type": "framing",
                    "description": "不可靠叙述",
                    "evidence": _evidence(),
                }
            ],
            "summary": "一次性写法",
        }
    )
    digest = patch_hash(patch)
    assert digest == patch_hash(
        LedgerPatch.model_validate(patch.model_dump(mode="json"))
    )

    save_committed_patch(db_session, current.id, patch, digest)
    db_session.commit()
    loaded = load_committed_patch(db_session, current.id)
    assert loaded is not None
    assert loaded.summary == "一次性写法"
    assert patch_hash(loaded) == digest

    clear_committed_patch(db_session, current.id)
    db_session.commit()
    assert load_committed_patch(db_session, current.id) is None


def test_find_unapplied_patch_events_is_conservative() -> None:
    def event_patch(keywords: list[str], related: list[str]) -> LedgerPatch:
        return LedgerPatch.model_validate(
            {
                "operations": [
                    {
                        "type": "add_event",
                        "kind": "foreshadow",
                        "description": "断剑来历的伏笔",
                        "keywords": keywords,
                        "related": related,
                        "evidence": _evidence(),
                    }
                ]
            }
        )

    patch = event_patch(["断剑", "来历"], ["老周"])
    assert find_unapplied_patch_events("林默把断剑收进抽屉。", patch) == []
    assert find_unapplied_patch_events("老周推门进来。", patch) == []
    missing = find_unapplied_patch_events("林默擦杯子。", patch)
    assert len(missing) == 1
    assert missing[0]["description"] == "断剑来历的伏笔"
    assert missing[0]["related"] == ["老周"]
    assert missing[0]["keywords"] == ["断剑", "来历"]

    # 没有 keywords/related 时无法验证，保守跳过；纯 framing 也跳过。
    assert find_unapplied_patch_events("无关正文", event_patch([], [])) == []
    framing = LedgerPatch.model_validate(
        {
            "operations": [
                {
                    "type": "framing",
                    "description": "不可靠叙述",
                    "evidence": _evidence(),
                }
            ],
            "allow_conflicts": [
                {"rule_id": "ledger.dead_character", "entity": "老周"}
            ],
        }
    )
    assert find_unapplied_patch_events("无关正文", framing) == []


def test_clear_committed_patch_if_matches_only_own_hash(
    db_session: Session,
) -> None:
    project, root, current, path = _setup(db_session)
    patch = LedgerPatch.model_validate(
        {
            "operations": [
                {
                    "type": "framing",
                    "description": "不可靠叙述",
                    "evidence": _evidence(),
                }
            ],
            "summary": "一次性写法",
        }
    )
    digest = patch_hash(patch)
    save_committed_patch(db_session, current.id, patch, digest)
    db_session.commit()

    # 不是自己的 hash：不动。
    assert (
        clear_committed_patch_if_matches(
            db_session, current.id, "another-patch-hash"
        )
        is False
    )
    db_session.commit()
    assert load_committed_patch(db_session, current.id) is not None

    # 自己的 hash：清除。
    assert (
        clear_committed_patch_if_matches(db_session, current.id, digest) is True
    )
    db_session.commit()
    assert load_committed_patch(db_session, current.id) is None


def test_cleanup_orphan_committed_patches(db_session: Session) -> None:
    project, root, current, path = _setup(db_session)
    patch = LedgerPatch.model_validate(
        {
            "operations": [
                {
                    "type": "framing",
                    "description": "不可靠叙述",
                    "evidence": _evidence(),
                }
            ]
        }
    )
    digest = patch_hash(patch)
    save_committed_patch(db_session, current.id, patch, digest)
    save_committed_patch(db_session, "missing-node-id", patch, digest)
    db_session.commit()

    removed = cleanup_orphan_committed_patches(db_session)
    db_session.commit()
    assert removed == 1
    assert load_committed_patch(db_session, current.id) is not None
    assert load_committed_patch(db_session, "missing-node-id") is None


def test_operation_models_are_discriminated() -> None:
    patch = LedgerPatch.model_validate(
        {
            "operations": [
                {
                    "type": "framing",
                    "description": "幻觉",
                    "evidence": _evidence(),
                }
            ]
        }
    )
    assert isinstance(patch.operations[0], FramingOperation)
    assert isinstance(
        AddEventOperation.model_validate(
            {
                "type": "add_event",
                "description": "伏笔",
                "evidence": _evidence(),
            }
        ),
        AddEventOperation,
    )
    assert isinstance(
        AddFactOperation.model_validate(
            {
                "type": "add_fact",
                "subject_name": "老周",
                "predicate": "状态",
                "value": "活着",
                "evidence": _evidence(),
            }
        ),
        AddFactOperation,
    )
    assert isinstance(
        SupersedeFactOperation.model_validate(
            {"type": "supersede_fact", "target_fact_id": "x", "evidence": _evidence()}
        ),
        SupersedeFactOperation,
    )
    assert isinstance(
        UpdateKnownByOperation.model_validate(
            {
                "type": "update_known_by",
                "relation_id": "x",
                "known_by": {"林默": True},
                "evidence": _evidence(),
            }
        ),
        UpdateKnownByOperation,
    )
    assert isinstance(AllowedConflict.model_validate(
        {"rule_id": "ledger.dead_character", "entity": "老周"}
    ), AllowedConflict)
    assert isinstance(
        PatchEvidence.model_validate(_evidence()), PatchEvidence
    )