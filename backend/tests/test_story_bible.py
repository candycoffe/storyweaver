"""故事事实 12.13：重新规划 / 同步正文 / 冲突审计 / retcon 版本。"""

from __future__ import annotations

import json
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.llm.base import LLMResult
from app.llm.style_contract import render_story_facts
from app.models import LLMCall, NarrativeFact, Node, Project
from app.schemas import GenerationSettings


class ScriptedProvider:
    """按测试指定 payload 返回 JSON，并记录每次 prompt。"""

    name = "scripted"
    model = "scripted"

    def __init__(self, payload: dict[str, Any] | list[Any]) -> None:
        self.payload = payload
        self.calls: list[dict[str, str]] = []

    def generate_text(
        self, *, system: str, user: str, max_tokens: int, **kwargs: Any
    ) -> LLMResult:
        self.calls.append({"task": "text", "system": system, "user": user})
        return LLMResult(text="x", model=self.model)

    def generate_json(
        self, *, system: str, user: str, max_tokens: int, task: str, **kwargs: Any
    ) -> LLMResult:
        self.calls.append({"task": task, "system": system, "user": user})
        return LLMResult(
            text=json.dumps(self.payload, ensure_ascii=False),
            model=self.model,
        )


def _use_provider(monkeypatch: pytest.MonkeyPatch, payload: dict[str, Any]) -> ScriptedProvider:
    provider = ScriptedProvider(payload)
    monkeypatch.setattr(
        "app.routers.projects.build_provider", lambda settings: provider
    )
    return provider


class SequencedProvider(ScriptedProvider):
    """按调用顺序返回不同 payload；用于补全重试用例。"""

    def __init__(self, payloads: list[dict[str, Any]]) -> None:
        self.payloads = payloads
        self.calls: list[dict[str, str]] = []
        self._index = 0

    def generate_json(
        self, *, system: str, user: str, max_tokens: int, task: str, **kwargs: Any
    ) -> LLMResult:
        self.calls.append({"task": task, "system": system, "user": user})
        index = min(self._index, len(self.payloads) - 1)
        self._index += 1
        return LLMResult(
            text=json.dumps(self.payloads[index], ensure_ascii=False),
            model=self.model,
        )


def _use_sequenced_provider(
    monkeypatch: pytest.MonkeyPatch, payloads: list[dict[str, Any]]
) -> SequencedProvider:
    provider = SequencedProvider(payloads)
    monkeypatch.setattr(
        "app.routers.projects.build_provider", lambda settings: provider
    )
    return provider


def _create_project(
    client: TestClient,
    *,
    title: str = "雨夜书店",
    inspiration: str = "一本不该存在的书",
    theme: str = "记忆与选择",
) -> dict[str, Any]:
    response = client.post(
        "/api/v1/projects",
        json={"title": title, "inspiration": inspiration, "theme": theme},
    )
    assert response.status_code == 201, response.text
    return response.json()


def _set_bible(client: TestClient, project_id: str, **fields: str) -> dict[str, Any]:
    response = client.patch(
        f"/api/v1/projects/{project_id}",
        json={"story_bible": fields},
    )
    assert response.status_code == 200, response.text
    return response.json()


def _add_path(
    session: Session,
    project_id: str,
    specs: list[tuple[str, str, str]],
) -> list[Node]:
    """直接建一条当前路径；返回节点顺序。"""
    project = session.get(Project, project_id)
    assert project is not None
    parent: Node | None = None
    nodes: list[Node] = []
    for index, (title, summary, content) in enumerate(specs):
        node = Node(
            project_id=project_id,
            parent_id=parent.id if parent else None,
            title=title,
            summary=summary,
            content=content,
            status="selected",
            order_index=index,
        )
        session.add(node)
        session.flush()
        if parent is not None:
            parent.selected_child_id = node.id
        parent = node
        nodes.append(node)
    project.active_node_id = nodes[-1].id
    session.commit()
    return nodes


def test_manual_save_without_content_does_not_call_model(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, db_session: Session
) -> None:
    project = _create_project(client)

    def _fail(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("无正文手动保存不应调用模型")

    monkeypatch.setattr("app.routers.projects.build_provider", _fail)
    response = client.patch(
        f"/api/v1/projects/{project['id']}",
        json={
            "story_bible": {
                "logline": "手写梗概",
                "characters": "手写人物",
                "world": "手写世界",
                "tone": "克制",
                "rules": "手写规则",
                "ending_direction": "手写结局",
            },
            "story_bible_meta": {
                "planned_fields": [],
                "retcon_fields": [],
                "last_audited_at": None,
            },
        },
    )
    assert response.status_code == 200, response.text
    assert response.json()["story_bible"]["logline"] == "手写梗概"
    assert db_session.scalars(select(LLMCall)).all() == []


def test_plan_prompt_only_reads_title_inspiration_constraints_reference(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, db_session: Session
) -> None:
    project = _create_project(client)
    _set_bible(
        client,
        project["id"],
        logline="旧梗概XYZ",
        characters="旧人物XYZ",
    )
    _add_path(db_session, project["id"], [("旧节点", "旧事件", "旧正文XYZ")])
    provider = _use_provider(
        monkeypatch,
        {
            "logline": "新梗概",
            "characters": "新人物",
            "world": "新世界",
            "tone": "新基调",
            "rules": "新规则",
            "ending_direction": "新结局",
        },
    )

    response = client.post(
        f"/api/v1/projects/{project['id']}/story-bible:generate",
        json={
            "mode": "plan",
            "settings": {
                "constraints": "不新增主要人物",
                "reference_text": "内容素材XYZ",
            },
        },
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert set(body["story_bible"]) == {
        "logline",
        "characters",
        "world",
        "tone",
        "rules",
        "ending_direction",
    }
    prompt = provider.calls[-1]["user"]
    assert "雨夜书店" in prompt
    assert "一本不该存在的书" in prompt
    assert "不新增主要人物" in prompt
    assert "内容素材XYZ" in prompt
    for hidden in ("记忆与选择", "旧梗概XYZ", "旧人物XYZ", "旧正文XYZ", "旧事件"):
        assert hidden not in prompt


def test_plan_requires_title_and_inspiration(client: TestClient) -> None:
    created = client.post(
        "/api/v1/projects", json={"title": "只有标题", "inspiration": None}
    )
    assert created.status_code == 201, created.text
    project_id = created.json()["id"]

    response = client.post(
        f"/api/v1/projects/{project_id}/story-bible:generate",
        json={"mode": "plan"},
    )
    assert response.status_code == 422
    assert (
        response.json()["error"]["code"]
        == "STORY_BIBLE_TITLE_INSPIRATION_REQUIRED"
    )


def _full_plan_payload(**overrides: str) -> dict[str, str]:
    payload = {
        "logline": "新梗概",
        "characters": "新人物",
        "world": "新世界",
        "tone": "新基调",
        "rules": "新规则",
        "ending_direction": "新结局",
    }
    payload.update(overrides)
    return payload


def test_plan_prompt_requires_all_fields_non_empty(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = _create_project(client)
    provider = _use_provider(monkeypatch, _full_plan_payload())
    response = client.post(
        f"/api/v1/projects/{project['id']}/story-bible:generate",
        json={"mode": "plan"},
    )
    assert response.status_code == 200, response.text
    prompt = provider.calls[-1]["user"]
    assert "六个字段都必须有非空内容" in prompt
    assert "不得留空" in prompt
    assert "只写环境、社会背景" in prompt


def test_plan_repairs_empty_fields_once(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = _create_project(client)
    provider = _use_sequenced_provider(
        monkeypatch,
        [
            _full_plan_payload(rules=""),
            _full_plan_payload(rules="补全后的规则"),
        ],
    )
    response = client.post(
        f"/api/v1/projects/{project['id']}/story-bible:generate",
        json={"mode": "plan"},
    )
    assert response.status_code == 200, response.text
    assert response.json()["story_bible"]["rules"] == "补全后的规则"
    assert len(provider.calls) == 2
    assert "补全要求" in provider.calls[1]["user"]
    assert "rules" in provider.calls[1]["user"]
    assert provider.calls[1]["task"] == "story_bible"


def test_plan_rejects_empty_fields_after_repair(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = _create_project(client)
    provider = _use_sequenced_provider(
        monkeypatch,
        [
            _full_plan_payload(rules=""),
            _full_plan_payload(rules=""),
        ],
    )
    response = client.post(
        f"/api/v1/projects/{project['id']}/story-bible:generate",
        json={"mode": "plan"},
    )
    assert response.status_code == 502
    error = response.json()["error"]
    assert error["code"] == "STORY_BIBLE_EMPTY_FIELDS"
    assert error["fields"] == ["rules"]
    assert len(provider.calls) == 2


def test_sync_rejects_old_fixture_with_fabricated_body_evidence(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, db_session: Session
) -> None:
    project = _create_project(client)
    _set_bible(
        client,
        project["id"],
        logline="旧梗概",
        characters="旧人物",
        world="",
        tone="旧基调",
        rules="",
        ending_direction="旧结局",
    )
    _add_path(
        db_session,
        project["id"],
        [("第一章", "守夜人出现", "守夜人在雨夜出现，顺手关掉了店灯。")],
    )
    provider = _use_provider(
        monkeypatch,
        {
            "additions": {
                "characters": "新增人物：守夜人。",
                "world": "新增世界：墙上的钟停在午夜。",
                "rules": "新增规则：午夜不能开灯。",
                "logline": "正文新梗概",
                "tone": "正文新基调",
                "ending_direction": "正文新结局",
            },
            "evidence": {
                "characters": "守夜人在雨夜出现",
                "world": "墙上的钟停在午夜",
                "rules": "午夜不能开灯",
                "logline": "正文新梗概",
                "tone": "正文新基调",
                "ending_direction": "正文新结局",
            },
            "no_changes": False,
        },
    )

    response = client.post(f"/api/v1/projects/{project['id']}/story-bible:sync")
    assert response.status_code == 200, response.text
    body = response.json()
    assert set(body["additions"]) == {"characters"}
    assert body["additions"]["characters"] == "旧人物\n新增人物：守夜人。"
    assert "world" not in body["additions"] and "rules" not in body["additions"]
    assert set(body["evidence"]) == {"characters"}
    assert body["no_changes"] is False
    assert body["chapter_count"] == 1
    assert body["content_chars"] == len("守夜人在雨夜出现，顺手关掉了店灯。")

    prompt = provider.calls[-1]["user"]
    assert "雨夜书店" not in prompt
    assert "一本不该存在的书" not in prompt
    assert "记忆与选择" not in prompt
    assert "旧人物" in prompt
    assert "守夜人在雨夜出现" in prompt


def test_sync_only_appends_and_keeps_old_values(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, db_session: Session
) -> None:
    project = _create_project(client)
    _set_bible(
        client,
        project["id"],
        logline="旧梗概",
        characters="旧人物",
        world="",
        tone="旧基调",
        rules="",
        ending_direction="旧结局",
    )
    _add_path(
        db_session,
        project["id"],
        [("第一章", "守夜人出现", "守夜人在雨夜出现，顺手关掉了店灯。墙上的钟停在午夜。午夜不能开灯。")],
    )
    provider = _use_provider(
        monkeypatch,
        {
            "additions": {
                "characters": "新增人物：守夜人。",
                "world": "新增世界：墙上的钟停在午夜。",
                "rules": "新增规则：午夜不能开灯。",
                "logline": "正文新梗概",
                "tone": "正文新基调",
                "ending_direction": "正文新结局",
            },
            "evidence": {
                "characters": "守夜人在雨夜出现",
                "world": "墙上的钟停在午夜",
                "rules": "午夜不能开灯",
                "logline": "正文新梗概",
                "tone": "正文新基调",
                "ending_direction": "正文新结局",
            },
            "no_changes": False,
        },
    )

    response = client.post(f"/api/v1/projects/{project['id']}/story-bible:sync")
    assert response.status_code == 200, response.text
    body = response.json()
    assert set(body["additions"]) == {"characters", "world", "rules"}
    assert body["additions"]["characters"] == "旧人物\n新增人物：守夜人。"
    assert body["additions"]["world"] == "新增世界：墙上的钟停在午夜。"
    assert body["additions"]["rules"] == "新增规则：午夜不能开灯。"
    assert set(body["evidence"]) == {"characters", "world", "rules"}
    assert body["no_changes"] is False
    assert body["chapter_count"] == 1
    assert body["content_chars"] == len("守夜人在雨夜出现，顺手关掉了店灯。墙上的钟停在午夜。午夜不能开灯。")

    prompt = provider.calls[-1]["user"]
    assert "雨夜书店" not in prompt
    assert "一本不该存在的书" not in prompt
    assert "记忆与选择" not in prompt
    assert "旧人物" in prompt
    assert "守夜人在雨夜出现" in prompt


@pytest.mark.parametrize(
    ("additions", "evidence"),
    [
        ({}, {}),
        ({"characters": "旧人物"}, {"characters": "旧人物"}),
        ({"world": ""}, {"world": ""}),
    ],
)
def test_sync_no_changes_reports_without_application(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    db_session: Session,
    additions: dict[str, str],
    evidence: dict[str, str],
) -> None:
    project = _create_project(client)
    _set_bible(client, project["id"], characters="旧人物")
    _add_path(db_session, project["id"], [("第一章", "测试事件", "测试正文")])
    _use_provider(
        monkeypatch,
        {"additions": additions, "evidence": evidence, "no_changes": False},
    )

    response = client.post(f"/api/v1/projects/{project['id']}/story-bible:sync")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["no_changes"] is True
    assert body["additions"] == {}
    assert body["evidence"] == {}


def test_sync_never_fills_ending_direction(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, db_session: Session
) -> None:
    project = _create_project(client)
    _set_bible(client, project["id"], ending_direction="")
    _add_path(db_session, project["id"], [("第一章", "事件", "正文没有写结局")])
    _use_provider(
        monkeypatch,
        {
            "additions": {"ending_direction": "模型擅自补的结局"},
            "evidence": {"ending_direction": "正文没有写结局"},
            "no_changes": False,
        },
    )

    response = client.post(f"/api/v1/projects/{project['id']}/story-bible:sync")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["no_changes"] is True
    assert body["additions"] == {}


def test_sync_budget_keeps_all_summaries_and_recent_chapters(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, db_session: Session
) -> None:
    project = _create_project(client)
    marker = "唯一正文标记"
    specs = [
        (f"第{i}章", f"摘要{i}", f"{marker}{i}" + "甲" * (2000 - len(f"{marker}{i}")))
        for i in range(1, 7)
    ]
    _add_path(db_session, project["id"], specs)
    provider = _use_provider(
        monkeypatch,
        {"additions": {}, "evidence": {}, "no_changes": True},
    )

    response = client.post(f"/api/v1/projects/{project['id']}/story-bible:sync")
    assert response.status_code == 200, response.text
    prompt = provider.calls[-1]["user"]
    for index in range(1, 7):
        assert f"摘要{index}" in prompt
    for index in (1, 4, 5, 6):
        assert f"{marker}{index}" in prompt
    for index in (2, 3):
        assert f"{marker}{index}" not in prompt


def test_sync_requires_current_content(client: TestClient) -> None:
    project = _create_project(client)
    response = client.post(f"/api/v1/projects/{project['id']}/story-bible:sync")
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "STORY_BIBLE_CONTENT_REQUIRED"


def test_audit_only_audits_changed_fields(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, db_session: Session
) -> None:
    project = _create_project(client)
    _set_bible(
        client,
        project["id"],
        logline="旧梗概唯一",
        characters="旧人物唯一",
        tone="旧基调唯一",
        rules="旧规则唯一",
    )
    nodes = _add_path(
        db_session, project["id"], [("第一章", "事件", "正文证据：新人物登场。")]
    )
    provider = _use_provider(
        monkeypatch,
        {
            "fields": [
                {
                    "field": "characters",
                    "verdict": "no_conflict",
                    "reason": "正文没有直接矛盾",
                    "evidence": "新人物登场",
                    "evidence_node_id": nodes[0].id,
                    "suggested_value": None,
                }
            ]
        },
    )

    response = client.post(
        f"/api/v1/projects/{project['id']}/story-bible:audit",
        json={
            "changed_fields": {
                "characters": "新人物",
                # 与旧值相同：即使客户端传了，也不应进入审计 prompt。
                "tone": "旧基调唯一",
            }
        },
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["has_conflict"] is False
    assert len(body["fields"]) == 1
    assert body["fields"][0]["field"] == "characters"
    assert body["fields"][0]["verdict"] == "no_conflict"
    assert body["audited_at"].endswith("Z")

    prompt = provider.calls[-1]["user"]
    assert "旧人物唯一" in prompt
    assert "新人物" in prompt
    assert "旧梗概唯一" not in prompt
    assert "旧规则唯一" not in prompt
    assert "旧基调唯一" not in prompt


def test_audit_parses_all_verdicts_and_evidence(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, db_session: Session
) -> None:
    project = _create_project(client)
    nodes = _add_path(
        db_session,
        project["id"],
        [
            ("第一章", "旧事件", "正文证据：老周其实没死。"),
            ("第二章", "当前事件", "正文证据：林默已经知道真相。"),
        ],
    )
    current = nodes[-1]
    _use_provider(
        monkeypatch,
        {
            "fields": [
                {
                    "field": "logline",
                    "verdict": "no_conflict",
                    "reason": "不冲突",
                },
                {
                    "field": "characters",
                    "verdict": "text_wins",
                    "reason": "正文写了老周没死",
                    "evidence": "正文证据：老周其实没死。",
                    "evidence_node_id": nodes[0].id,
                    "suggested_value": "老周没死，只是失踪。",
                },
                {
                    "field": "world",
                    "verdict": "retcon",
                    "reason": "世界规则从当前节点改变",
                    "evidence": "正文证据：林默已经知道真相。",
                    "evidence_node_id": current.id,
                },
                {
                    "field": "rules",
                    "verdict": "plan",
                    "reason": "这是后续计划",
                    "evidence": "正文证据：林默已经知道真相。",
                    "evidence_node_id": current.id,
                },
                {
                    "field": "tone",
                    "verdict": "uncertain",
                    "reason": "证据不足",
                    "evidence": "正文证据：林默已经知道真相。",
                    "evidence_node_id": current.id,
                },
            ]
        },
    )

    response = client.post(
        f"/api/v1/projects/{project['id']}/story-bible:audit",
        json={
            "changed_fields": {
                "logline": "新梗概",
                "characters": "老周死了",
                "world": "新世界",
                "rules": "新规则",
                "tone": "新基调",
            }
        },
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["has_conflict"] is True
    by_field = {item["field"]: item for item in body["fields"]}
    assert set(by_field) == {"logline", "characters", "world", "rules", "tone"}
    assert by_field["characters"]["verdict"] == "text_wins"
    assert by_field["characters"]["suggested_value"] == "老周没死，只是失踪。"
    assert by_field["characters"]["evidence_node_id"] == nodes[0].id
    assert by_field["characters"]["evidence_node_title"] == "第一章"
    assert by_field["world"]["verdict"] == "retcon"
    assert by_field["world"]["suggested_value"] is None
    assert by_field["rules"]["verdict"] == "plan"
    assert by_field["tone"]["verdict"] == "uncertain"


def test_audit_without_changed_fields_skips_model(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, db_session: Session
) -> None:
    project = _create_project(client)
    _add_path(db_session, project["id"], [("第一章", "事件", "正文")])

    def _fail(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("没有改动字段不应调用模型")

    monkeypatch.setattr("app.routers.projects.build_provider", _fail)
    response = client.post(
        f"/api/v1/projects/{project['id']}/story-bible:audit",
        json={"changed_fields": {}},
    )
    assert response.status_code == 200, response.text
    assert response.json()["fields"] == []
    assert response.json()["has_conflict"] is False


def test_no_conflict_and_text_wins_values_can_be_saved(
    client: TestClient, db_session: Session
) -> None:
    project = _create_project(client)
    _set_bible(client, project["id"], characters="旧人物")

    response = client.patch(
        f"/api/v1/projects/{project['id']}",
        json={
            "story_bible": {"characters": "按正文修正后的人物"},
            "story_bible_meta": {"last_audited_at": "2026-11-29T12:00:00Z"},
        },
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["story_bible"]["characters"] == "按正文修正后的人物"
    assert body["story_bible_meta"]["last_audited_at"] == "2026-11-29T12:00:00Z"
    assert body["story_bible_meta"]["planned_fields"] == []


def test_plan_choice_marks_planned_fields_and_renders_as_plan(
    client: TestClient, db_session: Session
) -> None:
    project = _create_project(client)
    _set_bible(client, project["id"], characters="旧人物")
    _add_path(db_session, project["id"], [("第一章", "事件", "正文")])

    response = client.patch(
        f"/api/v1/projects/{project['id']}",
        json={
            "story_bible": {"characters": "第二部才会出现的新人物"},
            "story_bible_meta": {
                "planned_fields": ["characters"],
                "last_audited_at": "2026-11-29T12:00:00Z",
            },
        },
    )
    assert response.status_code == 200, response.text
    assert response.json()["story_bible_meta"]["planned_fields"] == ["characters"]
    assert response.json()["story_bible_meta"]["retcon_from_node"] is None

    db_session.expire_all()
    row = db_session.get(Project, project["id"])
    assert row is not None
    rendered = render_story_facts(row)
    assert "计划中，尚未发生" in rendered
    assert "第二部才会出现的新人物" in rendered


def test_retcon_writes_ledger_versions_and_meta(
    client: TestClient, db_session: Session
) -> None:
    project = _create_project(client)
    _set_bible(client, project["id"], characters="旧人物设定")
    nodes = _add_path(
        db_session,
        project["id"],
        [
            ("第一章", "旧事件", "旧正文"),
            ("第二章", "当前事件", "当前正文"),
        ],
    )
    current = nodes[-1]

    response = client.patch(
        f"/api/v1/projects/{project['id']}",
        json={
            "story_bible": {"characters": "新人物设定"},
            "story_bible_meta": {
                "planned_fields": ["characters"],
                "retcon_fields": ["characters"],
                "last_audited_at": "2026-11-29T12:00:00Z",
            },
        },
    )
    assert response.status_code == 200, response.text
    meta = response.json()["story_bible_meta"]
    assert meta["retcon_from_node"] == current.id
    assert meta["planned_fields"] == []

    db_session.expire_all()
    facts = db_session.scalars(
        select(NarrativeFact)
        .where(
            NarrativeFact.project_id == project["id"],
            NarrativeFact.subject_name == "故事事实·人物与关系",
        )
        .order_by(NarrativeFact.status)
    ).all()
    assert len(facts) == 2
    active = next(item for item in facts if item.status == "active")
    old = next(item for item in facts if item.status == "superseded")
    assert active.value == "新人物设定"
    assert active.valid_from_node == current.id
    assert active.valid_to_node is None
    assert old.value == "旧人物设定"
    assert old.valid_to_node == current.id


def test_story_bible_meta_defaults_are_exposed(client: TestClient) -> None:
    project = _create_project(client)
    assert project["story_bible_meta"] is None

    response = client.patch(
        f"/api/v1/projects/{project['id']}",
        json={"story_bible": {"tone": "克制"}},
    )
    assert response.status_code == 200


def test_plan_uses_only_constraints_field_not_presets_or_legacy_rules(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = _create_project(client)
    provider = _use_provider(
        monkeypatch,
        _full_plan_payload(),
    )
    response = client.post(
        f"/api/v1/projects/{project['id']}/story-bible:generate",
        json={
            "mode": "plan",
            "settings": {
                "presets": ["悬疑预设XYZ"],
                "constraints": "只用内容边界",
                "rules": "旧规则XYZ",
                "limits": "旧边界XYZ",
                "reference_text": "只用内容素材",
            },
        },
    )
    assert response.status_code == 200, response.text
    prompt = provider.calls[-1]["user"]
    assert "只用内容边界" in prompt
    assert "只用内容素材" in prompt
    assert "悬疑预设XYZ" not in prompt
    assert "旧规则XYZ" not in prompt
    assert "旧边界XYZ" not in prompt


def test_generation_settings_model_still_accepts_legacy_fields() -> None:
    settings = GenerationSettings(rules="旧规则", limits="旧边界")
    assert settings.rules == "旧规则"
    assert settings.limits == "旧边界"