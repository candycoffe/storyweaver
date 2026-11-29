"""W3：分镜生成、编辑、排序、拆分合并、旁白与提示词。"""

from __future__ import annotations

from typing import Any

from fastapi.testclient import TestClient

PROJECTS_URL = "/api/v1/projects"
SHOTS_URL = "/api/v1/shots"


def _project_with_root(client: TestClient) -> tuple[str, str]:
    project = client.post(PROJECTS_URL, json={"title": "分镜测试"}).json()
    node = client.post(
        f"{PROJECTS_URL}/{project['id']}/nodes",
        json={
            "title": "01 雨夜",
            "summary": "林默准备关店",
            "core": "建立世界",
            "parent_id": None,
        },
    ).json()
    return project["id"], node["id"]


def _manual_shot(client: TestClient, project_id: str, **payload: Any) -> dict[str, Any]:
    body = {"narration": "旁白", "visual_description": "画面"}
    body.update(payload)
    response = client.post(f"{PROJECTS_URL}/{project_id}/shots", json=body)
    assert response.status_code == 201, response.text
    return response.json()


def test_manual_shot_crud_and_reorder(client: TestClient) -> None:
    project_id, node_id = _project_with_root(client)
    first = _manual_shot(client, project_id, node_id=node_id)
    second = _manual_shot(client, project_id, narration="第二镜")

    listed = client.get(f"{PROJECTS_URL}/{project_id}/shots").json()
    assert listed["total"] == 2
    assert [item["order_index"] for item in listed["items"]] == [1, 2]

    patched = client.patch(
        f"{SHOTS_URL}/{first['id']}",
        json={"narration": "改过的旁白", "mode": "handoff"},
    )
    assert patched.status_code == 200, patched.text
    assert patched.json()["narration"] == "改过的旁白"
    assert patched.json()["mode"] == "handoff"

    reordered = client.post(
        f"{PROJECTS_URL}/{project_id}/shots/reorder",
        json={"order": [second["id"], first["id"]]},
    )
    assert reordered.status_code == 200, reordered.text
    assert [item["id"] for item in reordered.json()["items"]] == [
        second["id"],
        first["id"],
    ]

    assert client.delete(f"{SHOTS_URL}/{first['id']}").status_code == 204
    remaining = client.get(f"{PROJECTS_URL}/{project_id}/shots").json()
    assert remaining["total"] == 1
    assert remaining["items"][0]["order_index"] == 1


def test_generate_shots_replaces_existing(client: TestClient) -> None:
    project_id, _ = _project_with_root(client)
    _manual_shot(client, project_id)

    response = client.post(
        f"{PROJECTS_URL}/{project_id}/shots:generate",
        json={"mode": "handoff"},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert len(body["shots"]) == 2
    assert body["meta"]["model"]
    assert all(shot["mode"] == "handoff" for shot in body["shots"])
    assert body["shots"][0]["node_id"]

    listed = client.get(f"{PROJECTS_URL}/{project_id}/shots").json()
    assert listed["total"] == 2
    assert [shot["order_index"] for shot in listed["items"]] == [1, 2]


def test_generate_shots_appends_existing(client: TestClient) -> None:
    project_id, _ = _project_with_root(client)
    _manual_shot(client, project_id)

    response = client.post(
        f"{PROJECTS_URL}/{project_id}/shots:generate",
        json={"mode": "handoff", "replace_existing": False},
    )
    assert response.status_code == 200, response.text
    assert len(response.json()["shots"]) == 2

    listed = client.get(f"{PROJECTS_URL}/{project_id}/shots").json()
    assert listed["total"] == 3
    assert [shot["order_index"] for shot in listed["items"]] == [1, 2, 3]


def test_narration_rewrite_and_prompt_generate(client: TestClient) -> None:
    project_id, node_id = _project_with_root(client)
    shot = _manual_shot(client, project_id, node_id=node_id)

    narration = client.post(f"{SHOTS_URL}/{shot['id']}/narration:rewrite", json={})
    assert narration.status_code == 200, narration.text
    assert narration.json()["narration"].startswith("假口语旁白")

    prompt = client.post(f"{SHOTS_URL}/{shot['id']}/prompt:generate", json={})
    assert prompt.status_code == 200, prompt.text
    assert prompt.json()["positive_prompt"].startswith("假正向")
    assert prompt.json()["negative_prompt"].startswith("假负向")


def test_split_and_merge(client: TestClient) -> None:
    project_id, _ = _project_with_root(client)
    first = _manual_shot(client, project_id)
    second = _manual_shot(client, project_id)

    split = client.post(f"{SHOTS_URL}/{first['id']}/split", json={})
    assert split.status_code == 200, split.text
    assert len(split.json()["shots"]) == 2
    total = client.get(f"{PROJECTS_URL}/{project_id}/shots").json()
    assert total["total"] == 3
    assert [shot["order_index"] for shot in total["items"]] == [1, 2, 3]

    merged = client.post(
        "/api/v1/shots:merge",
        json={"shot_ids": [first["id"], second["id"]]},
    )
    assert merged.status_code == 200, merged.text
    assert merged.json()["narration"]
    total = client.get(f"{PROJECTS_URL}/{project_id}/shots").json()
    assert total["total"] == 2
    assert [shot["order_index"] for shot in total["items"]] == [1, 2]


def test_reorder_rejects_partial_order(client: TestClient) -> None:
    project_id, _ = _project_with_root(client)
    first = _manual_shot(client, project_id)
    _manual_shot(client, project_id)

    response = client.post(
        f"{PROJECTS_URL}/{project_id}/shots/reorder",
        json={"order": [first["id"]]},
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "INVALID_ORDER"


def test_unknown_shot_and_empty_path(client: TestClient) -> None:
    assert client.patch(f"{SHOTS_URL}/missing", json={}).status_code == 404
    project = client.post(PROJECTS_URL, json={"title": "空路径"}).json()
    response = client.post(
        f"{PROJECTS_URL}/{project['id']}/shots:generate", json={"mode": "handoff"}
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "EMPTY_PATH"