"""节拍卡的导出（方案 §3.3「支持导出」）。

三处都要有：Markdown 导出、JSON 导出、交接包 ZIP。交接包是交给外部的
那一份，作者的章节规划漏掉就等于没交。
"""

from __future__ import annotations

import io
import json
import zipfile

from fastapi.testclient import TestClient

PROJECTS_URL = "/api/v1/projects"


def _project(client: TestClient, title: str = "节拍导出") -> str:
    response = client.post(PROJECTS_URL, json={"title": title})
    assert response.status_code == 201, response.text
    return response.json()["id"]


def _node(
    client: TestClient, project_id: str, title: str = "第一章", parent_id: str | None = None
) -> str:
    response = client.post(
        PROJECTS_URL + "/" + project_id + "/nodes",
        json={
            "title": title,
            "summary": "摘要",
            "core": "核心",
            "content": "正文",
            "parent_id": parent_id,
        },
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


def _create(client: TestClient, project_id: str, node_id: str, **payload) -> dict:
    body = {"title": "钟楼下的对质", "kind": "scene", "detail": "两人隔雨对望"}
    body.update(payload)
    response = client.post(
        PROJECTS_URL + "/" + project_id + "/nodes/" + node_id + "/beats", json=body
    )
    assert response.status_code == 201, response.text
    return response.json()


def _export(client: TestClient, project_id: str, fmt: str):
    return client.get(
        PROJECTS_URL + "/" + project_id + "/export", params={"format": fmt}
    )


def test_beats_are_exported_in_markdown(client: TestClient) -> None:
    """Markdown 导出里，节拍卡跟着章节一起出现。"""
    project_id = _project(client)
    node_id = _node(client, project_id)
    _create(client, project_id, node_id)

    response = _export(client, project_id, "md")
    assert response.status_code == 200, response.text
    text = response.text
    assert "钟楼下的对质" in text, text[:400]
    assert "[场景]" in text, text[:400]
    assert "两人隔雨对望" in text, text[:400]
    assert "（计划）" in text, text[:400]


def test_beats_are_exported_in_json(client: TestClient) -> None:
    """JSON 导出里 story.beats 带 node_id，外部能对上是哪一章。"""
    project_id = _project(client)
    node_id = _node(client, project_id)
    _create(client, project_id, node_id)

    response = _export(client, project_id, "json")
    assert response.status_code == 200, response.text
    beats = response.json()["story"]["beats"]
    assert len(beats) == 1, beats
    assert beats[0]["node_id"] == node_id
    assert beats[0]["title"] == "钟楼下的对质"
    assert beats[0]["status"] == "planned"
    assert beats[0]["detail"] == "两人隔雨对望"


def test_beats_of_other_nodes_are_not_exported(client: TestClient) -> None:
    """导出只含当前路径：不在路径上的节点，它的卡不进包。"""
    project_id = _project(client)
    root = _node(client, project_id, "根")
    first = _node(client, project_id, "分支一", parent_id=root)
    second = _node(client, project_id, "分支二", parent_id=root)

    # 选中哪条分支，当前路径就是哪条；另一个分支上的卡不该进包。
    selected = client.post("/api/v1/nodes/" + first + "/select")
    assert selected.status_code == 200, selected.text
    on_path = first
    off_path = second
    _create(client, project_id, on_path, title="路径内的卡")
    _create(client, project_id, off_path, title="路径外的卡")

    response = _export(client, project_id, "json")
    titles = [item["title"] for item in response.json()["story"]["beats"]]
    assert titles == ["路径内的卡"], titles


def test_clearing_detail_removes_it(client: TestClient) -> None:
    """编辑时把补充清空，等于删掉这段补充（前端传的是空串）。"""
    project_id = _project(client)
    node_id = _node(client, project_id)
    beat = _create(client, project_id, node_id)

    response = client.patch(
        PROJECTS_URL + "/" + project_id + "/beats/" + beat["id"],
        json={"detail": ""},
    )
    assert response.status_code == 200, response.text
    assert response.json()["detail"] == ""
    assert response.json()["title"] == "钟楼下的对质"


def test_handoff_package_contains_beats(client: TestClient) -> None:
    """交接包 story.md 里有节拍卡，manifest 记张数。"""
    project_id = _project(client)
    node_id = _node(client, project_id)
    _create(client, project_id, node_id)

    response = _export(client, project_id, "zip")
    assert response.status_code == 200, response.text
    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
        names = archive.namelist()
        story_name = next(name for name in names if name.endswith("story.md"))
        text = archive.read(story_name).decode("utf-8")
        manifest = json.loads(archive.read("manifest.json").decode("utf-8"))
    assert "钟楼下的对质" in text, text[:400]
    assert manifest["counts"]["beats"] == 1, manifest["counts"]
