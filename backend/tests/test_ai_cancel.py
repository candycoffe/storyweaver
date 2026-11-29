"""3a：AI 请求取消注册表与取消端点。"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.errors import AppError
from app.services import ai_cancel
from app.services.consistency_audit import Conflict
from app.services.quality_gate import run_gate

PROJECTS_URL = "/api/v1/projects"
NODES_URL = "/api/v1/nodes"


@pytest.fixture(autouse=True)
def _reset_cancel_registry() -> None:
    ai_cancel.reset_for_tests()
    yield
    ai_cancel.reset_for_tests()


def test_register_cancel_unregister() -> None:
    ai_cancel.register("req-1")
    assert ai_cancel.is_cancelled("req-1") is False
    ai_cancel.cancel("req-1")
    assert ai_cancel.is_cancelled("req-1") is True
    ai_cancel.unregister("req-1")
    assert ai_cancel.is_cancelled("req-1") is False


def test_cancel_before_register_still_wins() -> None:
    ai_cancel.cancel("req-early")
    ai_cancel.register("req-early")
    assert ai_cancel.is_cancelled("req-early") is True


def test_cancel_endpoint_returns_204(client: TestClient) -> None:
    response = client.post("/api/v1/ai-cancel/req-api")
    assert response.status_code == 204
    assert ai_cancel.is_cancelled("req-api") is True


def _create_project_and_node(client: TestClient, content: str | None = None) -> tuple[str, str]:
    project = client.post(PROJECTS_URL, json={"title": "取消测试"})
    assert project.status_code == 201, project.text
    project_id = project.json()["id"]
    body = {
        "title": "01 开场",
        "summary": "开场事件",
        "core": "建立世界",
        "parent_id": None,
        "content": content,
    }
    node = client.post(f"{PROJECTS_URL}/{project_id}/nodes", json=body)
    assert node.status_code == 201, node.text
    return project_id, node.json()["id"]


def test_generate_with_cancelled_request_returns_ai_cancelled(
    client: TestClient,
) -> None:
    _, node_id = _create_project_and_node(client)
    ai_cancel.cancel("req-generate")

    response = client.post(
        f"{NODES_URL}/{node_id}/content:generate",
        json={"preview": True, "request_id": "req-generate"},
    )

    assert response.status_code == 499, response.text
    assert response.json()["error"]["code"] == "AI_CANCELLED"


def test_long_polish_with_cancelled_request_stops_before_model(
    client: TestClient,
) -> None:
    _, node_id = _create_project_and_node(client, content="长" * 6500)
    ai_cancel.cancel("req-polish")

    response = client.post(
        f"{NODES_URL}/{node_id}/content:polish",
        json={"preview": True, "request_id": "req-polish"},
    )

    assert response.status_code == 499, response.text
    assert response.json()["error"]["code"] == "AI_CANCELLED"


def test_brief_with_cancelled_request_returns_ai_cancelled(
    client: TestClient,
) -> None:
    _, node_id = _create_project_and_node(client, content="已有正文")
    ai_cancel.cancel("req-brief")

    response = client.post(
        f"{NODES_URL}/{node_id}/content:brief",
        json={"use_ai": True, "mode": "polish", "request_id": "req-brief"},
    )

    assert response.status_code == 499, response.text
    assert response.json()["error"]["code"] == "AI_CANCELLED"


def test_gate_does_not_swallow_ai_cancelled() -> None:
    def _conflict() -> Conflict:
        return Conflict(
            rule_id="ledger.dead_character",
            label="死者出场",
            severity="error",
            start=0,
            end=2,
            excerpt="老周",
            ledger_entry="老周已死",
            suggestion="改写",
        )

    def _generate(_instruction: str) -> str:
        raise AppError(499, "AI_CANCELLED", "生成已取消", False)

    with pytest.raises(AppError) as captured:
        run_gate(
            draft="老周推门进来。",
            generate=_generate,
            check_conflicts=lambda _text: [_conflict()],
            check_lint=lambda _text: {"issues": [], "stats": {}, "counts": {}},
            check_semantic=lambda _text: {"status": "skipped", "findings": []},
        )

    assert captured.value.code == "AI_CANCELLED"