"""台账后台任务加固：看门狗、补跑容错、无变化、取消、幂等、清理与手动提取。"""

from __future__ import annotations

import json
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from app.errors import AppError
from app.llm.base import LLMResult
from app.models import LedgerSyncJob, Node, Project
from app.services import ledger_sync

PROJECTS_URL = "/api/v1/projects"
NODES_URL = "/api/v1/nodes"
OLD = "2020-01-01T00:00:00Z"
OLDER = "2019-01-01T00:00:00Z"


class QueueProvider:
    """按队列返回 JSON；队列耗尽后重复最后一个。"""

    name = "scripted"
    model = "scripted"

    def __init__(self, *responses: Any) -> None:
        self.queue = list(responses)
        self.fallback = responses[-1] if responses else {"no_changes": True}
        self.calls = 0

    def generate_text(self, **_kwargs: Any) -> LLMResult:
        return LLMResult(text="{}", model=self.model)

    def generate_json(
        self, *, task: str, system: str, user: str, **_kwargs: Any
    ) -> LLMResult:
        self.calls += 1
        response = self.queue.pop(0) if self.queue else self.fallback
        if isinstance(response, Exception):
            raise response
        text = (
            response
            if isinstance(response, str)
            else json.dumps(response, ensure_ascii=False)
        )
        return LLMResult(text=text, model=self.model)


def install_provider(monkeypatch: pytest.MonkeyPatch, provider: QueueProvider) -> None:
    monkeypatch.setattr(
        "app.llm.ledger_extraction.build_provider",
        lambda _settings: provider,
    )


def make_project(client: TestClient) -> str:
    response = client.post(PROJECTS_URL, json={"title": "加固测试"})
    assert response.status_code == 201, response.text
    return response.json()["id"]


def make_node(
    client: TestClient, project_id: str, *, content: str = "旧正文"
) -> dict[str, Any]:
    response = client.post(
        f"{PROJECTS_URL}/{project_id}/nodes",
        json={"title": "01 旧书店", "summary": "林默擦杯子。", "content": content},
    )
    assert response.status_code == 201, response.text
    return response.json()


def save_node(client: TestClient, node_id: str, content: str, **extra: Any):
    return client.patch(f"{NODES_URL}/{node_id}", json={"content": content, **extra})


def _create_job(session, project_id: str, node_id: str, **kwargs: Any) -> LedgerSyncJob:
    job = ledger_sync.create_job(
        session,
        project_id=project_id,
        node_id=node_id,
        content_hash_value=ledger_sync.content_hash("旧正文"),
        mode="background",
        **kwargs,
    )
    return job


def test_fail_stale_running_jobs_marks_only_stale(
    client: TestClient, session_factory: sessionmaker
) -> None:
    project_id = make_project(client)
    node = make_node(client, project_id)
    with session_factory() as session:
        stale = _create_job(session, project_id, node["id"])
        stale.status = "running"
        stale.started_at = OLD
        stale.heartbeat_at = OLD
        fresh = _create_job(session, project_id, node["id"], idempotency_key="fresh")
        fresh.status = "running"
        fresh.started_at = ledger_sync.utc_now_iso()
        fresh.heartbeat_at = fresh.started_at
        session.commit()
        stale_id, fresh_id = stale.id, fresh.id

        assert ledger_sync.fail_stale_running_jobs(session, 300) == 1

    with session_factory() as session:
        stale = session.get(LedgerSyncJob, stale_id)
        fresh = session.get(LedgerSyncJob, fresh_id)
        assert stale is not None and stale.status == "failed"
        assert stale.last_error_code == "LEDGER_SYNC_STALE"
        assert fresh is not None and fresh.status == "running"


def test_process_pending_continues_after_single_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[str] = []

    def fake_run(job_id: str, _factory: Any) -> None:
        calls.append(job_id)
        if job_id == "first":
            raise RuntimeError("boom")

    monkeypatch.setattr(ledger_sync, "run_job", fake_run)
    ledger_sync.process_pending_jobs(None, ["first", "second"])  # type: ignore[arg-type]
    assert calls == ["first", "second"]


def test_recover_does_not_rerun_exhausted_jobs(
    client: TestClient, session_factory: sessionmaker
) -> None:
    project_id = make_project(client)
    node = make_node(client, project_id)
    with session_factory() as session:
        running = _create_job(session, project_id, node["id"])
        running.status = "running"
        running.attempts = 3
        pending = _create_job(session, project_id, node["id"], idempotency_key="p")
        pending.status = "pending"
        pending.attempts = 3
        session.commit()
        running_id, pending_id = running.id, pending.id
        assert ledger_sync.recover_interrupted_jobs(session) == []

    with session_factory() as session:
        running = session.get(LedgerSyncJob, running_id)
        pending = session.get(LedgerSyncJob, pending_id)
        assert running is not None and running.status == "failed"
        assert pending is not None and pending.status == "failed"
        assert running.last_error_code == "LEDGER_SYNC_RETRY_EXHAUSTED"


def test_background_no_changes_succeeds(
    client: TestClient, session_factory: sessionmaker, monkeypatch
) -> None:
    project_id = make_project(client)
    node = make_node(client, project_id)
    install_provider(
        monkeypatch,
        QueueProvider(
            {
                "no_changes": True,
                "reason": "没有新的可复用变化",
                "facts": [],
                "relations": [],
                "events": [],
            }
        ),
    )

    saved = save_node(client, node["id"], "新正文", ledger_sync="background")
    assert saved.status_code == 200, saved.text
    with session_factory() as session:
        job = session.scalar(select(LedgerSyncJob))
        assert job is not None
        assert job.status == "succeeded"
        assert job.result_json is not None
        assert json.loads(job.result_json)["no_changes"] is True


def test_should_continue_stops_retries(
    session_factory: sessionmaker, monkeypatch: pytest.MonkeyPatch
) -> None:
    provider = QueueProvider(AppError(504, "LLM_TIMEOUT", "超时", True))
    install_provider(monkeypatch, provider)
    with session_factory() as session:
        session.add(Project(id="p", title="项目"))
        session.commit()
    checks = {"count": 0}

    def should_continue() -> bool:
        checks["count"] += 1
        return checks["count"] == 1

    with pytest.raises(AppError) as caught:
        ledger_sync.run_ledger_extraction(
            project_id="p",
            project_title="项目",
            node_title="节点",
            node_summary="摘要",
            text="正文足够长" * 20,
            existing_summary="",
            strict=False,
            allow_empty=True,
            session_factory=session_factory,
            should_continue=should_continue,
        )
    assert caught.value.code == "LEDGER_SYNC_CANCELLED"
    assert provider.calls == 1


def test_latest_jobs_by_node_returns_only_latest(
    client: TestClient, session_factory: sessionmaker
) -> None:
    project_id = make_project(client)
    node = make_node(client, project_id)
    with session_factory() as session:
        first = _create_job(session, project_id, node["id"])
        first.created_at = "2026-01-01T00:00:00Z"
        latest = _create_job(session, project_id, node["id"], idempotency_key="new")
        latest.created_at = "2026-02-01T00:00:00Z"
        session.commit()
        latest_id = latest.id

    with session_factory() as session:
        jobs = ledger_sync.latest_jobs_by_node(session, project_id)
        assert [job.id for job in jobs] == [latest_id]


def test_cleanup_old_jobs_keeps_latest_per_node(
    client: TestClient, session_factory: sessionmaker
) -> None:
    project_id = make_project(client)
    root = make_node(client, project_id)
    with session_factory() as session:
        child = Node(
            project_id=project_id,
            parent_id=root["id"],
            title="02 分支",
            summary="分支",
            status="candidate",
            source="human",
            order_index=0,
        )
        session.add(child)
        session.flush()

        old1 = _create_job(session, project_id, root["id"])
        old1.created_at = OLDER
        old1.status = "succeeded"
        old2 = _create_job(session, project_id, root["id"], idempotency_key="old2")
        old2.created_at = OLD
        old2.status = "succeeded"
        old3 = _create_job(session, project_id, child.id, idempotency_key="old3")
        old3.created_at = OLD
        old3.status = "succeeded"
        session.commit()
        old1_id, old2_id, old3_id = old1.id, old2.id, old3.id

    with session_factory() as session:
        removed = ledger_sync.cleanup_old_jobs(session, retention_days=30)
        assert removed == 1

    with session_factory() as session:
        assert session.get(LedgerSyncJob, old1_id) is None
        assert session.get(LedgerSyncJob, old2_id) is not None
        assert session.get(LedgerSyncJob, old3_id) is not None


def test_manual_extract_uses_strict_orchestration(
    client: TestClient, session_factory: sessionmaker, monkeypatch
) -> None:
    project_id = make_project(client)
    node = make_node(client, project_id, content="林默在旧书店里擦杯子。")
    provider = QueueProvider("not json")
    install_provider(monkeypatch, provider)

    response = client.post(
        f"{PROJECTS_URL}/{project_id}/ledger:extract",
        json={"node_id": node["id"]},
    )
    assert response.status_code == 502, response.text
    assert provider.calls == 3