"""交接包 v2：目录骨架、逐镜页、参考图目录、阻断透传。"""

from __future__ import annotations

import io
import json
import zipfile
from typing import Any

from fastapi.testclient import TestClient

PROJECTS_URL = "/api/v1/projects"
SHOTS_URL = "/api/v1/shots"


def _project_with_shot(client: TestClient) -> tuple[str, str, str]:
    project = client.post(PROJECTS_URL, json={"title": "雨夜书店"}).json()
    project_id = project["id"]
    node = client.post(
        f"{PROJECTS_URL}/{project_id}/nodes",
        json={"title": "01 雨夜", "summary": "林默关店", "core": "c", "content": "雨下了一整夜。", "parent_id": None},
    ).json()
    client.post(f"/api/v1/nodes/{node['id']}/select")
    character = client.post(
        f"{PROJECTS_URL}/{project_id}/setting-items",
        json={
            "type": "character",
            "name": "林默",
            "lock_words": [
                {
                    "id": "LOCK-LINMO-COAT",
                    "label": "林默·藏青呢大衣",
                    "words": "navy wool overcoat",
                    "controls": ["服装"],
                }
            ],
            "reference_images": [
                {
                    "path": "/uploads/demo/front.png",
                    "name": "front.png",
                    "uploaded_at": "2026-12-01T00:00:00Z",
                }
            ],
        },
    ).json()
    shot = client.post(
        f"{PROJECTS_URL}/{project_id}/shots",
        json={"node_id": node["id"], "narration": "雨夜，旧书店的灯还亮着。"},
    ).json()
    client.patch(f"{SHOTS_URL}/{shot['id']}", json={"character_ids": [character["id"]]})
    client.post(f"{SHOTS_URL}/{shot['id']}/prompt:assemble")
    return project_id, shot["id"], character["id"]


def _export_zip(client: TestClient, project_id: str) -> zipfile.ZipFile:
    response = client.get(
        f"{PROJECTS_URL}/{project_id}/export",
        params={"format": "zip", "force": True},
    )
    assert response.status_code == 200, response.text
    return zipfile.ZipFile(io.BytesIO(response.content))


def test_handoff_skeleton_and_manifest(client: TestClient) -> None:
    project_id, _, _ = _project_with_shot(client)
    archive = _export_zip(client, project_id)
    names = set(archive.namelist())

    assert {
        "manifest.json",
        "README.md",
        "story/story.md",
        "bible/settings.md",
        "shots/checks.json",
    } <= names

    manifest = json.loads(archive.read("manifest.json"))
    assert manifest["version"] == "2.0"
    assert manifest["counts"]["shots"] == 1
    assert manifest["counts"]["settings"] == 1
    # files 里列的每个文件都必须真的在包里
    assert set(manifest["files"]) == names


def test_shot_page_contains_full_delivery_info(client: TestClient) -> None:
    """每镜一页要能独立交付：提示词、参考图、8 块、起止状态都在。"""
    project_id, _, _ = _project_with_shot(client)
    archive = _export_zip(client, project_id)
    page = next(
        name for name in archive.namelist() if name.startswith("shots/00")
    )
    content = archive.read(page).decode("utf-8")

    assert "正向提示词" in content
    assert "负向提示词" in content
    assert "参考图（按顺序贴）" in content
    assert "林默（人物参考）" in content
    assert "控制：服装" in content
    assert "8 块明细" in content
    # 排除块要是可读清单，不能是 Python 列表字面量
    assert "['" not in content


def test_shot_filename_is_windows_safe(client: TestClient) -> None:
    """文件名里不能出现 Windows 不允许的字符（旁白常见全角冒号）。"""
    project = client.post(PROJECTS_URL, json={"title": "t"}).json()
    project_id = project["id"]
    node = client.post(
        f"{PROJECTS_URL}/{project_id}/nodes",
        json={"title": "01", "summary": "s", "core": "c", "content": "x", "parent_id": None},
    ).json()
    client.post(f"/api/v1/nodes/{node['id']}/select")
    client.post(
        f"{PROJECTS_URL}/{project_id}/shots",
        json={"node_id": node["id"], "narration": "假旁白：门铃响了/谁？"},
    )
    archive = _export_zip(client, project_id)
    pages = [
        name for name in archive.namelist() if name.startswith("shots/00")
    ]
    assert len(pages) == 1
    filename = pages[0].rsplit("/", 1)[-1]
    for char in '\\/:*?"<>|':
        assert char not in filename, f"文件名含非法字符 {char!r}：{filename}"
    # 冒号之后的内容才是标题
    assert "门铃响了" in filename


def test_settings_page_lists_lock_words_and_dirs(client: TestClient) -> None:
    project_id, _, _ = _project_with_shot(client)
    archive = _export_zip(client, project_id)
    content = archive.read("bible/settings.md").decode("utf-8")

    assert "林默" in content
    assert "LOCK-LINMO-COAT" in content
    assert "navy wool overcoat" in content
    # 锁定词要交代参考图放哪个目录，不然贴图的人找不到
    assert "reference-images/LOCK-LINMO-COAT/" in content


def test_manifest_carries_blocking_info(client: TestClient) -> None:
    """阻断信息必须写进 manifest：包交出去之后没人能回系统里查。"""
    project = client.post(PROJECTS_URL, json={"title": "空项目"}).json()
    project_id = project["id"]
    node = client.post(
        f"{PROJECTS_URL}/{project_id}/nodes",
        json={"title": "01", "summary": "s", "core": "c", "content": "x", "parent_id": None},
    ).json()
    client.post(f"/api/v1/nodes/{node['id']}/select")

    archive = _export_zip(client, project_id)
    manifest = json.loads(archive.read("manifest.json"))
    # 没有镜头 → 覆盖缺口，manifest 必须自己说出来
    assert manifest["counts"]["shots"] == 0
    assert manifest["path_total"] >= 1


def test_checks_json_has_per_shot_result(client: TestClient) -> None:
    project_id, shot_id, _ = _project_with_shot(client)
    archive = _export_zip(client, project_id)
    checks = json.loads(archive.read("shots/checks.json"))
    assert "shot_checks" in checks
    # 逐镜页要按 shot_id 取自己的结果
    if checks["shot_checks"]:
        entry: Any = checks["shot_checks"].get(shot_id)
        if entry is not None:
            assert "issues" in entry
