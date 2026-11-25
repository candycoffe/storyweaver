"""W3：导出检查、Markdown 预览、JSON/ZIP 下载。"""

from __future__ import annotations

import io
import json
import zipfile

from fastapi.testclient import TestClient

PROJECTS_URL = "/api/v1/projects"


def _project(client: TestClient, title: str = "导出测试") -> str:
    response = client.post(PROJECTS_URL, json={"title": title})
    assert response.status_code == 201, response.text
    project_id = response.json()["id"]
    client.patch(
        f"{PROJECTS_URL}/{project_id}",
        json={
            "story_bible": {
                "logline": "一个雨夜书店的故事。",
                "characters": "林默：店主",
                "world": "南方小城",
                "tone": "克制",
                "rules": "书不能离开书店",
                "ending_direction": "留白",
            },
            "writing_style": {"presets": ["散文"], "description": "短句"},
            "visual_style": {"presets": ["胶片"], "description": "低饱和"},
        },
    )
    return project_id


def _node(client: TestClient, project_id: str, content: str = "雨落在玻璃门上。") -> dict:
    response = client.post(
        f"{PROJECTS_URL}/{project_id}/nodes",
        json={
            "title": "01 雨夜",
            "summary": "林默准备关店",
            "core": "建立世界",
            "content": content,
            "parent_id": None,
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


def _shot(client: TestClient, project_id: str) -> dict:
    response = client.post(
        f"{PROJECTS_URL}/{project_id}/shots",
        json={
            "narration": "深夜十一点，旧书店还亮着灯。",
            "visual_description": "雨夜街角旧书店",
            "shot_type": "全景",
            "positive_prompt": "雨夜旧书店，暖黄灯光",
            "negative_prompt": "文字水印",
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


def test_check_preview_json_and_zip(client: TestClient) -> None:
    project_id = _project(client)
    _node(client, project_id)
    _shot(client, project_id)
    client.post(
        f"{PROJECTS_URL}/{project_id}/setting-items",
        json={"type": "character", "name": "林默", "role": "主角"},
    )

    check = client.get(f"{PROJECTS_URL}/{project_id}/export/check")
    assert check.status_code == 200, check.text
    body = check.json()
    assert body["story_bible"] is True
    assert body["setting_counts"]["character"] == 1
    assert body["shot_count"] == 1

    preview = client.get(f"{PROJECTS_URL}/{project_id}/export/preview")
    assert preview.status_code == 200
    assert "# 导出测试" in preview.text
    assert "## 1. 故事圣经" in preview.text
    assert "## 6. 分镜表" in preview.text

    json_export = client.get(
        f"{PROJECTS_URL}/{project_id}/export", params={"format": "json"}
    )
    assert json_export.status_code == 200
    payload = json.loads(json_export.content)
    assert payload["version"] == "1.0"
    assert payload["story"]["nodes"][0]["title"] == "01 雨夜"
    assert len(payload["shots"]) == 1

    zip_export = client.get(
        f"{PROJECTS_URL}/{project_id}/export", params={"format": "zip"}
    )
    assert zip_export.status_code == 200
    with zipfile.ZipFile(io.BytesIO(zip_export.content)) as archive:
        names = set(archive.namelist())
    assert {"export.md", "export.json"} <= names


def test_export_only_active_path(client: TestClient) -> None:
    project_id = _project(client)
    root = _node(client, project_id, content="根正文")
    left = client.post(
        f"{PROJECTS_URL}/{project_id}/nodes",
        json={"title": "02 左", "summary": "左", "parent_id": root["id"]},
    ).json()
    right = client.post(
        f"{PROJECTS_URL}/{project_id}/nodes",
        json={"title": "02 右", "summary": "右", "parent_id": root["id"]},
    ).json()
    client.post(f"/api/v1/nodes/{left['id']}/select")

    payload = json.loads(
        client.get(
            f"{PROJECTS_URL}/{project_id}/export", params={"format": "json"}
        ).content
    )
    titles = [node["title"] for node in payload["story"]["nodes"]]
    assert titles == ["01 雨夜", "02 左"]
    assert right["id"] not in payload["story"]["active_path"]


def test_missing_content_warning(client: TestClient) -> None:
    project_id = _project(client)
    _node(client, project_id, content="")
    check = client.get(f"{PROJECTS_URL}/{project_id}/export/check").json()
    assert check["missing_content_nodes"] == ["01 雨夜"]
    assert any("没有正文" in warning for warning in check["warnings"])


def test_unknown_project_export(client: TestClient) -> None:
    response = client.get(f"{PROJECTS_URL}/missing/export/check")
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "PROJECT_NOT_FOUND"