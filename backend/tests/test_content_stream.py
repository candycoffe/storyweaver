"""SSE 正文起草：事件顺序、预览不落库、取消与未知节点。"""

from __future__ import annotations

import json
import time
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

from app.config import get_settings

PROJECTS_URL = "/api/v1/projects"
NODES_URL = "/api/v1/nodes"


@pytest.fixture()
def multi_user(monkeypatch: pytest.MonkeyPatch, session_factory: sessionmaker):
    """切到多用户模式，并让 auth_guard 用临时库。"""
    monkeypatch.setenv("STORYWEAVER_AUTH_MODE", "multi_user")
    get_settings.cache_clear()
    import app.auth_guard as guard

    monkeypatch.setattr(guard, "session_factory", session_factory)
    try:
        yield
    finally:
        get_settings.cache_clear()


def _create_project(client: TestClient) -> str:
    response = client.post(PROJECTS_URL, json={"title": "流式测试项目"})
    assert response.status_code == 201, response.text
    return response.json()["id"]


def _create_node(client: TestClient, project_id: str, **payload: Any) -> dict[str, Any]:
    body = {
        "title": "01 开场",
        "summary": "开场事件",
        "core": "建立世界",
        "parent_id": None,
        "writing_mode": "ai",
    }
    body.update(payload)
    response = client.post(f"{PROJECTS_URL}/{project_id}/nodes", json=body)
    assert response.status_code == 201, response.text
    return response.json()


def _node_from_tree(
    client: TestClient, project_id: str, node_id: str
) -> dict[str, Any]:
    tree = client.get(f"{PROJECTS_URL}/{project_id}/tree").json()
    return next(item for item in tree["nodes"] if item["id"] == node_id)


def _read_stream(
    client: TestClient,
    node_id: str,
    payload: dict[str, Any],
    mode: str = "generate",
):
    events: list[dict[str, Any]] = []
    timings: list[float] = []
    started = time.perf_counter()
    with client.stream(
        "POST", f"{NODES_URL}/{node_id}/content:{mode}:stream", json=payload
    ) as response:
        assert response.status_code == 200, response.read()
        assert "text/event-stream" in response.headers["content-type"]
        for line in response.iter_lines():
            if not line.startswith("data:"):
                continue
            events.append(json.loads(line[5:].strip()))
            timings.append(time.perf_counter() - started)
    return events, timings


def test_stream_emits_meta_deltas_and_done_without_saving(client: TestClient) -> None:
    project_id = _create_project(client)
    node = _create_node(client, project_id)

    events, timings = _read_stream(
        client,
        node["id"],
        {"preview": True, "request_id": "stream-preview-1"},
    )

    assert events[0]["type"] == "meta"
    deltas = [event for event in events if event["type"] == "delta"]
    assert len(deltas) >= 2, "流式至少应分成多段返回"
    assert all(event["text"] for event in deltas)

    done = [event for event in events if event["type"] == "done"]
    assert len(done) == 1
    result = done[0]["result"]
    assert result["content"]
    assert result["node"]["content"] in (None, "")  # preview 不写库
    assert result["meta"]["model"]
    assert result["audit"] is not None

    # 增量到达：第一段明显早于结束事件（fake 每段 sleep 4ms）。
    first_delta_at = next(
        timings[index]
        for index, event in enumerate(events)
        if event["type"] == "delta"
    )
    done_at = next(
        timings[index]
        for index, event in enumerate(events)
        if event["type"] == "done"
    )
    assert first_delta_at < done_at - 0.02, (
        f"首段 {first_delta_at:.3f}s / 结束 {done_at:.3f}s，看起来被整体缓冲了"
    )

    # 再读一次树，确认预览没有落库。
    saved = _node_from_tree(client, project_id, node["id"])
    assert saved["content"] in (None, "")


def test_stream_non_preview_saves_content(client: TestClient) -> None:
    project_id = _create_project(client)
    node = _create_node(client, project_id)

    events, _ = _read_stream(
        client, node["id"], {"request_id": "stream-save-1"}
    )
    done = [event for event in events if event["type"] == "done"][0]
    content = done["result"]["content"]

    saved = _node_from_tree(client, project_id, node["id"])
    assert saved["content"] == content


def test_stream_short_polish_emits_deltas_and_does_not_save(
    client: TestClient,
) -> None:
    project_id = _create_project(client)
    original = "雨夜，旧书店的灯还亮着。她把伞收在门边。"
    node = _create_node(client, project_id, content=original)

    events, _ = _read_stream(
        client,
        node["id"],
        {"preview": True, "request_id": "stream-polish-1"},
        mode="polish",
    )
    deltas = [event for event in events if event["type"] == "delta"]
    assert len(deltas) >= 2
    done = [event for event in events if event["type"] == "done"][0]
    assert done["result"]["content"]

    # 预览不写库：正文仍是原文。
    saved = _node_from_tree(client, project_id, node["id"])
    assert saved["content"] == original


def test_stream_polish_empty_content_is_422(client: TestClient) -> None:
    project_id = _create_project(client)
    node = _create_node(client, project_id)
    response = client.post(
        f"{NODES_URL}/{node['id']}/content:polish:stream",
        json={"preview": True},
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "CONTENT_REQUIRED"


def test_stream_long_polish_sends_status_then_done(client: TestClient) -> None:
    project_id = _create_project(client)
    original = "\n\n".join(
        f"第{index}段。他推开门，雨声灌进来，桌上的灯晃了一下。"
        for index in range(400)
    )
    node = _create_node(client, project_id, content=original)

    events, _ = _read_stream(
        client,
        node["id"],
        {"preview": True, "request_id": "stream-polish-long-1"},
        mode="polish",
    )
    statuses = [event for event in events if event["type"] == "status"]
    assert statuses
    progress = [
        event["message"]
        for event in statuses
        if "正在处理第" in str(event.get("message", ""))
    ]
    assert len(progress) >= 2
    assert all("长文分段润色中" in message for message in progress)
    done = [event for event in events if event["type"] == "done"]
    assert len(done) == 1
    assert done[0]["result"]["content"]


def test_stream_reports_cancelled_request(client: TestClient) -> None:
    project_id = _create_project(client)
    node = _create_node(client, project_id)
    request_id = "stream-cancel-1"

    assert client.post(f"/api/v1/ai-cancel/{request_id}").status_code == 204

    events, _ = _read_stream(
        client, node["id"], {"preview": True, "request_id": request_id}
    )
    errors = [event for event in events if event["type"] == "error"]
    assert len(errors) == 1
    assert errors[0]["error"]["code"] == "AI_CANCELLED"


def test_stream_still_incremental_behind_auth_middleware(
    client: TestClient, multi_user
) -> None:
    """多用户模式下中间件不能把 SSE 攒成一整包。"""
    registered = client.post(
        "/api/v1/auth/register",
        json={"username": "streamer", "password": "secret123"},
    )
    assert registered.status_code == 201, registered.text

    project_id = _create_project(client)
    node = _create_node(client, project_id)
    events, timings = _read_stream(
        client, node["id"], {"preview": True, "request_id": "stream-auth-1"}
    )

    deltas = [event for event in events if event["type"] == "delta"]
    assert len(deltas) >= 2
    first_delta_at = next(
        timings[index]
        for index, event in enumerate(events)
        if event["type"] == "delta"
    )
    done_at = next(
        timings[index]
        for index, event in enumerate(events)
        if event["type"] == "done"
    )
    assert first_delta_at < done_at - 0.02


def test_stream_unknown_node_is_plain_404(client: TestClient) -> None:
    response = client.post(
        f"{NODES_URL}/does-not-exist/content:generate:stream",
        json={"preview": True},
    )
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "NODE_NOT_FOUND"


def test_non_preview_never_overwrites_edit_during_generation(client, monkeypatch):
    from app.routers import tree

    project_id = _create_project(client)
    node = _create_node(client, project_id, content="原稿")
    pipeline = tree._run_content_pipeline
    url = f"{NODES_URL}/{node['id']}"

    def interleave(**kwargs):
        result = pipeline(**kwargs)
        saved = client.patch(url, json={"content": "作者新稿" + kwargs["endpoint"]})
        assert saved.status_code == 200
        return result

    monkeypatch.setattr(tree, "_run_content_pipeline", interleave)
    for mode in ("generate", "polish"):
        response = client.post(f"{url}/content:{mode}", json={"preview": False})
        assert response.status_code == 409
        assert response.json()["error"]["code"] == "NODE_CONTENT_STALE"
        events, _ = _read_stream(client, node["id"], {"preview": False}, mode)
        assert events[-1]["type"] == "error"
        assert events[-1]["error"]["code"] == "NODE_CONTENT_STALE"
        assert client.get(url).json()["content"].endswith(f"{mode}:stream")

@pytest.mark.parametrize(
    ("exc_factory", "expected_code"),
    [
        ("timeout", "LLM_TIMEOUT"),
        ("connect", "LLM_UPSTREAM_ERROR"),
    ],
)
def test_stream_open_transport_failure_reaches_sse_error_event(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, exc_factory: str, expected_code: str
) -> None:
    """真实 provider 打开流式连接阶段超时/断连：SSE 先发 meta，再发可重试 error 事件。"""
    import httpx

    from app.llm.providers import DeepSeekProvider
    from app.routers import tree

    def handler(_request: httpx.Request) -> httpx.Response:
        if exc_factory == "timeout":
            raise httpx.ReadTimeout("timeout")
        raise httpx.ConnectError("refused")

    provider = DeepSeekProvider(
        api_key="test-key",
        base_url="https://example.test",
        model="deepseek-flash",
        client=httpx.Client(transport=httpx.MockTransport(handler)),
    )
    monkeypatch.setattr(tree, "build_provider", lambda _settings: provider)
    project_id = _create_project(client)
    node = _create_node(client, project_id)

    events, _ = _read_stream(
        client, node["id"], {"preview": True, "request_id": f"sse-open-{exc_factory}"}
    )
    assert events[0]["type"] == "meta"
    errors = [event for event in events if event["type"] == "error"]
    assert len(errors) == 1
    assert errors[0]["error"]["code"] == expected_code
    assert errors[0]["error"]["retryable"] is True

