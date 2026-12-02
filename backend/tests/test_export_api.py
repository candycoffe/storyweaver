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
        manifest = json.loads(archive.read("manifest.json"))
        readme = archive.read("README.md").decode("utf-8")
    # 交接包 v2 的固定骨架
    assert {
        "manifest.json",
        "README.md",
        "story/story.md",
        "bible/settings.md",
        "shots/checks.json",
    } <= names
    # 逐镜一页：001-<slug>.md
    shot_pages = [name for name in names if name.startswith("shots/00")]
    assert len(shot_pages) == 1, shot_pages
    assert manifest["version"] == "2.0"
    assert manifest["counts"]["shots"] == 1
    # README 要交代操作顺序，不能只是一句「请查收」
    assert "操作顺序" in readme
    assert "贴图规则" in readme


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

def _node_titled(
    client: TestClient, project_id: str, title: str, parent_id: str
) -> dict:
    response = client.post(
        f"{PROJECTS_URL}/{project_id}/nodes",
        json={
            "title": title,
            "summary": f"{title} 摘要",
            "content": f"{title} 正文。",
            "parent_id": parent_id,
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


def test_export_blocked_when_path_node_has_no_shot(client: TestClient) -> None:
    """10 节点 7 镜的老问题是「导出照样通过」；现在必须阻断。"""
    project_id = _project(client)
    node1 = _node(client, project_id)
    node2 = _node_titled(client, project_id, "02 第二场", node1["id"])
    # 新节点默认不在活动路径上；必须先选中，路径才会变成 2 个节点。
    selected = client.post(f"/api/v1/nodes/{node2['id']}/select")
    assert selected.status_code == 200, selected.text

    created = client.post(
        f"{PROJECTS_URL}/{project_id}/shots",
        json={
            "node_id": node1["id"],
            "narration": "第一场旁白。",
            "shot_type": "全景",
            "positive_prompt": "雨夜书店",
        },
    )
    assert created.status_code == 201, created.text

    check = client.get(f"{PROJECTS_URL}/{project_id}/export/check")
    assert check.status_code == 200, check.text
    body = check.json()
    assert "E01_COVERAGE" in body["blocking_codes"]
    assert body["blocking_errors"]
    assert body["path_total"] == 2
    assert body["path_covered"] == 1

    blocked = client.get(f"{PROJECTS_URL}/{project_id}/export", params={"format": "md"})
    assert blocked.status_code == 422
    assert blocked.json()["error"]["code"] == "EXPORT_BLOCKED"

    # force=true 允许知情导出
    forced = client.get(
        f"{PROJECTS_URL}/{project_id}/export",
        params={"format": "md", "force": "true"},
    )
    assert forced.status_code == 200


def test_export_not_blocked_when_all_nodes_covered(client: TestClient) -> None:
    project_id = _project(client)
    node1 = _node(client, project_id)
    client.post(
        f"{PROJECTS_URL}/{project_id}/shots",
        json={
            "node_id": node1["id"],
            "narration": "第一场旁白。",
            "shot_type": "全景",
            "positive_prompt": "雨夜书店",
        },
    )
    check = client.get(f"{PROJECTS_URL}/{project_id}/export/check")
    body = check.json()
    assert body["blocking_errors"] == []
    assert body["path_covered"] == body["path_total"] == 1
    ok = client.get(f"{PROJECTS_URL}/{project_id}/export", params={"format": "json"})
    assert ok.status_code == 200


def test_export_blocks_unknown_character_reference(
    client: TestClient, db_session
) -> None:
    """项目里一个角色都没有时，任何角色引用都必然是脏数据，必须报 E02。"""
    project_id = _project(client)
    node1 = _node(client, project_id)
    # 直接写库绕过接口校验，模拟脏数据（模型返回了不存在的引用）
    created = client.post(
        f"{PROJECTS_URL}/{project_id}/shots",
        json={
            "node_id": node1["id"],
            "narration": "旁白。",
            "shot_type": "中景",
            "positive_prompt": "书店内景",
            "character_ids": [],
        },
    )
    assert created.status_code == 201, created.text
    from app.models import Shot
    from app.schemas import dump_json_value

    row = db_session.get(Shot, created.json()["id"])
    row.character_ids_json = dump_json_value(["ghost-id"])
    db_session.commit()

    check = client.get(f"{PROJECTS_URL}/{project_id}/export/check")
    assert check.status_code == 200, check.text
    body = check.json()
    assert body["setting_counts"]["character"] == 0
    assert "E02_UNKNOWN_REF" in body["blocking_codes"]
    assert any("ghost-id" in message for message in body["blocking_errors"])
    blocked = client.get(f"{PROJECTS_URL}/{project_id}/export", params={"format": "md"})
    assert blocked.status_code == 422
    assert blocked.json()["error"]["code"] == "EXPORT_BLOCKED"
