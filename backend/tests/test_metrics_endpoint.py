"""Prometheus 文本指标：token 开关、鉴权与输出格式。"""

from __future__ import annotations

import pytest
from sqlalchemy.orm import sessionmaker

from app.config import get_settings


@pytest.fixture(autouse=True)
def _reset_settings():
    """每个用例后恢复默认配置，避免 token / auth_mode 漏到其他测试。"""
    yield
    get_settings.cache_clear()


def _token(monkeypatch: pytest.MonkeyPatch, value: str | None) -> None:
    if value is None:
        monkeypatch.delenv("STORYWEAVER_METRICS_TOKEN", raising=False)
    else:
        monkeypatch.setenv("STORYWEAVER_METRICS_TOKEN", value)
    get_settings.cache_clear()


def test_disabled_without_token(client, monkeypatch):
    _token(monkeypatch, None)
    assert client.get("/api/v1/metrics").status_code == 404


def test_rejects_missing_or_wrong_token(client, monkeypatch):
    _token(monkeypatch, "s3cret")
    assert client.get("/api/v1/metrics").status_code == 401
    wrong = client.get(
        "/api/v1/metrics", headers={"Authorization": "Bearer nope"}
    )
    assert wrong.status_code == 401
    assert wrong.headers.get("www-authenticate") == "Bearer"


def test_non_ascii_token_does_not_crash(client, monkeypatch):
    """token 误配成中文时应该 401，而不是 compare_digest 抛 TypeError 变 500。"""
    _token(monkeypatch, "中文令牌")
    response = client.get(
        "/api/v1/metrics", headers={"Authorization": "Bearer x"}
    )
    assert response.status_code == 401


def test_renders_prometheus_text(client, monkeypatch):
    _token(monkeypatch, "s3cret")
    response = client.get(
        "/api/v1/metrics", headers={"Authorization": "Bearer s3cret"}
    )
    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith("text/plain")

    body = response.text
    for expected in (
        "storyweaver_requests_total",
        "storyweaver_server_errors_total",
        "storyweaver_uptime_seconds",
        "storyweaver_process_pid",
        'storyweaver_request_duration_ms{quantile="0.95"}',
        "storyweaver_llm_calls_total",
        'storyweaver_llm_tokens_total{kind="prompt"}',
        'storyweaver_ledger_jobs{status="pending"}',
    ):
        assert expected in body, expected
    assert body.endswith("\n")


def test_available_without_session_in_multi_user(
    client, monkeypatch, session_factory: sessionmaker
):
    """抓取端不带 Cookie：multi_user 下匿名也要能拿到（token 正确时）。"""
    monkeypatch.setenv("STORYWEAVER_AUTH_MODE", "multi_user")
    _token(monkeypatch, "s3cret")
    import app.auth_guard as guard

    monkeypatch.setattr(guard, "session_factory", session_factory)
    response = client.get(
        "/api/v1/metrics", headers={"Authorization": "Bearer s3cret"}
    )
    assert response.status_code == 200, response.text
