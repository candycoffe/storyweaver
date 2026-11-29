"""W3：设定集 CRUD、AI 生成与参考图上传。"""

from __future__ import annotations

from types import SimpleNamespace

from fastapi.testclient import TestClient

PROJECTS_URL = "/api/v1/projects"


def _project(client: TestClient) -> str:
    response = client.post(PROJECTS_URL, json={"title": "设定集测试"})
    assert response.status_code == 201, response.text
    return response.json()["id"]


def _create(client: TestClient, project_id: str, **payload):
    body = {"type": "character", "name": "林默"}
    body.update(payload)
    response = client.post(f"{PROJECTS_URL}/{project_id}/setting-items", json=body)
    assert response.status_code == 201, response.text
    return response.json()


def test_create_list_filter_and_patch(client: TestClient) -> None:
    project_id = _project(client)
    character = _create(client, project_id, role="主角", tags=["短发"])
    scene = _create(client, project_id, type="scene", name="旧书店")

    listed = client.get(f"{PROJECTS_URL}/{project_id}/setting-items").json()
    assert listed["total"] == 2

    filtered = client.get(
        f"{PROJECTS_URL}/{project_id}/setting-items", params={"type": "character"}
    ).json()
    assert filtered["total"] == 1
    assert filtered["items"][0]["id"] == character["id"]

    response = client.patch(
        f"/api/v1/setting-items/{character['id']}",
        json={
            "description": "三十岁的旧书店店主",
            "traits": {"age": "30", "signature": "左眉疤"},
            "tags": ["短发", "灰外套"],
        },
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["description"] == "三十岁的旧书店店主"
    assert body["traits"]["signature"] == "左眉疤"
    assert body["tags"] == ["短发", "灰外套"]

    assert client.delete(f"/api/v1/setting-items/{scene['id']}").status_code == 204
    assert (
        client.get(f"{PROJECTS_URL}/{project_id}/setting-items").json()["total"] == 1
    )


def test_generate_setting_item_with_fake_provider(client: TestClient) -> None:
    project_id = _project(client)
    item = _create(client, project_id)

    response = client.post(
        f"/api/v1/setting-items/{item['id']}/generate",
        json={"instruction": "更具体"},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert "假设定描述" in body["item"]["description"]
    assert body["item"]["traits"]["signature"]
    assert body["item"]["view_prompts"]["front"]
    assert body["item"]["tags"]
    assert body["meta"]["model"]


def test_generate_setting_preserves_aliases_and_merges_tags(
    client: TestClient,
) -> None:
    project_id = _project(client)
    item = _create(client, project_id, tags=["旧标签", "保留标签"])
    patched = client.patch(
        f"/api/v1/setting-items/{item['id']}",
        json={
            "traits": {"aliases": ["小岚"], "age": "20"},
            "tags": ["旧标签", "保留标签"],
        },
    )
    assert patched.status_code == 200, patched.text

    response = client.post(
        f"/api/v1/setting-items/{item['id']}/generate",
        json={"instruction": "更具体"},
    )
    assert response.status_code == 200, response.text
    body = response.json()["item"]
    assert "小岚" in body["traits"]["aliases"]
    assert body["traits"]["age"] == "30"
    assert body["traits"]["signature"]
    assert body["tags"][:2] == ["旧标签", "保留标签"]
    assert "假标签" in body["tags"] and "测试" in body["tags"]
    assert len(body["tags"]) == len(set(body["tags"]))


def test_upload_reference_images_and_limit(
    client: TestClient, monkeypatch, tmp_path
) -> None:
    project_id = _project(client)
    item = _create(client, project_id)
    monkeypatch.setattr(
        "app.routers.settings.get_settings",
        lambda: SimpleNamespace(upload_dir=str(tmp_path)),
    )

    for index in range(3):
        response = client.post(
            f"/api/v1/setting-items/{item['id']}/references",
            files={"file": (f"ref{index}.png", b"\x89PNG\r\n\x1a\n", "image/png")},
        )
        assert response.status_code == 201, response.text

    body = response.json()
    assert len(body["reference_images"]) == 3
    assert body["reference_images"][0]["path"].startswith("/uploads/")

    fourth = client.post(
        f"/api/v1/setting-items/{item['id']}/references",
        files={"file": ("ref4.png", b"\x89PNG\r\n\x1a\n", "image/png")},
    )
    assert fourth.status_code == 400
    assert fourth.json()["error"]["code"] == "TOO_MANY_REFERENCES"


def test_upload_rejects_non_image(client: TestClient, monkeypatch, tmp_path) -> None:
    project_id = _project(client)
    item = _create(client, project_id)
    monkeypatch.setattr(
        "app.routers.settings.get_settings",
        lambda: SimpleNamespace(upload_dir=str(tmp_path)),
    )
    response = client.post(
        f"/api/v1/setting-items/{item['id']}/references",
        files={"file": ("notes.txt", b"hello", "text/plain")},
    )
    assert response.status_code == 415
    assert response.json()["error"]["code"] == "UNSUPPORTED_IMAGE_TYPE"


def test_unknown_project_or_item(client: TestClient) -> None:
    assert client.get(f"{PROJECTS_URL}/missing/setting-items").status_code == 404
    assert (
        client.post("/api/v1/setting-items/missing/generate", json={}).status_code
        == 404
    )