"""12.12 台账提取可靠性：两条保存通道、重试分类、空提取与任务表。"""

from __future__ import annotations

import json
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from app.errors import AppError
from app.llm.base import LLMResult
from app.models import (
    LLMCall,
    LedgerSyncJob,
    NarrativeFact,
    Node,
    NodeRevision,
    Project,
    utc_now_iso,
)
from app.services import ledger_sync
from app.services.ledger_patch import (
    LedgerPatch,
    load_committed_patch,
    patch_hash,
    save_committed_patch,
)

PROJECTS_URL = "/api/v1/projects"
NODES_URL = "/api/v1/nodes"

GATE_FACT: dict[str, Any] = {
    "facts": [
        {
            "subject_type": "character",
            "subject_name": "林默",
            "predicate": "location",
            "value": "旧书店",
            "confidence": "fact",
            "evidence": "林默在旧书店里擦杯子",
        }
    ],
    "relations": [],
    "events": [],
}
LONG_TEXT = "林默在旧书店里擦杯子。" * 30


class ScriptedProvider:
    """按队列返回结果；队列耗尽后重复 fallback。"""

    name = "scripted"
    model = "scripted"

    def __init__(self, *responses: Any) -> None:
        self.queue = list(responses)
        self.fallback = responses[-1] if responses else {"no_changes": True}
        self.calls = 0
        self.prompts: list[str] = []

    def _next(self) -> Any:
        if self.queue:
            return self.queue.pop(0)
        return self.fallback

    def generate_text(self, **_kwargs: Any) -> LLMResult:  # pragma: no cover
        return LLMResult(text="{}", model=self.model)

    def generate_json(
        self, *, task: str, system: str, user: str, **_kwargs: Any
    ) -> LLMResult:
        self.calls += 1
        self.prompts.append(user)
        response = self._next()
        if isinstance(response, Exception):
            raise response
        text = (
            response
            if isinstance(response, str)
            else json.dumps(response, ensure_ascii=False)
        )
        return LLMResult(text=text, model=self.model)


def install_provider(monkeypatch: pytest.MonkeyPatch, provider: ScriptedProvider) -> None:
    monkeypatch.setattr(
        "app.llm.ledger_extraction.build_provider",
        lambda _settings: provider,
    )


def make_project(client: TestClient) -> str:
    response = client.post(PROJECTS_URL, json={"title": "台账同步测试"})
    assert response.status_code == 201, response.text
    return response.json()["id"]


def make_node(
    client: TestClient, project_id: str, *, content: str | None = None
) -> dict[str, Any]:
    body: dict[str, Any] = {
        "title": "01 旧书店",
        "summary": "林默在旧书店擦杯子。",
    }
    if content is not None:
        body["content"] = content
    response = client.post(f"{PROJECTS_URL}/{project_id}/nodes", json=body)
    assert response.status_code == 201, response.text
    return response.json()


def save_node(
    client: TestClient, node_id: str, content: str, **extra: Any
):
    return client.patch(
        f"{NODES_URL}/{node_id}",
        json={"content": content, **extra},
    )


def get_jobs(client: TestClient, project_id: str) -> list[dict[str, Any]]:
    response = client.get(f"{PROJECTS_URL}/{project_id}/ledger:sync-jobs")
    assert response.status_code == 200, response.text
    return response.json()["jobs"]


def get_jobs_all(client: TestClient, project_id: str) -> list[dict[str, Any]]:
    response = client.get(
        f"{PROJECTS_URL}/{project_id}/ledger:sync-jobs",
        params={"include_finished": True},
    )
    assert response.status_code == 200, response.text
    return response.json()["jobs"]


def test_gate_success_writes_content_revision_and_ledger(
    client: TestClient, session_factory: sessionmaker, monkeypatch
) -> None:
    project_id = make_project(client)
    node = make_node(client, project_id, content="旧正文：雨还在下。")
    provider = ScriptedProvider(GATE_FACT)
    install_provider(monkeypatch, provider)

    saved = save_node(
        client,
        node["id"],
        "新正文：林默在旧书店里擦杯子。",
        ledger_sync="gate",
        idempotency_key="gate-ok",
    )
    assert saved.status_code == 200, saved.text
    body = saved.json()
    assert body["content"] == "新正文：林默在旧书店里擦杯子。"
    assert body["ledger_sync"]["status"] == "succeeded"
    assert body["ledger_sync"]["mode"] == "gate"
    assert body["ledger_sync"]["attempts"] == 1

    revisions = client.get(f"{NODES_URL}/{node['id']}/revisions").json()["revisions"]
    assert [item["content"] for item in revisions] == ["旧正文：雨还在下。"]

    ledger = client.get(f"{PROJECTS_URL}/{project_id}/ledger").json()
    assert [fact["subject_name"] for fact in ledger["facts"]] == ["林默"]

    with session_factory() as session:
        jobs = session.scalars(select(LedgerSyncJob)).all()
        assert len(jobs) == 1 and jobs[0].status == "succeeded"
        calls = session.scalars(
            select(LLMCall).where(LLMCall.endpoint == "ledger:extract")
        ).all()
        assert len(calls) == 1 and calls[0].status == "success"

    # 同一幂等键 + 同一载荷重复保存：返回已有结果，不重复写版本。
    duplicate = save_node(
        client,
        node["id"],
        "新正文：林默在旧书店里擦杯子。",
        ledger_sync="gate",
        idempotency_key="gate-ok",
    )
    assert duplicate.status_code == 200, duplicate.text
    assert duplicate.json()["content"] == "新正文：林默在旧书店里擦杯子。"
    assert duplicate.json()["ledger_sync"]["id"] == body["ledger_sync"]["id"]
    revisions = client.get(f"{NODES_URL}/{node['id']}/revisions").json()["revisions"]
    assert len(revisions) == 1


def test_gate_commits_patch_in_same_transaction_and_clears_marker(
    client: TestClient, session_factory: sessionmaker, monkeypatch
) -> None:
    project_id = make_project(client)
    node = make_node(client, project_id, content="旧正文")
    provider = ScriptedProvider(GATE_FACT)
    install_provider(monkeypatch, provider)
    patch = {
        "operations": [
            {
                "type": "add_event",
                "kind": "foreshadow",
                "description": "断剑来历的伏笔",
                "keywords": ["断剑", "来历"],
                "related": ["林默"],
                "state": "planned",
                "evidence": {
                    "direction_quote": "写一个断剑伏笔",
                    "ledger_entry": "暂无台账",
                },
            }
        ],
        "summary": "把断剑收进抽屉写成伏笔",
    }

    saved = save_node(
        client,
        node["id"],
        "林默在旧书店里擦杯子。林默把断剑收进抽屉，没有解释来历。",
        ledger_sync="gate",
        ledger_patch=patch,
    )
    assert saved.status_code == 200, saved.text
    assert saved.json()["ledger_sync"]["status"] == "succeeded"

    with session_factory() as session:
        from app.models import NarrativeEvent
        from app.services.ledger_patch import load_committed_patch

        event = session.scalar(
            select(NarrativeEvent).where(
                NarrativeEvent.description == "断剑来历的伏笔"
            )
        )
        assert event is not None
        # 12.12：gate 已内置提取，成功后不再保留提交标记。
        assert load_committed_patch(session, node["id"]) is None


ALIVE_FACT: dict[str, Any] = {
    "facts": [
        {
            "subject_type": "character",
            "subject_name": "林默",
            "predicate": "状态",
            "value": "活着",
            "confidence": "fact",
            "evidence": "林默推门出去",
        }
    ],
    "relations": [],
    "events": [],
}


def marker_patch_payload() -> dict[str, Any]:
    """旧补丁提交标记的固定内容；只新增一个与林默相关的事件。"""
    return {
        "operations": [
            {
                "type": "add_event",
                "kind": "foreshadow",
                "description": "旧补丁：林默的来历",
                "keywords": ["林默", "来历"],
                "related": ["林默"],
                "state": "planned",
                "evidence": {
                    "direction_quote": "写林默的来历",
                    "ledger_entry": "暂无台账",
                },
            }
        ],
        "summary": "旧补丁：林默的出场当作伏笔",
    }


def seed_committed_marker(
    session_factory: sessionmaker, node_id: str
) -> LedgerPatch:
    """模拟 12.11 保存留下的提交标记。"""
    patch = LedgerPatch.model_validate(marker_patch_payload())
    with session_factory() as session:
        save_committed_patch(session, node_id, patch, patch_hash(patch))
        session.commit()
    return patch


def active_fact_values(session_factory: sessionmaker, project_id: str) -> list[str]:
    with session_factory() as session:
        facts = session.scalars(
            select(NarrativeFact).where(
                NarrativeFact.project_id == project_id,
                NarrativeFact.subject_name == "林默",
                NarrativeFact.status == "active",
            )
        ).all()
        return [fact.value for fact in facts]


def test_gate_success_clears_marker_so_later_extract_ignores_patch(
    client: TestClient, session_factory: sessionmaker, monkeypatch
) -> None:
    project_id = make_project(client)
    node = make_node(client, project_id, content="旧正文")
    seed_committed_marker(session_factory, node["id"])
    provider = ScriptedProvider(GATE_FACT)
    install_provider(monkeypatch, provider)

    saved = save_node(
        client,
        node["id"],
        "林默在旧书店里擦杯子。林默把杯子放下。林默推门出去。",
        ledger_sync="gate",
        ledger_patch=marker_patch_payload(),
    )
    assert saved.status_code == 200, saved.text
    assert saved.json()["ledger_sync"]["status"] == "succeeded"
    with session_factory() as session:
        assert load_committed_patch(session, node["id"]) is None

    # 后续旧 ledger:extract 不再按旧补丁过滤「林默 状态：活着」。
    extract_provider = ScriptedProvider(ALIVE_FACT)
    monkeypatch.setattr(
        "app.llm.ledger_extraction.build_provider",
        lambda _settings: extract_provider,
    )
    extracted = client.post(
        f"{PROJECTS_URL}/{project_id}/ledger:extract",
        json={"node_id": node["id"]},
    )
    assert extracted.status_code == 200, extracted.text
    assert extracted.json()["counts"]["facts"]["created"] >= 1
    assert "活着" in active_fact_values(session_factory, project_id)


def test_gate_failure_keeps_committed_marker_for_retry(
    client: TestClient, session_factory: sessionmaker, monkeypatch
) -> None:
    project_id = make_project(client)
    node = make_node(client, project_id, content="旧正文")
    seed_committed_marker(session_factory, node["id"])
    provider = ScriptedProvider(
        AppError(504, "LLM_TIMEOUT", "模型调用超时", True)
    )
    install_provider(monkeypatch, provider)

    failed = save_node(
        client,
        node["id"],
        "林默的新正文不应落库。",
        ledger_sync="gate",
        ledger_patch=marker_patch_payload(),
    )
    assert failed.status_code == 502, failed.text
    with session_factory() as session:
        marker = load_committed_patch(session, node["id"])
        assert marker is not None
        assert marker.summary == marker_patch_payload()["summary"]


def test_background_success_clears_marker_so_later_extract_ignores_patch(
    client: TestClient, session_factory: sessionmaker, monkeypatch
) -> None:
    project_id = make_project(client)
    node = make_node(client, project_id, content="旧正文")
    seed_committed_marker(session_factory, node["id"])
    provider = ScriptedProvider(GATE_FACT)
    install_provider(monkeypatch, provider)

    saved = save_node(
        client,
        node["id"],
        "林默在旧书店里擦杯子。林默把杯子放下。林默推门出去。",
        ledger_sync="background",
        ledger_patch=marker_patch_payload(),
    )
    assert saved.status_code == 200, saved.text
    jobs = get_jobs_all(client, project_id)
    assert len(jobs) == 1 and jobs[0]["status"] == "succeeded"
    with session_factory() as session:
        assert load_committed_patch(session, node["id"]) is None

    extract_provider = ScriptedProvider(ALIVE_FACT)
    monkeypatch.setattr(
        "app.llm.ledger_extraction.build_provider",
        lambda _settings: extract_provider,
    )
    extracted = client.post(
        f"{PROJECTS_URL}/{project_id}/ledger:extract",
        json={"node_id": node["id"]},
    )
    assert extracted.status_code == 200, extracted.text
    assert extracted.json()["counts"]["facts"]["created"] >= 1
    assert "活着" in active_fact_values(session_factory, project_id)


def test_background_failure_keeps_marker_until_successful_retry(
    client: TestClient, session_factory: sessionmaker, monkeypatch
) -> None:
    project_id = make_project(client)
    node = make_node(client, project_id, content="旧正文")
    seed_committed_marker(session_factory, node["id"])
    provider = ScriptedProvider(
        AppError(504, "LLM_TIMEOUT", "模型调用超时", True)
    )
    install_provider(monkeypatch, provider)

    saved = save_node(
        client,
        node["id"],
        "林默在旧书店里擦杯子。林默把杯子放下。林默推门出去。",
        ledger_sync="background",
        ledger_patch=marker_patch_payload(),
    )
    assert saved.status_code == 200, saved.text
    jobs = get_jobs(client, project_id)
    assert len(jobs) == 1 and jobs[0]["status"] == "failed"
    with session_factory() as session:
        # 失败保留标记，等待用户重试。
        assert load_committed_patch(session, node["id"]) is not None

    provider.queue = [GATE_FACT]
    provider.fallback = GATE_FACT
    retried = client.post(
        f"{PROJECTS_URL}/{project_id}/ledger:sync-jobs/{jobs[0]['id']}:retry"
    )
    assert retried.status_code == 200, retried.text
    jobs_after = get_jobs_all(client, project_id)
    assert jobs_after[0]["status"] == "succeeded"
    with session_factory() as session:
        assert load_committed_patch(session, node["id"]) is None


def test_gate_timeout_then_success_on_second_attempt(
    client: TestClient, session_factory: sessionmaker, monkeypatch
) -> None:
    project_id = make_project(client)
    node = make_node(client, project_id, content="旧正文")
    provider = ScriptedProvider(
        AppError(504, "LLM_TIMEOUT", "模型调用超时", True), GATE_FACT
    )
    install_provider(monkeypatch, provider)

    saved = save_node(
        client, node["id"], "新正文：林默在旧书店里擦杯子。", ledger_sync="gate"
    )
    assert saved.status_code == 200, saved.text
    body = saved.json()
    assert body["ledger_sync"]["attempts"] == 2
    assert body["ledger_sync"]["status"] == "succeeded"
    # 超时重试原样重发，不套修复 prompt。
    assert "【修复要求】" not in provider.prompts[1]


def test_gate_bad_json_then_repair_succeeds(
    client: TestClient, session_factory: sessionmaker, monkeypatch
) -> None:
    project_id = make_project(client)
    node = make_node(client, project_id, content="旧正文")
    provider = ScriptedProvider("{不是 JSON", GATE_FACT)
    install_provider(monkeypatch, provider)

    saved = save_node(
        client, node["id"], "新正文：林默在旧书店里擦杯子。", ledger_sync="gate"
    )
    assert saved.status_code == 200, saved.text
    assert saved.json()["ledger_sync"]["attempts"] == 2
    assert "【修复要求】" in provider.prompts[1]
    with session_factory() as session:
        calls = session.scalars(
            select(LLMCall).where(LLMCall.endpoint == "ledger:extract")
        ).all()
        assert [call.status for call in calls] == ["error", "success"]


def test_gate_three_failures_does_not_write_content_but_keeps_llm_logs(
    client: TestClient, session_factory: sessionmaker, monkeypatch
) -> None:
    project_id = make_project(client)
    node = make_node(client, project_id, content="旧正文")
    provider = ScriptedProvider(
        AppError(504, "LLM_TIMEOUT", "模型调用超时", True)
    )
    install_provider(monkeypatch, provider)

    failed = save_node(
        client, node["id"], "新正文不应落库", ledger_sync="gate"
    )
    assert failed.status_code == 502, failed.text
    error = failed.json()["error"]
    assert error["code"] == "LEDGER_SYNC_FAILED"
    assert error["attempts"] == 3
    assert error["last_error_code"] == "LLM_TIMEOUT"
    assert error["last_error_message"] == "模型调用超时"
    assert error["retryable"] is True

    tree = client.get(f"{PROJECTS_URL}/{project_id}/tree").json()
    saved = next(item for item in tree["nodes"] if item["id"] == node["id"])
    assert saved["content"] == "旧正文"
    assert client.get(f"{NODES_URL}/{node['id']}/revisions").json()["revisions"] == []
    assert get_jobs_all(client, project_id) == []

    with session_factory() as session:
        # 失败尝试的 llm_calls 用独立 session 提交，不随业务事务回滚。
        calls = session.scalars(
            select(LLMCall).where(LLMCall.endpoint == "ledger:extract")
        ).all()
        assert len(calls) == 3
        assert all(call.status == "error" for call in calls)


def test_gate_auth_error_fails_fast_without_retry(
    client: TestClient, session_factory: sessionmaker, monkeypatch
) -> None:
    project_id = make_project(client)
    node = make_node(client, project_id, content="旧正文")
    provider = ScriptedProvider(
        AppError(502, "LLM_AUTH_ERROR", "模型鉴权失败", False)
    )
    install_provider(monkeypatch, provider)

    failed = save_node(
        client, node["id"], "新正文不应落库", ledger_sync="gate"
    )
    assert failed.status_code == 502, failed.text
    error = failed.json()["error"]
    assert error["code"] == "LEDGER_SYNC_FAILED"
    assert error["attempts"] == 1
    assert error["last_error_code"] == "LLM_AUTH_ERROR"
    assert error["retryable"] is False
    assert provider.calls == 1
    assert get_jobs_all(client, project_id) == []


def test_long_text_ambiguous_empty_extraction_is_partial(
    client: TestClient, session_factory: sessionmaker, monkeypatch
) -> None:
    project_id = make_project(client)
    node = make_node(client, project_id, content="旧正文")
    provider = ScriptedProvider(
        {"facts": [], "relations": [], "events": [], "no_changes": False}
    )
    install_provider(monkeypatch, provider)

    saved = save_node(client, node["id"], LONG_TEXT, ledger_sync="gate")
    assert saved.status_code == 200, saved.text
    body = saved.json()
    assert body["ledger_sync"]["status"] == "partial"
    assert body["ledger_sync"]["result"]["no_changes"] is False
    assert body["ledger_sync"]["result"]["accepted_empty"] is True
    ledger = client.get(f"{PROJECTS_URL}/{project_id}/ledger").json()
    assert ledger["facts"] == []


def test_no_changes_true_allows_empty_extraction(
    client: TestClient, monkeypatch
) -> None:
    project_id = make_project(client)
    node = make_node(client, project_id, content="旧正文")
    provider = ScriptedProvider(
        {
            "no_changes": True,
            "reason": "本章只是重复已有信息",
            "facts": [],
            "relations": [],
            "events": [],
        }
    )
    install_provider(monkeypatch, provider)

    saved = save_node(client, node["id"], LONG_TEXT, ledger_sync="gate")
    assert saved.status_code == 200, saved.text
    body = saved.json()
    assert body["ledger_sync"]["status"] == "succeeded"
    assert body["ledger_sync"]["result"]["no_changes"] is True


def test_gate_strict_schema_failure_writes_nothing(
    client: TestClient, session_factory: sessionmaker, monkeypatch
) -> None:
    project_id = make_project(client)
    node = make_node(client, project_id, content="旧正文")
    invalid = {
        "facts": [{"subject_name": "林默", "predicate": "location"}],
        "relations": [],
        "events": [],
    }
    provider = ScriptedProvider(invalid)
    install_provider(monkeypatch, provider)

    failed = save_node(client, node["id"], "新正文不应落库", ledger_sync="gate")
    assert failed.status_code == 502, failed.text
    error = failed.json()["error"]
    assert error["code"] == "LEDGER_SYNC_FAILED"
    assert error["attempts"] == 3
    assert error["last_error_code"] == "LLM_INVALID_SCHEMA"

    tree = client.get(f"{PROJECTS_URL}/{project_id}/tree").json()
    saved = next(item for item in tree["nodes"] if item["id"] == node["id"])
    assert saved["content"] == "旧正文"
    ledger = client.get(f"{PROJECTS_URL}/{project_id}/ledger").json()
    assert ledger["facts"] == []
    with session_factory() as session:
        assert session.scalar(select(func.count()).select_from(LedgerSyncJob)) == 0
        assert session.scalar(select(func.count()).select_from(NarrativeFact)) == 0


def test_background_partial_success_records_skipped(
    client: TestClient, session_factory: sessionmaker, monkeypatch
) -> None:
    project_id = make_project(client)
    node = make_node(client, project_id, content="旧正文")
    provider = ScriptedProvider(
        {
            "facts": [
                {
                    "subject_type": "character",
                    "subject_name": "林默",
                    "predicate": "location",
                    "value": "旧书店",
                    "confidence": "fact",
                    "evidence": "林默在旧书店里擦杯子",
                },
                # 缺 predicate/value：非严格模式跳过。
                {"subject_name": "坏条目"},
            ],
            "relations": [],
            "events": [],
        }
    )
    install_provider(monkeypatch, provider)

    saved = save_node(
        client,
        node["id"],
        "新正文：林默在旧书店里擦杯子。",
        ledger_sync="background",
    )
    assert saved.status_code == 200, saved.text
    assert saved.json()["content"] == "新正文：林默在旧书店里擦杯子。"

    jobs = get_jobs(client, project_id)
    assert len(jobs) == 1
    assert jobs[0]["status"] == "partial"
    assert jobs[0]["skipped"] == 1
    assert jobs[0]["attempts"] == 1
    ledger = client.get(f"{PROJECTS_URL}/{project_id}/ledger").json()
    assert [fact["subject_name"] for fact in ledger["facts"]] == ["林默"]


def test_background_failure_visible_and_manual_retry(
    client: TestClient, session_factory: sessionmaker, monkeypatch
) -> None:
    project_id = make_project(client)
    node = make_node(client, project_id, content="旧正文")
    provider = ScriptedProvider(
        AppError(504, "LLM_TIMEOUT", "模型调用超时", True)
    )
    install_provider(monkeypatch, provider)

    saved = save_node(
        client, node["id"], "新正文：林默在旧书店里擦杯子。", ledger_sync="background"
    )
    assert saved.status_code == 200, saved.text
    jobs = get_jobs(client, project_id)
    assert len(jobs) == 1
    assert jobs[0]["status"] == "failed"
    assert jobs[0]["attempts"] == 3
    assert jobs[0]["last_error_code"] == "LLM_TIMEOUT"

    provider.queue = [GATE_FACT]
    provider.fallback = GATE_FACT
    retried = client.post(
        f"{PROJECTS_URL}/{project_id}/ledger:sync-jobs/{jobs[0]['id']}:retry"
    )
    assert retried.status_code == 200, retried.text
    jobs_after = get_jobs_all(client, project_id)
    assert len(jobs_after) == 1
    assert jobs_after[0]["status"] == "succeeded"
    assert jobs_after[0]["attempts"] == 4
    ledger = client.get(f"{PROJECTS_URL}/{project_id}/ledger").json()
    assert [fact["subject_name"] for fact in ledger["facts"]] == ["林默"]


def test_idempotency_same_payload_returns_existing_job(
    client: TestClient, session_factory: sessionmaker, monkeypatch
) -> None:
    project_id = make_project(client)
    node = make_node(client, project_id, content="旧正文")
    provider = ScriptedProvider(GATE_FACT)
    install_provider(monkeypatch, provider)

    first = save_node(
        client,
        node["id"],
        "第一版正文",
        ledger_sync="background",
        idempotency_key="same-key",
    )
    assert first.status_code == 200, first.text
    second = save_node(
        client,
        node["id"],
        "第一版正文",
        ledger_sync="background",
        idempotency_key="same-key",
    )
    assert second.status_code == 200, second.text
    assert second.json()["content"] == "第一版正文"

    revisions = client.get(f"{NODES_URL}/{node['id']}/revisions").json()["revisions"]
    assert len(revisions) == 1
    with session_factory() as session:
        jobs = session.scalars(select(LedgerSyncJob)).all()
        assert len(jobs) == 1


def test_idempotency_different_payload_is_rejected(
    client: TestClient, session_factory: sessionmaker, monkeypatch
) -> None:
    project_id = make_project(client)
    node = make_node(client, project_id, content="旧正文")
    provider = ScriptedProvider(GATE_FACT)
    install_provider(monkeypatch, provider)

    first = save_node(
        client,
        node["id"],
        "第一版正文",
        ledger_sync="background",
        idempotency_key="same-key",
    )
    assert first.status_code == 200, first.text
    second = save_node(
        client,
        node["id"],
        "第二版正文",
        ledger_sync="background",
        idempotency_key="same-key",
    )
    assert second.status_code == 409, second.text
    assert second.json()["error"]["code"] == "IDEMPOTENCY_KEY_REUSED"

    revisions = client.get(f"{NODES_URL}/{node['id']}/revisions").json()["revisions"]
    assert len(revisions) == 1
    with session_factory() as session:
        assert session.scalar(select(func.count()).select_from(LedgerSyncJob)) == 1


def test_stale_job_hash_discards_result(
    client: TestClient, session_factory: sessionmaker, monkeypatch
) -> None:
    project_id = make_project(client)
    node_data = make_node(client, project_id)
    with session_factory() as session:
        node = session.get(Node, node_data["id"])
        assert node is not None
        node.content = "任务建立时的正文"
        job = ledger_sync.create_job(
            session,
            project_id=project_id,
            node_id=node.id,
            content_hash_value=ledger_sync.content_hash(node.content),
            mode="background",
        )
        session.commit()
        job_id = job.id

    # 模拟任务建立后另一条路径又保存了正文（直接改库，不经过取消旧任务的保存端点）。
    with session_factory() as session:
        node = session.get(Node, node_data["id"])
        assert node is not None
        node.content = "后来保存的新正文"
        session.commit()

    provider = ScriptedProvider(GATE_FACT)
    install_provider(monkeypatch, provider)
    ledger_sync.run_job(job_id, session_factory)

    with session_factory() as session:
        job = session.get(LedgerSyncJob, job_id)
        assert job is not None
        assert job.status == "cancelled"
        assert job.last_error_code == "LEDGER_SYNC_STALE"
        assert session.scalar(select(func.count()).select_from(NarrativeFact)) == 0
    assert provider.calls == 0


def test_stale_job_does_not_clear_newer_marker(
    client: TestClient, session_factory: sessionmaker, monkeypatch
) -> None:
    project_id = make_project(client)
    node_data = make_node(client, project_id, content="任务建立时的正文")
    with session_factory() as session:
        job = ledger_sync.create_job(
            session,
            project_id=project_id,
            node_id=node_data["id"],
            content_hash_value=ledger_sync.content_hash("任务建立时的正文"),
            mode="background",
            patch_hash_value="old-job-patch-hash",
        )
        session.commit()
        job_id = job.id

    newer_patch = seed_committed_marker(session_factory, node_data["id"])
    newer_digest = patch_hash(newer_patch)
    with session_factory() as session:
        node = session.get(Node, node_data["id"])
        assert node is not None
        node.content = "后来保存的新正文"
        session.commit()

    provider = ScriptedProvider(GATE_FACT)
    install_provider(monkeypatch, provider)
    ledger_sync.run_job(job_id, session_factory)

    with session_factory() as session:
        job = session.get(LedgerSyncJob, job_id)
        assert job is not None and job.status == "cancelled"
        assert job.last_error_code == "LEDGER_SYNC_STALE"
        marker = load_committed_patch(session, node_data["id"])
        assert marker is not None
        assert patch_hash(marker) == newer_digest


def test_cancelled_job_with_missing_node_clears_own_marker(
    client: TestClient, session_factory: sessionmaker, monkeypatch
) -> None:
    project_id = make_project(client)
    node_data = make_node(client, project_id, content="待同步正文")
    patch = seed_committed_marker(session_factory, node_data["id"])
    with session_factory() as session:
        job = ledger_sync.create_job(
            session,
            project_id=project_id,
            node_id=node_data["id"],
            content_hash_value=ledger_sync.content_hash("待同步正文"),
            mode="background",
            patch_hash_value=patch_hash(patch),
        )
        session.commit()
        job_id = job.id

    # 模拟节点行已消失但任务/标记仍在（正常删除会级联；这里用于验证兜底清理）。
    engine = session_factory.kw["bind"]
    raw = engine.raw_connection()
    try:
        raw.execute("PRAGMA foreign_keys=OFF")
        raw.execute("DELETE FROM nodes WHERE id = ?", (node_data["id"],))
        raw.commit()
    finally:
        raw.close()

    ledger_sync.run_job(job_id, session_factory)

    with session_factory() as session:
        job = session.get(LedgerSyncJob, job_id)
        assert job is not None and job.status == "cancelled"
        assert job.last_error_code == "LEDGER_NODE_DELETED"
        assert load_committed_patch(session, node_data["id"]) is None


def test_delete_node_clears_committed_marker(
    client: TestClient, session_factory: sessionmaker
) -> None:
    project_id = make_project(client)
    node = make_node(client, project_id, content="旧正文")
    seed_committed_marker(session_factory, node["id"])
    with session_factory() as session:
        assert load_committed_patch(session, node["id"]) is not None

    removed = client.delete(f"{NODES_URL}/{node['id']}")
    assert removed.status_code == 204, removed.text
    with session_factory() as session:
        assert load_committed_patch(session, node["id"]) is None


def test_startup_recovery_cleans_orphan_committed_marker(
    client: TestClient, session_factory: sessionmaker
) -> None:
    project_id = make_project(client)
    node = make_node(client, project_id, content="旧正文")
    seed_committed_marker(session_factory, node["id"])
    seed_committed_marker(session_factory, "missing-node-id")

    with session_factory() as session:
        ledger_sync.recover_interrupted_jobs(session)

    with session_factory() as session:
        assert load_committed_patch(session, node["id"]) is not None
        assert load_committed_patch(session, "missing-node-id") is None


def test_new_save_cancels_previous_open_job(
    client: TestClient, session_factory: sessionmaker, monkeypatch
) -> None:
    project_id = make_project(client)
    node_data = make_node(client, project_id, content="旧正文")
    with session_factory() as session:
        old_job = ledger_sync.create_job(
            session,
            project_id=project_id,
            node_id=node_data["id"],
            content_hash_value=ledger_sync.content_hash("旧正文"),
            mode="background",
        )
        session.commit()
        old_job_id = old_job.id

    provider = ScriptedProvider(GATE_FACT)
    install_provider(monkeypatch, provider)
    saved = save_node(
        client, node_data["id"], "新正文", ledger_sync="background"
    )
    assert saved.status_code == 200, saved.text

    with session_factory() as session:
        old_job = session.get(LedgerSyncJob, old_job_id)
        assert old_job is not None and old_job.status == "cancelled"
        assert old_job.last_error_code == "LEDGER_SYNC_SUPERSEDED"
        open_jobs = session.scalars(
            select(LedgerSyncJob).where(
                LedgerSyncJob.node_id == node_data["id"],
                LedgerSyncJob.status.in_(("pending", "running")),
            )
        ).all()
        assert open_jobs == []


def test_startup_recovery_reruns_running_jobs(
    client: TestClient, session_factory: sessionmaker, monkeypatch
) -> None:
    project_id = make_project(client)
    node_data = make_node(client, project_id)
    with session_factory() as session:
        node = session.get(Node, node_data["id"])
        assert node is not None
        node.content = "待补跑正文：林默在旧书店里擦杯子。"
        job = ledger_sync.create_job(
            session,
            project_id=project_id,
            node_id=node.id,
            content_hash_value=ledger_sync.content_hash(node.content),
            mode="background",
        )
        job.status = "running"
        session.commit()
        job_id = job.id
        pending_ids = ledger_sync.recover_interrupted_jobs(session)
        assert pending_ids == [job_id]
        assert session.get(LedgerSyncJob, job_id).status == "pending"

    provider = ScriptedProvider(GATE_FACT)
    install_provider(monkeypatch, provider)
    ledger_sync.process_pending_jobs(session_factory, pending_ids)

    with session_factory() as session:
        job = session.get(LedgerSyncJob, job_id)
        assert job is not None
        assert job.status == "succeeded"
        assert job.attempts == 1
        fact = session.scalar(select(NarrativeFact))
        assert fact is not None and fact.subject_name == "林默"


def test_content_brief_reports_unsynced_chapters(
    client: TestClient, session_factory: sessionmaker, monkeypatch
) -> None:
    project_id = make_project(client)
    node = make_node(client, project_id, content="旧正文")
    provider = ScriptedProvider(
        AppError(504, "LLM_TIMEOUT", "模型调用超时", True)
    )
    install_provider(monkeypatch, provider)

    saved = save_node(
        client, node["id"], "新正文：林默在旧书店里擦杯子。", ledger_sync="background"
    )
    assert saved.status_code == 200, saved.text

    brief = client.post(
        f"{NODES_URL}/{node['id']}/content:brief",
        json={"mode": "generate"},
    )
    assert brief.status_code == 200, brief.text
    unsynced = brief.json()["unsynced_chapters"]
    assert len(unsynced) == 1
    assert unsynced[0]["node_id"] == node["id"]
    assert unsynced[0]["status"] == "failed"
    assert unsynced[0]["attempts"] == 3
    assert unsynced[0]["chapter_index"] == 1


def test_claim_job_is_atomic(
    client: TestClient, session_factory: sessionmaker
) -> None:
    """两个会话抢同一条 pending：只有第一个能改到 running。"""
    project_id = make_project(client)
    node_data = make_node(client, project_id, content="认领正文")
    with session_factory() as session:
        job = ledger_sync.create_job(
            session,
            project_id=project_id,
            node_id=node_data["id"],
            content_hash_value=ledger_sync.content_hash("认领正文"),
            mode="background",
        )
        session.commit()
        job_id = job.id

    with session_factory() as first, session_factory() as second:
        assert ledger_sync._claim_job(first, job_id) is True
        assert ledger_sync._claim_job(second, job_id) is False

    with session_factory() as session:
        job = session.get(LedgerSyncJob, job_id)
        assert job is not None
        assert job.status == "running"
        assert job.started_at is not None
        assert job.heartbeat_at is not None


def test_run_job_skips_job_claimed_by_another_process(
    client: TestClient, session_factory: sessionmaker, monkeypatch
) -> None:
    """已被别的进程认领的任务，本进程不应再调模型。"""
    project_id = make_project(client)
    node_data = make_node(client, project_id, content=LONG_TEXT)
    with session_factory() as session:
        job = ledger_sync.create_job(
            session,
            project_id=project_id,
            node_id=node_data["id"],
            content_hash_value=ledger_sync.content_hash(LONG_TEXT),
            mode="background",
        )
        session.commit()
        job_id = job.id
        assert ledger_sync._claim_job(session, job_id) is True

    provider = ScriptedProvider(GATE_FACT)
    install_provider(monkeypatch, provider)
    ledger_sync.run_job(job_id, session_factory)

    assert provider.calls == 0
    with session_factory() as session:
        job = session.get(LedgerSyncJob, job_id)
        assert job is not None and job.status == "running"


def test_startup_recovery_leaves_fresh_running_job_alone(
    client: TestClient, session_factory: sessionmaker
) -> None:
    """心跳还新鲜的任务属于另一个进程，启动恢复不能抢。"""
    project_id = make_project(client)
    node_data = make_node(client, project_id, content="新鲜心跳")
    with session_factory() as session:
        job = ledger_sync.create_job(
            session,
            project_id=project_id,
            node_id=node_data["id"],
            content_hash_value=ledger_sync.content_hash("新鲜心跳"),
            mode="background",
        )
        job.status = "running"
        job.heartbeat_at = utc_now_iso()
        session.commit()
        job_id = job.id
        assert ledger_sync.recover_interrupted_jobs(session) == []

    with session_factory() as session:
        job = session.get(LedgerSyncJob, job_id)
        assert job is not None and job.status == "running"