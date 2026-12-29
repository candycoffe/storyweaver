"""长章节分段润色：分段器、长文多次调用、失败回退与保存。"""

from __future__ import annotations

from typing import Any

from fastapi.testclient import TestClient

from app.errors import AppError
from app.llm.long_polish import split_long_text
from app.schemas import GenerationMeta

PROJECTS_URL = "/api/v1/projects"
NODES_URL = "/api/v1/nodes"


def _long_text(paragraphs: int = 300) -> str:
    return "\n\n".join(
        f"第{index}段。他推开门，雨声灌进来，桌上的灯晃了一下。"
        for index in range(paragraphs)
    )


def _create_project(client: TestClient) -> str:
    response = client.post(PROJECTS_URL, json={"title": "长文润色测试"})
    assert response.status_code == 201, response.text
    project_id = response.json()["id"]
    styled = client.patch(
        f"{PROJECTS_URL}/{project_id}",
        json={
            "writing_style": {
                "presets": ["冷幽默讽刺"],
                "custom_presets": [],
                "style": {
                    "primary": "冷幽默讽刺",
                    "narrative_voice": "第三人称限知",
                    "prohibitions": "形容词堆叠；连续比喻；成段内心戏",
                    "granularity": "summary",
                },
                "sample": "他今早起来，发现长了两颗尖牙。",
            }
        },
    )
    assert styled.status_code == 200, styled.text
    return project_id


def _create_node(client: TestClient, project_id: str, content: str) -> dict[str, Any]:
    response = client.post(
        f"{PROJECTS_URL}/{project_id}/nodes",
        json={
            "title": "01 长章",
            "summary": "他推门进来",
            "core": "建立异常",
            "content": content,
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


def _meta(model: str = "fake-long") -> GenerationMeta:
    return GenerationMeta(
        model=model,
        prompt_tokens=10,
        completion_tokens=5,
        style_hash="a" * 12,
        temperature=1.2,
        thinking=False,
    )


def _chunk_from_user(user: str) -> str:
    marker = "【本段正文】\n"
    return user.split(marker, 1)[1].split("\n\n【", 1)[0]


def test_split_long_text_covers_source_without_cutting_sentences() -> None:
    text = _long_text()
    chunks = split_long_text(text, chunk_chars=2500, overlap_chars=200)
    assert len(chunks) >= 3
    assert "".join(chunk.text for chunk in chunks) == text
    assert all(len(chunk.text) <= 2500 for chunk in chunks)
    assert all(len(chunk.context_prefix) <= 200 for chunk in chunks)
    assert [chunk.index for chunk in chunks] == list(range(len(chunks)))
    assert all(chunk.text.endswith("。\n\n") or chunk.text.endswith("。") for chunk in chunks)


def test_split_long_text_handles_empty_and_long_single_paragraph() -> None:
    assert split_long_text("") == []
    text = "这是没有段落分隔的长句。" * 500
    chunks = split_long_text(text, chunk_chars=1000, overlap_chars=100)
    assert len(chunks) > 1
    assert "".join(chunk.text for chunk in chunks) == text
    assert all(len(chunk.text) <= 1000 for chunk in chunks)


def test_long_polish_uses_multiple_chunks(
    client: TestClient, monkeypatch: Any
) -> None:
    project_id = _create_project(client)
    original = _long_text()
    node = _create_node(client, project_id, original)
    calls: list[dict[str, str]] = []

    def fake_generate_text(
        *, project: Any, session: Any, endpoint: str, system: str, user: str,
        deadline: float | None = None, mode: str = "generate",
    ):
        calls.append({"system": system, "user": user, "endpoint": endpoint})
        return "润色：" + _chunk_from_user(user), _meta()

    import app.routers.tree as tree_router

    monkeypatch.setattr(tree_router, "_generate_text", fake_generate_text)
    response = client.post(
        f"{NODES_URL}/{node['id']}/content:polish", json={
            "preview": True, "instruction": "把长句改为短句",
            "settings": {"constraints": "保持叙事视角"},
        }
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert len(calls) >= 3
    assert all("把长句改为短句" in call["user"] and "保持叙事视角" in call["user"] for call in calls)
    assert all("【文风合同】" in call["system"] for call in calls)
    assert all("【本段正文】" in call["user"] for call in calls)
    assert all("不得压缩" in call["user"] for call in calls)
    assert all("80%" in call["user"] for call in calls)
    assert body["content"].count("润色：") == len(calls)
    assert body["context_manifest"] is None
    assert any("长文分段润色" in note for note in body["quality"]["notes"])
    assert body["quality"]["degraded"] is False


def test_long_polish_retries_short_chunk(
    client: TestClient, monkeypatch: Any
) -> None:
    project_id = _create_project(client)
    original = _long_text()
    node = _create_node(client, project_id, original)
    attempts: dict[str, int] = {}

    def fake_generate_text(
        *, project: Any, session: Any, endpoint: str, system: str, user: str,
        deadline: float | None = None, mode: str = "generate",
    ):
        chunk_text = _chunk_from_user(user)
        attempts[chunk_text] = attempts.get(chunk_text, 0) + 1
        if "上次输出过短" in user:
            return "润色：" + chunk_text, _meta()
        return "短", _meta()

    import app.routers.tree as tree_router

    monkeypatch.setattr(tree_router, "_generate_text", fake_generate_text)
    response = client.post(
        f"{NODES_URL}/{node['id']}/content:polish", json={"preview": True}
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert all(count == 2 for count in attempts.values())
    assert body["content"].count("润色：") == len(attempts)
    assert not any("已保留原文" in note for note in body["quality"]["notes"])


def test_long_polish_keeps_original_when_retry_still_short(
    client: TestClient, monkeypatch: Any
) -> None:
    project_id = _create_project(client)
    original = _long_text()
    node = _create_node(client, project_id, original)

    def fake_generate_text(
        *, project: Any, session: Any, endpoint: str, system: str, user: str,
        deadline: float | None = None, mode: str = "generate",
    ):
        return "短", _meta()

    import app.routers.tree as tree_router

    monkeypatch.setattr(tree_router, "_generate_text", fake_generate_text)
    response = client.post(
        f"{NODES_URL}/{node['id']}/content:polish", json={"preview": True}
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["content"].strip() == original.strip()
    assert any("已保留原文" in note for note in body["quality"]["notes"])


def test_short_polish_still_single_call(
    client: TestClient, monkeypatch: Any
) -> None:
    project_id = _create_project(client)
    node = _create_node(client, project_id, "短正文。")
    calls: list[str] = []

    def fake_generate_text(
        *, project: Any, session: Any, endpoint: str, system: str, user: str,
        deadline: float | None = None, mode: str = "generate",
    ):
        calls.append(endpoint)
        return "润色：短正文。", _meta()

    import app.routers.tree as tree_router

    monkeypatch.setattr(tree_router, "_generate_text", fake_generate_text)
    response = client.post(
        f"{NODES_URL}/{node['id']}/content:polish", json={"preview": True}
    )
    assert response.status_code == 200, response.text
    assert len(calls) == 1


def test_long_polish_chunk_failure_returns_original(
    client: TestClient, monkeypatch: Any
) -> None:
    project_id = _create_project(client)
    original = _long_text()
    node = _create_node(client, project_id, original)

    def failing_generate_text(
        *, project: Any, session: Any, endpoint: str, system: str, user: str,
        deadline: float | None = None, mode: str = "generate",
    ):
        if "第 2/" in user:
            raise AppError(504, "LLM_TIMEOUT", "模型超时", True)
        return "润色：" + _chunk_from_user(user), _meta()

    import app.routers.tree as tree_router

    monkeypatch.setattr(tree_router, "_generate_text", failing_generate_text)
    response = client.post(
        f"{NODES_URL}/{node['id']}/content:polish", json={"preview": True}
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["content"] == original
    assert body["quality"]["degraded"] is True
    assert any("第 2/" in note for note in body["quality"]["notes"])


def test_long_polish_save_records_one_revision(
    client: TestClient, monkeypatch: Any
) -> None:
    project_id = _create_project(client)
    original = _long_text()
    node = _create_node(client, project_id, original)

    def fake_generate_text(
        *, project: Any, session: Any, endpoint: str, system: str, user: str,
        deadline: float | None = None, mode: str = "generate",
    ):
        return "润色：" + _chunk_from_user(user), _meta()

    import app.routers.tree as tree_router

    monkeypatch.setattr(tree_router, "_generate_text", fake_generate_text)
    response = client.post(f"{NODES_URL}/{node['id']}/content:polish", json={})
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["content"].startswith("润色：")

    revisions = client.get(f"{NODES_URL}/{node['id']}/revisions").json()["revisions"]
    assert len(revisions) == 1
    assert revisions[0]["content"] == original