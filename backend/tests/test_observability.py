"""请求追踪、就绪检查、运行状态，以及管理员路由的鉴权收口。"""

from __future__ import annotations

import json
import logging

import pytest
from sqlalchemy.orm import sessionmaker

from app import migrations
from app.config import get_settings
from app.main import app


@pytest.fixture()
def multi_user(monkeypatch: pytest.MonkeyPatch, session_factory: sessionmaker):
    """切到 multi_user，并让访问守卫用临时库（与 test_accounts 同口径）。"""
    monkeypatch.setenv("STORYWEAVER_AUTH_MODE", "multi_user")
    get_settings.cache_clear()
    import app.auth_guard as guard

    monkeypatch.setattr(guard, "session_factory", session_factory)
    try:
        yield
    finally:
        get_settings.cache_clear()


def test_request_id_generated_and_echoed(client):
    response = client.get("/api/v1/health")
    assert response.status_code == 200
    generated = response.headers.get("x-request-id")
    assert generated and len(generated) == 16

    echoed = client.get("/api/v1/health", headers={"X-Request-ID": "trace-abc.123"})
    assert echoed.headers["x-request-id"] == "trace-abc.123"


def test_request_id_rejects_unsafe_values(client):
    """超长/含非法字符的 id 不原样进日志与响应头。"""
    response = client.get("/api/v1/health", headers={"X-Request-ID": "a" * 80})
    assert response.headers["x-request-id"] != "a" * 80
    assert len(response.headers["x-request-id"]) == 16


def test_access_log_is_one_json_line(client):
    records: list[str] = []

    class Capture(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            records.append(record.getMessage())

    handler = Capture()
    logger = logging.getLogger("app.access")
    logger.addHandler(handler)
    try:
        client.get("/api/v1/health")
    finally:
        logger.removeHandler(handler)

    lines = [line for line in records if '"event":"request"' in line]
    assert lines, records
    payload = json.loads(lines[-1])
    assert payload["request_id"]
    assert payload["method"] == "GET"
    assert payload["path"] == "/api/v1/health"
    assert payload["status"] == 200
    assert isinstance(payload["duration_ms"], int)


def test_ready_reports_db_schema_and_uploads(client):
    response = client.get("/api/v1/health/ready")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "ready"
    assert body["checks"] == {"db": True, "schema": True, "uploads": True}
    assert body["schema_version"] == migrations.CURRENT_SCHEMA_VERSION
    assert body["expected_schema_version"] == migrations.CURRENT_SCHEMA_VERSION


def test_admin_metrics_shape_in_local_mode(client):
    response = client.get("/api/v1/admin/metrics")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["llm"]["window_hours"] == 24
    assert body["llm"]["calls"] >= 0
    assert body["process"]["requests_total"] >= 1
    assert body["process"]["pid"] > 0
    assert set(body["ledger_jobs"]) == {
        "pending",
        "running",
        "failed",
        "partial",
        "succeeded",
    }


def test_admin_routes_reject_anonymous_and_guest(client, multi_user):
    """auth_guard 对 /admin/ 是放行的，鉴权只能靠 router 依赖——漏一个就是全开。"""
    for path in (
        "/api/v1/admin/overview",
        "/api/v1/admin/users",
        "/api/v1/admin/projects",
        "/api/v1/admin/metrics",
    ):
        rejected = client.get(path)
        assert rejected.status_code == 401, path
        # 越权响应也要能被同一条日志串起来：中间件必须在守卫外层。
        assert rejected.headers.get("x-request-id")

    guest = client.post("/api/v1/auth/guest")
    assert guest.status_code == 200, guest.text
    assert client.get("/api/v1/admin/overview").status_code == 403
