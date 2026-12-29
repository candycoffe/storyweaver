"""空树 AI 开篇：候选生成、隐藏临时根、选中提升、放弃与计数隔离。"""

from __future__ import annotations

import json
from typing import Any

from fastapi.testclient import TestClient

from app.llm.base import LLMResult

PROJECTS_URL = "/api/v1/projects"
NODES_URL = "/api/v1/nodes"


def _create_project(client: TestClient, title: str = "雨夜书店") -> str:
    response = client.post(
        PROJECTS_URL,
        json={"title": title, "inspiration": "一家只在雨夜开门的旧书店"},
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


def _tree(client: TestClient, project_id: str) -> dict[str, Any]:
    response = client.get(f"{PROJECTS_URL}/{project_id}/tree")
    assert response.status_code == 200, response.text
    return response.json()


def _opening(client: TestClient, project_id: str, **payload: Any) -> Any:
    return client.post(
        f"{PROJECTS_URL}/{project_id}/opening:candidates:generate", json=payload
    )


def _select_opening(client: TestClient, node_id: str) -> Any:
    return client.post(f"{NODES_URL}/{node_id}/opening:select")


def _list_item(client: TestClient, project_id: str) -> dict[str, Any]:
    response = client.get(PROJECTS_URL)
    assert response.status_code == 200, response.text
    return next(item for item in response.json()["items"] if item["id"] == project_id)


def test_one_click_never_replaces_existing_options(client: TestClient) -> None:
    project = _create_project(client)
    first = _opening(client, project, count=1)
    assert first.status_code == 200, first.text
    candidate, = first.json()["candidates"]
    assert _opening(client, project, count=1).status_code == 409
    chosen = client.post(f"{NODES_URL}/{candidate['id']}/opening:select?only_candidate=true")
    assert chosen.status_code == 200
    root = chosen.json()["active_node_id"]
    url = f"{NODES_URL}/{root}/candidates:generate"
    continuation = client.post(url, json={"count": 1})
    assert continuation.status_code == 200
    assert len(continuation.json()["candidates"]) == 1
    assert client.post(url, json={"count": 1}).status_code == 409
    choices = client.post(url, json={"count": 3}).json()["candidates"]
    assert client.post(f"{NODES_URL}/{choices[0]['id']}/select?only_candidate=true").status_code == 409
    assert len(_tree(client, project)["nodes"]) == 4


def test_opening_generate_keeps_placeholder_hidden(client: TestClient) -> None:
    project_id = _create_project(client)

    response = _opening(client, project_id, count=3)
    assert response.status_code == 200, response.text
    body = response.json()
    assert len(body["candidates"]) == 3
    assert body["replaced"] == 0

    tree = _tree(client, project_id)
    assert tree["nodes"] == []
    assert tree["node_count"] == 0
    assert tree["active_path"] == []
    assert tree["active_node_id"] is None
    assert tree["opening_placeholder_id"]
    assert len(tree["opening_candidates"]) == 3
    for candidate in tree["opening_candidates"]:
        assert candidate["parent_id"] == tree["opening_placeholder_id"]
        assert candidate["status"] == "candidate"
        assert candidate["source"] == "ai"
        assert candidate["is_placeholder"] is False

    assert _list_item(client, project_id)["node_count"] == 0


def test_opening_regenerate_replaces_old_candidates(client: TestClient) -> None:
    project_id = _create_project(client)
    first = _opening(client, project_id, count=3).json()["candidates"]

    response = _opening(client, project_id, count=3)
    assert response.status_code == 200, response.text
    second = response.json()
    assert second["replaced"] == 3
    assert {item["title"] for item in second["candidates"]} != {
        item["title"] for item in first
    }

    tree = _tree(client, project_id)
    assert len(tree["opening_candidates"]) == 3
    assert tree["node_count"] == 0


def test_opening_candidate_can_be_edited_before_select(client: TestClient) -> None:
    project_id = _create_project(client)
    candidate = _opening(client, project_id, count=3).json()["candidates"][0]

    response = client.patch(
        f"{NODES_URL}/{candidate['id']}",
        json={"title": "改过的开篇", "summary": "改过的事件", "core": "改过的核心"},
    )
    assert response.status_code == 200, response.text

    tree = _tree(client, project_id)
    edited = next(
        item for item in tree["opening_candidates"] if item["id"] == candidate["id"]
    )
    assert edited["title"] == "改过的开篇"
    assert edited["summary"] == "改过的事件"


def test_opening_select_promotes_candidate_to_root(client: TestClient) -> None:
    project_id = _create_project(client)
    candidates = _opening(client, project_id, count=3).json()["candidates"]
    chosen = candidates[0]
    placeholder_id = _tree(client, project_id)["opening_placeholder_id"]

    response = _select_opening(client, chosen["id"])
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["active_node_id"] == placeholder_id
    assert body["active_path"] == [placeholder_id]
    assert body["removed_candidates"] == 2

    tree = _tree(client, project_id)
    assert tree["opening_placeholder_id"] is None
    assert tree["opening_candidates"] == []
    assert tree["node_count"] == 1
    assert [node["id"] for node in tree["nodes"]] == [placeholder_id]
    root = tree["nodes"][0]
    assert root["parent_id"] is None
    assert root["status"] == "selected"
    assert root["is_placeholder"] is False
    assert root["title"] == chosen["title"]
    assert root["summary"] == chosen["summary"]
    assert tree["active_path"] == [placeholder_id]
    assert _list_item(client, project_id)["node_count"] == 1

    # 提升后是普通根，可以继续长树。
    child = client.post(
        f"{PROJECTS_URL}/{project_id}/nodes",
        json={"parent_id": placeholder_id, "title": "下一章", "summary": "继续"},
    )
    assert child.status_code == 201, child.text


def test_opening_discard_restores_empty_tree(client: TestClient) -> None:
    project_id = _create_project(client)
    _opening(client, project_id, count=3)

    response = client.delete(f"{PROJECTS_URL}/{project_id}/opening")
    assert response.status_code == 204, response.text

    tree = _tree(client, project_id)
    assert tree["nodes"] == []
    assert tree["opening_placeholder_id"] is None
    assert tree["opening_candidates"] == []
    assert tree["node_count"] == 0

    manual = client.post(
        f"{PROJECTS_URL}/{project_id}/nodes",
        json={"title": "手写根", "summary": "开场"},
    )
    assert manual.status_code == 201, manual.text


def test_opening_generate_rejects_existing_tree(client: TestClient) -> None:
    project_id = _create_project(client)
    client.post(
        f"{PROJECTS_URL}/{project_id}/nodes",
        json={"title": "已有根", "summary": "开场"},
    )

    response = _opening(client, project_id, count=3)
    assert response.status_code == 409, response.text
    assert response.json()["error"]["code"] == "TREE_EXISTS"


def test_manual_root_rejected_while_opening_exists(client: TestClient) -> None:
    project_id = _create_project(client)
    _opening(client, project_id, count=3)

    response = client.post(
        f"{PROJECTS_URL}/{project_id}/nodes",
        json={"title": "手写根", "summary": "开场"},
    )
    assert response.status_code == 409, response.text
    assert response.json()["error"]["code"] == "OPENING_EXISTS"


def test_opening_candidate_cannot_use_regular_select(client: TestClient) -> None:
    project_id = _create_project(client)
    candidate = _opening(client, project_id, count=3).json()["candidates"][0]

    response = client.post(f"{NODES_URL}/{candidate['id']}/select")
    assert response.status_code == 409, response.text
    assert response.json()["error"]["code"] == "OPENING_SELECT_REQUIRED"


def test_opening_nodes_cannot_generate_branches(client: TestClient) -> None:
    project_id = _create_project(client)
    body = _opening(client, project_id, count=3).json()
    candidate_id = body["candidates"][0]["id"]
    placeholder_id = _tree(client, project_id)["opening_placeholder_id"]

    response = client.post(
        f"{NODES_URL}/{placeholder_id}/candidates:generate", json={"count": 3}
    )
    assert response.status_code == 409, response.text
    assert response.json()["error"]["code"] == "OPENING_PARENT_INVALID"

    response = client.post(
        f"{NODES_URL}/{candidate_id}/candidates:generate", json={"count": 3}
    )
    assert response.status_code == 409, response.text
    assert response.json()["error"]["code"] == "OPENING_CANDIDATE_INVALID"


def test_opening_not_in_export_until_selected(client: TestClient) -> None:
    project_id = _create_project(client)
    candidates = _opening(client, project_id, count=3).json()["candidates"]

    preview = client.get(f"{PROJECTS_URL}/{project_id}/export/preview")
    assert preview.status_code == 200
    assert "开端" not in preview.text
    assert "故事从这里开始" not in preview.text

    _select_opening(client, candidates[0]["id"])
    selected_preview = client.get(f"{PROJECTS_URL}/{project_id}/export/preview")
    assert selected_preview.status_code == 200
    assert candidates[0]["title"] in selected_preview.text


class _OpeningPartialProvider:
    name = "partial-opening"
    model = "partial-opening"

    def generate_text(
        self, *, system: str, user: str, max_tokens: int, **kwargs: Any
    ) -> LLMResult:
        return LLMResult(text="x", model=self.model)

    def generate_json(
        self,
        *,
        system: str,
        user: str,
        max_tokens: int,
        task: str,
        **kwargs: Any,
    ) -> LLMResult:
        payload = {
            "candidates": [
                {
                    "title": "可用开篇",
                    "summary": (
                        "雨夜，旧书店的灯还亮着。主角推门进去时，"
                        "柜台后的人没有抬头，只把一本没有书名的册子推到他面前。"
                        "他翻开第一页，看见自己的名字和明天的日期，"
                        "而门外传来第二次敲门声，声音很轻，却一下一下敲在门锁上。"
                    ),
                    "core": "主角拿到写着未来日期的册子，书店门被反锁；他获得关键线索，但也失去离开的退路。",
                },
                {"title": "缺摘要"},
            ]
        }
        return LLMResult(
            text=json.dumps(payload, ensure_ascii=False), model=self.model
        )


def test_opening_partial_success_skips_invalid(
    client: TestClient, monkeypatch
) -> None:
    project_id = _create_project(client)
    monkeypatch.setattr(
        "app.routers.tree.build_provider",
        lambda settings: _OpeningPartialProvider(),
    )

    response = _opening(client, project_id, count=3)
    assert response.status_code == 200, response.text
    body = response.json()
    assert [item["title"] for item in body["candidates"]] == ["可用开篇"]
    assert body["skipped"] == 1

    tree = _tree(client, project_id)
    assert len(tree["opening_candidates"]) == 1
