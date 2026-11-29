"""方向预检 + 补丁 API + overlay 生成 + 保存事务 + 提取防误写。"""

from __future__ import annotations

import json
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.errors import AppError
from app.llm.base import LLMResult
from app.models import CharacterRelation, NarrativeEvent, NarrativeFact, Node, Project, SettingItem
from app.services import ledger
from app.services.ledger_patch import (
    LedgerPatch,
    load_committed_patch,
    patch_hash,
    save_committed_patch,
)

PROJECTS_URL = "/api/v1/projects"
NODES_URL = "/api/v1/nodes"


def _seed(
    session: Session,
) -> tuple[Project, Node, Node, NarrativeFact, CharacterRelation]:
    """建项目 + 根/当前节点 + 设定卡 + 死亡事实 + 演戏关系 + 伏笔。"""
    project = Project(title="方向补丁接口测试")
    session.add(project)
    session.commit()

    root = Node(
        project_id=project.id,
        title="01 旧书店",
        summary="旧书店打烊",
        status="selected",
        content="旧正文：雨还在下。",
    )
    session.add(root)
    session.commit()
    current = Node(
        project_id=project.id,
        parent_id=root.id,
        title="02 老周出现",
        summary="老周推门进来",
        status="selected",
        content="旧正文：雨还在下。",
    )
    session.add(current)
    session.commit()
    root.selected_child_id = current.id
    project.active_node_id = current.id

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

    dead, _, _ = ledger.write_fact(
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
    relation, _, _ = ledger.write_relation(
        session,
        project,
        root,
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
    return project, root, current, dead, relation


def _patch_payload(
    dead: NarrativeFact, relation: CharacterRelation, direction: str
) -> dict[str, Any]:
    evidence = {
        "direction_quote": direction,
        "ledger_entry": "老周｜状态：已死亡",
    }
    return {
        "operations": [
            {
                "type": "add_event",
                "kind": "foreshadow",
                "description": "老周假死伏笔",
                "related": ["老周"],
                "keywords": ["老周", "假死"],
                "state": "planned",
                "evidence": evidence,
            },
            {
                "type": "update_known_by",
                "relation_id": relation.id,
                "known_by": {"林默": True},
                "evidence": evidence,
            },
        ],
        "allow_conflicts": [
            {"rule_id": "ledger.dead_character", "entity": "老周"}
        ],
        "prompt_note": "只写老周出现，不解释原因。",
        "summary": "老周是假死伏笔，本次不按死亡冲突拦截。",
    }


class ConflictProvider:
    """按方向补丁测试需要返回固定冲突正文的 provider。"""

    name = "conflict"
    model = "conflict"

    def generate_text(
        self, *, system: str, user: str, max_tokens: int, **kwargs: Any
    ) -> LLMResult:
        return LLMResult(
            text="老周推门进来，站在柜台后面。", model=self.model
        )

    def generate_json(
        self, *, task: str, **kwargs: Any
    ) -> LLMResult:
        if task == "semantic_audit":
            return LLMResult(text='{"findings": []}', model=self.model)
        return LLMResult(text="{}", model=self.model)


def test_content_brief_returns_ledger_conflicts_and_skips_negation(
    client: TestClient, session_factory: sessionmaker
) -> None:
    with session_factory() as session:
        project, _, current, _dead, _relation = _seed(session)
        project_id, current_id = project.id, current.id

    response = client.post(
        f"{NODES_URL}/{current_id}/content:brief",
        json={"direction": "让老周推门进来"},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert any(
        item["rule_id"] == "ledger.dead_character"
        and item["entity"] == "老周"
        for item in body["ledger_conflicts"]
    )

    safe = client.post(
        f"{NODES_URL}/{current_id}/content:brief",
        json={"direction": "不要写老周推门进来"},
    )
    assert safe.status_code == 200, safe.text
    assert safe.json()["ledger_conflicts"] == []

    empty = client.post(
        f"{NODES_URL}/{current_id}/content:brief", json={}
    )
    assert empty.json()["ledger_conflicts"] == []
    assert project_id


def test_direction_patch_endpoint_fake_provider_returns_patch(
    client: TestClient, session_factory: sessionmaker
) -> None:
    with session_factory() as session:
        _, _, current, _dead, _relation = _seed(session)
        current_id = current.id

    response = client.post(
        f"{NODES_URL}/{current_id}/content:direction:patch",
        json={"direction": "让老周推门进来", "reason": "他是假死伏笔"},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "ok", body
    assert body["patch"]["operations"]
    assert body["patch"]["operations"][0]["type"] == "add_event"
    assert body["patch"]["summary"]
    assert body["patch_hash"]
    assert body["diff"]["allowed_conflicts"]

    # 没有冲突的方向不需要补丁。
    no_conflict = client.post(
        f"{NODES_URL}/{current_id}/content:direction:patch",
        json={"direction": "从雨声切入", "reason": "想要气氛"},
    )
    assert no_conflict.status_code == 200, no_conflict.text
    assert no_conflict.json()["status"] == "needs_fix"

    # 理由为空直接拒绝。
    empty_reason = client.post(
        f"{NODES_URL}/{current_id}/content:direction:patch",
        json={"direction": "让老周推门进来", "reason": ""},
    )
    assert empty_reason.status_code == 422


def test_direction_patch_degrades_when_model_fails_or_needs_fix(
    client: TestClient,
    session_factory: sessionmaker,
    monkeypatch,
) -> None:
    with session_factory() as session:
        _, _, current, _dead, _relation = _seed(session)
        current_id = current.id

    class DownProvider:
        name = "down"
        model = "down"

        def generate_json(self, **kwargs: Any) -> LLMResult:
            raise AppError(504, "LLM_TIMEOUT", "模型调用超时", True)

        def generate_text(self, **kwargs: Any) -> LLMResult:  # pragma: no cover
            return LLMResult(text="{}", model=self.model)

    monkeypatch.setattr(
        "app.routers.tree.build_provider", lambda settings: DownProvider()
    )
    down = client.post(
        f"{NODES_URL}/{current_id}/content:direction:patch",
        json={"direction": "让老周推门进来", "reason": "假死伏笔"},
    )
    assert down.status_code == 200, down.text
    assert down.json()["status"] == "needs_fix"
    assert "无法自动生成补丁" in down.json()["reason"]

    class NeedsFixProvider:
        name = "needs-fix"
        model = "needs-fix"

        def generate_json(self, **kwargs: Any) -> LLMResult:
            return LLMResult(
                text='{"status":"needs_fix","reason":"理由与冲突无关"}',
                model=self.model,
            )

        def generate_text(self, **kwargs: Any) -> LLMResult:  # pragma: no cover
            return LLMResult(text="{}", model=self.model)

    monkeypatch.setattr(
        "app.routers.tree.build_provider", lambda settings: NeedsFixProvider()
    )
    needs_fix = client.post(
        f"{NODES_URL}/{current_id}/content:direction:patch",
        json={"direction": "让老周推门进来", "reason": "今天天气不错"},
    )
    assert needs_fix.status_code == 200, needs_fix.text
    assert needs_fix.json()["status"] == "needs_fix"
    assert needs_fix.json()["reason"] == "理由与冲突无关"


def test_generate_preview_uses_overlay_for_both_context_and_conflicts(
    client: TestClient,
    session_factory: sessionmaker,
    monkeypatch,
) -> None:
    with session_factory() as session:
        _, _, current, dead, relation = _seed(session)
        current_id = current.id
        patch = _patch_payload(dead, relation, "让老周推门进来")

    monkeypatch.setattr(
        "app.routers.tree.build_provider", lambda settings: ConflictProvider()
    )

    without_patch = client.post(
        f"{NODES_URL}/{current_id}/content:generate",
        json={"preview": True, "direction": "让老周推门进来"},
    )
    assert without_patch.status_code == 200, without_patch.text
    assert without_patch.json()["quality"]["blocked"] is True
    assert without_patch.json()["conflicts"]

    with_patch = client.post(
        f"{NODES_URL}/{current_id}/content:generate",
        json={
            "preview": True,
            "direction": "让老周推门进来",
            "ledger_patch": patch,
        },
    )
    assert with_patch.status_code == 200, with_patch.text
    body = with_patch.json()
    assert body["quality"]["blocked"] is False
    assert body["conflicts"] == []
    assert body["ledger_patch"]["summary"]
    assert "【方向应用说明】" in body["direction_note"]
    overlay_block = next(
        block
        for block in body["context_manifest"]
        if block["id"] == "ledger_overlay"
    )
    assert overlay_block["temporary"] is True
    assert "只写老周出现" in overlay_block["label"] or overlay_block["chars"] > 0


def test_cancel_or_preview_does_not_write_patch_or_ledger(
    client: TestClient, session_factory: sessionmaker
) -> None:
    with session_factory() as session:
        project, _, current, dead, relation = _seed(session)
        current_id = current.id
        project_id = project.id
        patch = _patch_payload(dead, relation, "让老周推门进来")

    preview = client.post(
        f"{NODES_URL}/{current_id}/content:generate",
        json={
            "preview": True,
            "direction": "让老周推门进来",
            "ledger_patch": patch,
        },
    )
    assert preview.status_code == 200, preview.text

    with session_factory() as session:
        event = session.scalar(
            select(NarrativeEvent).where(
                NarrativeEvent.description == "老周假死伏笔"
            )
        )
        assert event is None
        relation_row = session.get(CharacterRelation, relation.id)
        assert "true" not in (relation_row.known_by_json or "")
        assert load_committed_patch(session, current_id) is None

    tree = client.get(f"{PROJECTS_URL}/{project_id}/tree").json()
    saved = next(item for item in tree["nodes"] if item["id"] == current_id)
    assert saved["content"] == "旧正文：雨还在下。"


def test_save_with_patch_commits_content_revision_and_ledger(
    client: TestClient, session_factory: sessionmaker
) -> None:
    with session_factory() as session:
        _, _, current, dead, relation = _seed(session)
        current_id = current.id
        patch = _patch_payload(dead, relation, "让老周推门进来")

    saved = client.patch(
        f"{NODES_URL}/{current_id}",
        json={
            "content": "老周推门进来，站在柜台后面。",
            "ledger_patch": patch,
        },
    )
    assert saved.status_code == 200, saved.text
    assert saved.json()["content"] == "老周推门进来，站在柜台后面。"

    revisions = client.get(f"{NODES_URL}/{current_id}/revisions").json()["revisions"]
    assert len(revisions) == 1
    assert revisions[0]["content"] == "旧正文：雨还在下。"

    with session_factory() as session:
        event = session.scalar(
            select(NarrativeEvent).where(
                NarrativeEvent.description == "老周假死伏笔"
            )
        )
        assert event is not None and event.state == "planned"
        relation_row = session.get(CharacterRelation, relation.id)
        assert "true" in (relation_row.known_by_json or "")
        # 12.12：默认 background 任务成功后清除提交标记。
        assert load_committed_patch(session, current_id) is None


def test_save_with_unapplied_patch_returns_review_without_writing(
    client: TestClient, session_factory: sessionmaker
) -> None:
    with session_factory() as session:
        project, _, current, dead, relation = _seed(session)
        current_id, project_id = current.id, project.id
        patch = _patch_payload(dead, relation, "让老周推门进来")

    saved = client.patch(
        f"{NODES_URL}/{current_id}",
        json={
            "content": "林默擦杯子，没有提到那个人。",
            "ledger_patch": patch,
        },
    )
    assert saved.status_code == 409, saved.text
    error = saved.json()["error"]
    assert error["code"] == "LEDGER_PATCH_NOT_APPLIED"
    assert error["events"][0]["description"] == "老周假死伏笔"
    assert error["events"][0]["related"] == ["老周"]

    tree = client.get(f"{PROJECTS_URL}/{project_id}/tree").json()
    saved_node = next(item for item in tree["nodes"] if item["id"] == current_id)
    assert saved_node["content"] == "旧正文：雨还在下。"
    with session_factory() as session:
        event = session.scalar(
            select(NarrativeEvent).where(
                NarrativeEvent.description == "老周假死伏笔"
            )
        )
        assert event is None
        assert load_committed_patch(session, current_id) is None


def test_save_with_unapplied_patch_cancel_writes_nothing(
    client: TestClient, session_factory: sessionmaker
) -> None:
    with session_factory() as session:
        project, _, current, dead, relation = _seed(session)
        current_id, project_id = current.id, project.id
        patch = _patch_payload(dead, relation, "让老周推门进来")

    saved = client.patch(
        f"{NODES_URL}/{current_id}",
        json={
            "content": "林默擦杯子，没有提到那个人。",
            "ledger_patch": patch,
            "patch_not_applied_action": "cancel",
        },
    )
    assert saved.status_code == 409, saved.text
    assert saved.json()["error"]["code"] == "LEDGER_PATCH_CANCELLED"

    tree = client.get(f"{PROJECTS_URL}/{project_id}/tree").json()
    saved_node = next(item for item in tree["nodes"] if item["id"] == current_id)
    assert saved_node["content"] == "旧正文：雨还在下。"
    with session_factory() as session:
        assert (
            session.scalar(
                select(NarrativeEvent).where(
                    NarrativeEvent.description == "老周假死伏笔"
                )
            )
            is None
        )


def test_save_with_unapplied_patch_can_still_register(
    client: TestClient, session_factory: sessionmaker
) -> None:
    with session_factory() as session:
        project, _, current, dead, relation = _seed(session)
        current_id, project_id = current.id, project.id
        relation_id = relation.id
        patch = _patch_payload(dead, relation, "让老周推门进来")

    saved = client.patch(
        f"{NODES_URL}/{current_id}",
        json={
            "content": "林默擦杯子，没有提到那个人。",
            "ledger_patch": patch,
            "patch_not_applied_action": "register",
        },
    )
    assert saved.status_code == 200, saved.text
    assert saved.json()["content"] == "林默擦杯子，没有提到那个人。"
    with session_factory() as session:
        event = session.scalar(
            select(NarrativeEvent).where(
                NarrativeEvent.description == "老周假死伏笔"
            )
        )
        assert event is not None
        relation_row = session.get(CharacterRelation, relation_id)
        assert "true" in (relation_row.known_by_json or "")
        assert load_committed_patch(session, current_id) is None


def test_save_with_unapplied_patch_discard_saves_content_only(
    client: TestClient, session_factory: sessionmaker
) -> None:
    with session_factory() as session:
        project, _, current, dead, relation = _seed(session)
        current_id, project_id = current.id, project.id
        relation_id = relation.id
        patch = _patch_payload(dead, relation, "让老周推门进来")

    saved = client.patch(
        f"{NODES_URL}/{current_id}",
        json={
            "content": "林默擦杯子，没有提到那个人。",
            "ledger_patch": patch,
            "patch_not_applied_action": "discard",
        },
    )
    assert saved.status_code == 200, saved.text
    assert saved.json()["content"] == "林默擦杯子，没有提到那个人。"
    with session_factory() as session:
        assert (
            session.scalar(
                select(NarrativeEvent).where(
                    NarrativeEvent.description == "老周假死伏笔"
                )
            )
            is None
        )
        relation_row = session.get(CharacterRelation, relation_id)
        assert "true" not in (relation_row.known_by_json or "")
        assert load_committed_patch(session, current_id) is None


def test_direction_patch_hash_roundtrips_on_save(
    client: TestClient, session_factory: sessionmaker
) -> None:
    with session_factory() as session:
        _, _, current, _dead, _relation = _seed(session)
        current_id = current.id

    patch_response = client.post(
        f"{NODES_URL}/{current_id}/content:direction:patch",
        json={"direction": "让老周推门进来", "reason": "他是假死伏笔"},
    )
    body = patch_response.json()
    assert body["status"] == "ok", body

    saved = client.patch(
        f"{NODES_URL}/{current_id}",
        json={
            "content": "老周推门进来，站在柜台后面。",
            "ledger_patch": body["patch"],
            "patch_hash": body["patch_hash"],
        },
    )
    assert saved.status_code == 200, saved.text


def test_save_rejects_bad_hash_and_unresolved_conflicts(
    client: TestClient, session_factory: sessionmaker
) -> None:
    with session_factory() as session:
        project, _, current, dead, relation = _seed(session)
        current_id = current.id
        project_id = project.id
        patch = _patch_payload(dead, relation, "让老周推门进来")

    bad_hash = client.patch(
        f"{NODES_URL}/{current_id}",
        json={
            "content": "老周推门进来，站在柜台后面。",
            "ledger_patch": patch,
            "patch_hash": "bad-hash",
        },
    )
    assert bad_hash.status_code == 422
    assert bad_hash.json()["error"]["code"] == "LEDGER_PATCH_HASH_MISMATCH"

    framing_only = {
        "operations": [
            {
                "type": "framing",
                "description": "老周只是幻觉",
                "evidence": {
                    "direction_quote": "让老周推门进来",
                    "ledger_entry": "老周｜状态：已死亡",
                },
            }
        ],
        "prompt_note": "写成幻觉。",
        "summary": "幻觉写法",
    }
    blocked = client.patch(
        f"{NODES_URL}/{current_id}",
        json={
            "content": "老周推门进来，站在柜台后面。",
            "ledger_patch": framing_only,
        },
    )
    assert blocked.status_code == 409
    assert blocked.json()["error"]["code"] == "CONTENT_CONFLICTS_UNRESOLVED"

    tree = client.get(f"{PROJECTS_URL}/{project_id}/tree")
    assert tree.status_code == 200
    saved = next(
        item for item in tree.json()["nodes"] if item["id"] == current_id
    )
    assert saved["content"] == "旧正文：雨还在下。"


def test_extract_reads_committed_patch_marker_and_keeps_death_fact(
    client: TestClient,
    session_factory: sessionmaker,
    monkeypatch,
) -> None:
    with session_factory() as session:
        project, _, current, dead, relation = _seed(session)
        current_id = current.id
        project_id = project.id
        patch = _patch_payload(dead, relation, "让老周推门进来")

    saved = client.patch(
        f"{NODES_URL}/{current_id}",
        json={
            "content": "老周推门进来，站在柜台后面。",
            "ledger_patch": patch,
        },
    )
    assert saved.status_code == 200, saved.text

    # 默认 background 任务成功后会清除标记；这里手动还原 12.11 的提交标记，
    # 单独验证旧 `ledger:extract` 读取标记时仍能防误写。
    with session_factory() as session:
        seeded = LedgerPatch.model_validate(patch)
        save_committed_patch(session, current_id, seeded, patch_hash(seeded))
        session.commit()

    captured: dict[str, str] = {}

    class ExtractionProvider:
        name = "extract"
        model = "extract"

        def generate_text(self, **kwargs: Any) -> LLMResult:  # pragma: no cover
            return LLMResult(text="{}", model=self.model)

        def generate_json(
            self, *, task: str, system: str, user: str, **kwargs: Any
        ) -> LLMResult:
            if task == "ledger_extraction":
                captured["user"] = user
                payload = {
                    "facts": [
                        {
                            "subject_type": "character",
                            "subject_name": "老周",
                            "predicate": "状态",
                            "value": "活着",
                            "confidence": "fact",
                            "evidence": "老周推门进来",
                        }
                    ],
                    "relations": [],
                    "events": [],
                }
                return LLMResult(
                    text=json.dumps(payload, ensure_ascii=False), model=self.model
                )
            return LLMResult(text="{}", model=self.model)

    monkeypatch.setattr(
        "app.llm.ledger_extraction.build_provider",
        lambda settings: ExtractionProvider(),
    )
    extracted = client.post(
        f"{PROJECTS_URL}/{project_id}/ledger:extract",
        json={"node_id": current_id},
    )
    assert extracted.status_code == 200, extracted.text
    body = extracted.json()
    assert body["counts"]["facts"]["skipped"] >= 1
    assert "已提交的方向补丁" in captured["user"]

    with session_factory() as session:
        active = session.scalars(
            select(NarrativeFact).where(
                NarrativeFact.project_id == project_id,
                NarrativeFact.subject_name == "老周",
                NarrativeFact.status == "active",
            )
        ).all()
        assert [fact.value for fact in active] == ["已死亡"]
        assert load_committed_patch(session, current_id) is None


def test_patch_schema_accepts_only_known_operation_types() -> None:
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        LedgerPatch.model_validate(
            {
                "operations": [
                    {"type": "delete_fact", "target_fact_id": "x"}
                ]
            }
        )