"""12.14 大纲：读写 / AI 生成预览 / 候选与开篇归属 / 正文上下文注入。"""

from __future__ import annotations

import json
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.llm.base import LLMResult
from app.llm.context_pack import build_content_context
from app.llm.providers import FakeProvider
from app.models import LLMCall, Node, OutlineItem, Project
from app.services import outline as outline_service

PROJECTS_URL = "/api/v1/projects"
NODES_URL = "/api/v1/nodes"

OUTLINE_TEXTS = ["修表，发现表慢那天有人失踪", "去档案馆查报纸，被拒", "找到父亲的笔记"]


class ScriptedProvider:
    """按测试指定 payload 返回 JSON，并记录每次 prompt。"""

    name = "scripted"
    model = "scripted"

    def __init__(self, payloads: list[dict[str, Any]]) -> None:
        self.payloads = payloads
        self.calls: list[dict[str, str]] = []
        self._index = 0

    def generate_text(
        self, *, system: str, user: str, max_tokens: int, **kwargs: Any
    ) -> LLMResult:
        raise AssertionError("大纲与候选只应调用 generate_json")

    def generate_json(
        self, *, system: str, user: str, max_tokens: int, task: str, **kwargs: Any
    ) -> LLMResult:
        self.calls.append({"task": task, "system": system, "user": user})
        index = min(self._index, len(self.payloads) - 1)
        self._index += 1
        return LLMResult(
            text=json.dumps(self.payloads[index], ensure_ascii=False),
            model=self.model,
        )


class RecordingFakeProvider(FakeProvider):
    """在 fake provider 的基础上记录 prompt，便于断言「大纲块」是否注入。"""

    def __init__(self) -> None:
        super().__init__(model="fake-test")
        self.prompts: list[str] = []

    def generate_json(
        self, *, system: str, user: str, max_tokens: int, task: str, **kwargs: Any
    ) -> LLMResult:
        self.prompts.append(user)
        return super().generate_json(
            system=system, user=user, max_tokens=max_tokens, task=task, **kwargs
        )


def _use_outline_provider(
    monkeypatch: pytest.MonkeyPatch, payloads: list[dict[str, Any]]
) -> ScriptedProvider:
    provider = ScriptedProvider(payloads)
    monkeypatch.setattr(
        "app.routers.outline.build_provider", lambda settings: provider
    )
    return provider


def _use_tree_provider(
    monkeypatch: pytest.MonkeyPatch, provider: Any
) -> Any:
    monkeypatch.setattr("app.routers.tree.build_provider", lambda settings: provider)
    return provider


def _create_project(
    client: TestClient,
    *,
    title: str = "慢七分钟的表",
    inspiration: str | None = "修表匠发现父亲的表慢了七分钟",
) -> dict[str, Any]:
    payload: dict[str, Any] = {"title": title}
    if inspiration is not None:
        payload["inspiration"] = inspiration
    response = client.post(PROJECTS_URL, json=payload)
    assert response.status_code == 201, response.text
    return response.json()


def _outline(client: TestClient, project_id: str) -> dict[str, Any]:
    response = client.get(f"{PROJECTS_URL}/{project_id}/outline")
    assert response.status_code == 200, response.text
    return response.json()


def _save(
    client: TestClient,
    project_id: str,
    items: list[dict[str, Any]],
) -> dict[str, Any]:
    response = client.put(
        f"{PROJECTS_URL}/{project_id}/outline", json={"items": items}
    )
    assert response.status_code == 200, response.text
    return response.json()


def _save_texts(client: TestClient, project_id: str, texts: list[str]) -> list[str]:
    saved = _save(client, project_id, [{"text": text} for text in texts])
    return [item["id"] for item in saved["items"]]


def _node(client: TestClient, project_id: str, **payload: Any) -> dict[str, Any]:
    response = client.post(f"{PROJECTS_URL}/{project_id}/nodes", json=payload)
    assert response.status_code == 201, response.text
    return response.json()


def _path(client: TestClient, project_id: str) -> list[dict[str, Any]]:
    """建一条「根 → 子」的当前路径。"""
    root = _node(client, project_id, title="慢七分钟", summary="林默发现父亲的表慢了七分钟")
    child = _node(
        client,
        project_id,
        parent_id=root["id"],
        title="档案馆",
        summary="林默去档案馆查旧报纸，被拒绝",
    )
    response = client.post(f"{NODES_URL}/{child['id']}/select")
    assert response.status_code == 200, response.text
    return [root, child]


def _tree_node(client: TestClient, project_id: str, node_id: str) -> dict[str, Any]:
    response = client.get(f"{PROJECTS_URL}/{project_id}/tree")
    assert response.status_code == 200, response.text
    return next(node for node in response.json()["nodes"] if node["id"] == node_id)


# --- 读写 ---


def test_outline_starts_empty_and_roundtrips(client: TestClient) -> None:
    project_id = _create_project(client)["id"]

    empty = _outline(client, project_id)
    assert {key:empty[key] for key in ('items','total','active_path')} == {"items": [], "total": 0, "active_path": []}
    assert len(empty['revision']) == 64

    saved = _save_texts(client, project_id, OUTLINE_TEXTS)
    body = _outline(client, project_id)
    assert [item["text"] for item in body["items"]] == OUTLINE_TEXTS
    assert [item["order_index"] for item in body["items"]] == [0, 1, 2]
    assert all(item["source"] == "human" for item in body["items"])
    assert body["total"] == 3

    # 整体保存：带 id 更新/重排，不带 id 新增，缺席删除。
    first, second, third = saved
    body = _save(
        client,
        project_id,
        [
            {"id": third, "text": OUTLINE_TEXTS[2]},
            {"id": first, "text": "修表，发现那天有人失踪"},
            {"text": "笔记缺页，去找父亲旧友"},
        ],
    )
    ids = [item["id"] for item in body["items"]]
    assert ids[0] == third and ids[1] == first
    assert ids[2] not in saved
    assert body["items"][1]["text"] == "修表，发现那天有人失踪"
    assert [item["order_index"] for item in body["items"]] == [0, 1, 2]
    assert _outline(client, project_id)["total"] == 3


def test_outline_save_assigns_nodes_and_unassigns_on_delete(
    client: TestClient,
) -> None:
    project_id = _create_project(client)["id"]
    root, child = _path(client, project_id)

    saved = _save(
        client,
        project_id,
        [
            {"text": OUTLINE_TEXTS[0], "node_ids": [child["id"]]},
            {"text": OUTLINE_TEXTS[1]},
            {"text": OUTLINE_TEXTS[2]},
        ],
    )
    item_ids = [item["id"] for item in saved["items"]]
    assert saved["items"][0]["nodes"] == [
        {
            "id": child["id"],
            "title": "档案馆",
            "status": "selected",
            "on_active_path": True,
        }
    ]
    assert saved["active_path"] == [root["id"], child["id"]]

    # PATCH 改归属：根节点归到第 3 条。
    response = client.patch(
        f"{NODES_URL}/{root['id']}", json={"outline_item_id": item_ids[2]}
    )
    assert response.status_code == 200, response.text
    body = _outline(client, project_id)
    assert [node["id"] for node in body["items"][2]["nodes"]] == [root["id"]]

    # 删除第 1 条：它下面的子节点变为未归属；其他条目不动。
    _save(
        client,
        project_id,
        [
            {"id": item_ids[1], "text": OUTLINE_TEXTS[1]},
            {"id": item_ids[2], "text": OUTLINE_TEXTS[2]},
        ],
    )
    assert _tree_node(client, project_id, child["id"])["outline_item_id"] is None
    assert _tree_node(client, project_id, root["id"])["outline_item_id"] == item_ids[2]


def test_outline_save_validates_input(client: TestClient) -> None:
    project_id = _create_project(client)["id"]
    other_id = _create_project(client, title="别的项目")["id"]

    blank = client.put(
        f"{PROJECTS_URL}/{project_id}/outline", json={"items": [{"text": "  "}]}
    )
    assert blank.status_code == 422

    too_long = client.put(
        f"{PROJECTS_URL}/{project_id}/outline",
        json={"items": [{"text": "长" * 201}]},
    )
    assert too_long.status_code == 422

    missing = client.put(
        f"{PROJECTS_URL}/{project_id}/outline",
        json={"items": [{"id": "no-such-item", "text": "不存在的条目"}]},
    )
    assert missing.status_code == 409
    assert missing.json()["error"]["code"] == "OUTLINE_ITEM_NOT_FOUND"

    [item_id] = _save_texts(client, project_id, ["第一条"])
    duplicate = client.put(
        f"{PROJECTS_URL}/{project_id}/outline",
        json={"items": [{"id": item_id, "text": "A"}, {"id": item_id, "text": "B"}]},
    )
    assert duplicate.status_code == 422
    assert duplicate.json()["error"]["code"] == "OUTLINE_ITEM_DUPLICATE"

    # 空列表允许：清空大纲。
    assert _save(client, project_id, [])["total"] == 0
    assert _outline(client, other_id)["total"] == 0


# --- AI 生成预览 ---


def test_outline_generate_is_preview_and_maps_path_nodes(
    client: TestClient, db_session: Session
) -> None:
    project_id = _create_project(client)["id"]
    root, child = _path(client, project_id)

    response = client.post(f"{PROJECTS_URL}/{project_id}/outline:generate", json={})
    assert response.status_code == 200, response.text
    body = response.json()
    assert len(body["items"]) == 14
    assert body["items"][0]["node_ids"] == [root["id"]]
    assert body["items"][0]["node_titles"] == [root["title"]]
    assert body["items"][1]["node_ids"] == [child["id"]]
    assert body["items"][2]["node_ids"] == []
    assert body["warnings"] == []
    assert body["meta"]["model"]

    # 只预览：大纲表仍然为空，但调用有审计记录。
    assert _outline(client, project_id)["items"] == []
    endpoints = db_session.scalars(select(LLMCall.endpoint)).all()
    assert endpoints == ["outline:generate"]


def test_outline_generate_requires_a_source(client: TestClient) -> None:
    project_id = _create_project(client, inspiration=None)["id"]

    response = client.post(f"{PROJECTS_URL}/{project_id}/outline:generate", json={})
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "OUTLINE_SOURCE_REQUIRED"

    # 只有一句话梗概（故事事实）也算有来源。
    patched = client.patch(
        f"{PROJECTS_URL}/{project_id}",
        json={"story_bible": {"logline": "修表匠查出小镇失踪案"}},
    )
    assert patched.status_code == 200, patched.text
    response = client.post(f"{PROJECTS_URL}/{project_id}/outline:generate", json={})
    assert response.status_code == 200, response.text


def test_outline_generate_normalizes_invalid_output(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    project_id = _create_project(client)["id"]
    root, child = _path(client, project_id)
    provider = _use_outline_provider(
        monkeypatch,
        [
            {
                "items": [
                    {"text": "   "},
                    {"text": " 走进档案馆 "},
                    {"text": "走进档案馆"},
                    {"text": "x" * 250},
                    {"text": "找到笔记", "node_orders": [1, 1, 99, "2"]},
                    {"text": "缺页", "node_orders": [2]},
                    "junk",
                ]
            }
        ],
    )

    response = client.post(f"{PROJECTS_URL}/{project_id}/outline:generate", json={})
    assert response.status_code == 200, response.text
    body = response.json()
    assert [item["text"] for item in body["items"]] == [
        "走进档案馆",
        "x" * 200,
        "找到笔记",
        "缺页",
    ]
    assert body["items"][2]["node_ids"] == [root["id"], child["id"]]
    assert body["items"][3]["node_ids"] == []
    assert any("节点序号" in warning for warning in body["warnings"])
    assert any("重复" in warning for warning in body["warnings"])
    assert any("截断" in warning for warning in body["warnings"])
    assert any("多条大纲" in warning for warning in body["warnings"])
    assert "节点1｜id=" in provider.calls[0]["user"]


def test_outline_generate_repairs_once_then_succeeds(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    project_id = _create_project(client)["id"]
    provider = _use_outline_provider(
        monkeypatch,
        [
            {"items": [{"text": "只有一条"}, {"text": "只有两条"}]},
            {
                "items": [
                    {"text": f"第 {index} 步：主角推进线索"} for index in range(1, 6)
                ]
            },
        ],
    )

    response = client.post(f"{PROJECTS_URL}/{project_id}/outline:generate", json={})
    assert response.status_code == 200, response.text
    assert len(response.json()["items"]) == 5
    assert len(provider.calls) == 2
    assert "补全要求" in provider.calls[1]["user"]


def test_outline_generate_fails_when_still_too_few(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    project_id = _create_project(client)["id"]
    _use_outline_provider(
        monkeypatch, [{"items": [{"text": "只有一条"}]}, {"items": []}]
    )

    response = client.post(f"{PROJECTS_URL}/{project_id}/outline:generate", json={})
    assert response.status_code == 502
    assert response.json()["error"]["code"] == "OUTLINE_TOO_FEW"


def test_outline_generate_rejects_non_object_schema(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    project_id = _create_project(client)["id"]
    _use_outline_provider(monkeypatch, [{"nope": 1}])

    response = client.post(f"{PROJECTS_URL}/{project_id}/outline:generate", json={})
    assert response.status_code == 502
    assert response.json()["error"]["code"] == "LLM_INVALID_SCHEMA"


# --- 候选与开篇按大纲走 ---


def test_candidates_follow_outline_stay_and_advance(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    project_id = _create_project(client)["id"]
    root, _child = _path(client, project_id)
    item_ids = _save_texts(client, project_id, OUTLINE_TEXTS)
    _save(
        client,
        project_id,
        [{"id": item_ids[0], "text": OUTLINE_TEXTS[0], "node_ids": [root["id"]]}]
        + [{"id": item_ids[1], "text": OUTLINE_TEXTS[1]}]
        + [{"id": item_ids[2], "text": OUTLINE_TEXTS[2]}],
    )
    provider = _use_tree_provider(monkeypatch, RecordingFakeProvider())

    response = client.post(
        f"{NODES_URL}/{root['id']}/candidates:generate", json={"count": 3}
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert [c["outline_item_id"] for c in body["candidates"]] == [
        item_ids[0],
        item_ids[0],
        item_ids[1],
    ]
    assert body["warnings"] == []

    prompt = provider.prompts[0]
    assert "【大纲｜整部故事的走向" in prompt
    assert "（已写 1 个节点）" in prompt
    assert "← 当前条" in prompt
    assert "【下一条】去档案馆查报纸，被拒" in prompt
    assert '"outline_step": "stay|advance"' in prompt


def test_candidates_advance_on_last_item_falls_back(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    project_id = _create_project(client)["id"]
    root, _child = _path(client, project_id)
    item_ids = _save_texts(client, project_id, OUTLINE_TEXTS)
    _save(
        client,
        project_id,
        [{"id": item_ids[0], "text": OUTLINE_TEXTS[0], "node_ids": [root["id"]]}]
        + [{"id": item_ids[1], "text": OUTLINE_TEXTS[1]}]
        + [{"id": item_ids[2], "text": OUTLINE_TEXTS[2]}],
    )
    # 把父节点挪到最后一条，制造「advance 但已是最后一条」。
    assert (
        client.patch(
            f"{NODES_URL}/{root['id']}", json={"outline_item_id": item_ids[2]}
        ).status_code
        == 200
    )
    _use_tree_provider(monkeypatch, RecordingFakeProvider())

    response = client.post(
        f"{NODES_URL}/{root['id']}/candidates:generate", json={"count": 3}
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert [c["outline_item_id"] for c in body["candidates"]] == [
        item_ids[2],
        item_ids[2],
        item_ids[2],
    ]
    assert len(body["warnings"]) == 1
    assert "已是最后一条" in body["warnings"][0]


def test_candidates_invalid_step_is_reported(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    project_id = _create_project(client)["id"]
    root, _child = _path(client, project_id)
    [item_id] = _save_texts(client, project_id, ["找到父亲的笔记"])
    _save(client, project_id, [{"id": item_id, "text": "找到父亲的笔记"}])

    def candidate(step: Any) -> dict[str, Any]:
        return {
            "title": f"候选{step}",
            # 候选 summary 至少 80 字，否则会被当作不合格候选跳过。
            "summary": (
                "林默回到家，把父亲留下的工具箱翻了个底朝天，"
                "在夹层里找到一个包着油纸的笔记本。前几页记着二十年前的失踪案，"
                "字迹越往后越乱，最后一页被撕掉了。他刚读到一半，门外传来脚步声，"
                "他必须决定是继续读下去还是先把笔记本藏起来。"
            ),
            "core": "林默拿到父亲的笔记本，知道了父亲当年也查过这件事。",
            "outline_step": step,
        }

    _use_tree_provider(
        monkeypatch,
        ScriptedProvider(
            [
                {
                    "candidates": [
                        candidate("skip"),
                        candidate("advance"),
                        candidate(None),
                    ]
                }
            ]
        ),
    )

    response = client.post(
        f"{NODES_URL}/{root['id']}/candidates:generate", json={"count": 3}
    )
    assert response.status_code == 200, response.text
    body = response.json()
    # 没有归属时当前条 = 第一条；只有一条大纲时 advance 也只能停在第一条。
    assert [c["outline_item_id"] for c in body["candidates"]] == [item_id] * 3
    assert len(body["warnings"]) == 2


def test_candidates_without_outline_are_unchanged(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    project_id = _create_project(client)["id"]
    root, _child = _path(client, project_id)

    provider = _use_tree_provider(monkeypatch, RecordingFakeProvider())

    response = client.post(
        f"{NODES_URL}/{root['id']}/candidates:generate", json={"count": 3}
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert all(c["outline_item_id"] is None for c in body["candidates"])
    assert body["warnings"] == []
    prompt = provider.prompts[0]
    assert "【大纲｜" not in prompt
    assert "outline_step" not in prompt


def test_opening_candidates_get_first_outline_item(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    project_id = _create_project(client)["id"]
    [first_id, second_id] = _save_texts(client, project_id, OUTLINE_TEXTS[:2])

    provider = _use_tree_provider(monkeypatch, RecordingFakeProvider())
    response = client.post(
        f"{PROJECTS_URL}/{project_id}/opening:candidates:generate",
        json={"count": 3},
    )
    assert response.status_code == 200, response.text
    candidates = response.json()["candidates"]
    assert [c["outline_item_id"] for c in candidates] == [first_id] * 3
    assert "← 当前条" in provider.prompts[0]

    selected = client.post(f"{NODES_URL}/{candidates[0]['id']}/opening:select")
    assert selected.status_code == 200, selected.text
    root_id = selected.json()["active_node_id"]
    assert _tree_node(client, project_id, root_id)["outline_item_id"] == first_id
    assert second_id


def test_manual_nodes_inherit_outline_item(client: TestClient) -> None:
    project_id = _create_project(client)["id"]
    item_ids = _save_texts(client, project_id, OUTLINE_TEXTS)
    other_project = _create_project(client, title="别的项目")["id"]
    [other_item] = _save_texts(client, other_project, ["别的项目的大纲"])

    root = _node(client, project_id, title="慢七分钟", summary="林默发现表慢了")
    assert root["outline_item_id"] == item_ids[0]
    child = _node(
        client,
        project_id,
        parent_id=root["id"],
        title="档案馆",
        summary="林默去档案馆",
    )
    assert child["outline_item_id"] == item_ids[0]

    response = client.patch(
        f"{NODES_URL}/{child['id']}", json={"outline_item_id": item_ids[2]}
    )
    assert response.status_code == 200, response.text
    assert response.json()["outline_item_id"] == item_ids[2]

    # 跨项目条目与不存在的条目都被拒绝，且不改动原值。
    foreign = client.patch(
        f"{NODES_URL}/{child['id']}", json={"outline_item_id": other_item}
    )
    assert foreign.status_code == 422
    assert foreign.json()["error"]["code"] == "OUTLINE_ITEM_NOT_FOUND"
    missing = client.patch(
        f"{NODES_URL}/{child['id']}", json={"outline_item_id": "no-such-item"}
    )
    assert missing.status_code == 422
    assert _tree_node(client, project_id, child["id"])["outline_item_id"] == item_ids[2]

    # 显式传 null：改为未归属。
    cleared = client.patch(f"{NODES_URL}/{child['id']}", json={"outline_item_id": None})
    assert cleared.status_code == 200, cleared.text
    assert cleared.json()["outline_item_id"] is None


def test_gate_save_path_applies_outline_item(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """gate 路径里提取成功后会 rollback 并重新取节点，归属仍要写进去。"""
    project_id = _create_project(client)["id"]
    root, _child = _path(client, project_id)
    [item_id] = _save_texts(client, project_id, ["找到父亲的笔记"])
    # 提取走默认 fake provider（非 gate 专用 stub），这里只需确认保存成功。
    response = client.patch(
        f"{NODES_URL}/{root['id']}",
        json={
            "outline_item_id": item_id,
            "content": "林默把父亲的表拆开，发现表芯里夹着一张旧照片。",
            "ledger_sync": "gate",
        },
    )
    assert response.status_code == 200, response.text
    assert _tree_node(client, project_id, root["id"])["outline_item_id"] == item_id


def test_content_context_includes_outline_block(db_session: Session) -> None:
    project = Project(title="慢七分钟的表", inspiration="修表匠发现表慢")
    db_session.add(project)
    db_session.flush()
    root = Node(
        project_id=project.id,
        title="慢七分钟",
        summary="林默发现表慢",
        status="selected",
        order_index=0,
    )
    db_session.add(root)
    db_session.flush()
    project.active_node_id = root.id
    db_session.commit()
    project = db_session.get(Project, project.id)
    root = db_session.get(Node, root.id)
    assert project is not None and root is not None

    def build() -> list[str]:
        context = build_content_context(
            session=db_session,
            project=project,
            node=root,
            active_path=[root],
            mode="generate",
        )
        return [block.id for block in context.blocks]

    assert "outline" not in build()

    first = OutlineItem(project_id=project.id, order_index=0, text="修表，发现有人失踪")
    second = OutlineItem(project_id=project.id, order_index=1, text="去档案馆")
    db_session.add_all([first, second])
    db_session.flush()
    root.outline_item_id = first.id
    db_session.commit()
    db_session.expire_all()
    project = db_session.get(Project, project.id)
    root = db_session.get(Node, root.id)

    assert "outline" in build()
    context = build_content_context(
        session=db_session,
        project=project,
        node=root,
        active_path=[root],
        mode="generate",
    )
    assert "【本章所属大纲｜计划，不是锁死】" in context.user
    assert "第 1 条：修表，发现有人失踪" in context.user
    assert "下一条：去档案馆" in context.user


def test_outline_prompt_builds_without_writing(
    db_session: Session,
) -> None:
    """生成 prompt 只读路径；空路径也能渲染。"""
    from app.llm.outline import build_outline_prompt

    project = Project(title="空", inspiration="只有灵感")
    db_session.add(project)
    db_session.commit()
    system, user = build_outline_prompt(project=project, path=[])
    assert "大纲条数" in user
    assert "大纲" in system
    assert "（当前路径没有节点）" in user
    # 真实模型冒烟时发现一章被分给两条：prompt 明确只归主要推进的那一条。
    assert "只把它归到它主要推进的那一条" in user


def test_outline_block_adds_stall_hint_only_when_current_item_is_long() -> None:
    """当前条已写 ≥3 个节点时提示进入下一条；最后一条不提示。"""
    from app.llm.outline import render_outline_block

    class Item:
        def __init__(self, item_id: str, text: str) -> None:
            self.id = item_id
            self.text = text

    items = [Item("a", "第一条"), Item("b", "第二条"), Item("c", "第三条")]

    assert "【提示】" not in render_outline_block(items, {"a": 2}, items[0])
    hinted = render_outline_block(items, {"a": 3}, items[0])
    assert "【提示】当前条已经写了 3 个节点" in hinted
    assert "（已写 3 个节点）  ← 当前条" in hinted
    # 最后一条即使写了很多，也没有下一条可进，不给 advance 提示。
    assert "【提示】" not in render_outline_block(items, {"c": 5}, items[2])


def test_outline_revision_rejects_stale_approval(client: TestClient) -> None:
    project_id = _create_project(client)["id"]
    base = _outline(client, project_id)["revision"]
    url = f"/api/v1/projects/{project_id}/outline"
    first = client.put(url,json={"items":[{"text":"作者改过的大纲"}],"base_version":base})
    assert first.status_code == 200, first.text
    stale = client.put(url,json={"items":[{"text":"过期AI方案"}],"base_version":base})
    assert stale.status_code == 409, stale.text
    assert stale.json()["error"]["code"] == "OUTLINE_STALE"
    assert _outline(client,project_id)["items"][0]["text"] == "作者改过的大纲"
    after = client.put(url,json={"items":[],"base_version":first.json()["revision"]})
    assert after.status_code == 200 and after.json()["total"] == 0


def test_read_outline_sees_unflushed_node_changes(
    client: TestClient, session_factory
) -> None:
    """未提交的节点标题/大纲归属改动必须按 identity map 可见（item_nodes 回退 ORM）。"""
    project_id = _create_project(client)["id"]
    item_ids = _save_texts(client, project_id, ["开端"])
    node = client.post(
        f"{PROJECTS_URL}/{project_id}/nodes",
        json={"title": "第一章", "summary": "摘要", "core": "推进", "content": "正文"},
    )
    assert node.status_code == 201, node.text
    node_id = node.json()["id"]
    # 明确让数据库里的 outline_item_id 为 NULL，再在会话内未提交地改挂大纲；
    # autoflush=False 时只按旧值做 SQL 过滤会漏掉该节点。
    with session_factory() as session:
        node_row = session.get(Node, node_id)
        assert node_row is not None
        node_row.outline_item_id = None
        session.commit()
    with session_factory() as session:
        project = session.get(Project, project_id)
        node_row = session.get(Node, node_id)
        item_row = session.get(OutlineItem, item_ids[0])
        assert project is not None and node_row is not None and item_row is not None
        node_row.title = "未提交的标题"
        node_row.outline_item_id = item_row.id
        result = outline_service.read_outline(session, project)
        assert result.items[0].nodes[0].id == node_id
        assert result.items[0].nodes[0].title == "未提交的标题"
