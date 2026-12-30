"""W2：正文 AI 起草/润色与 node_revisions。"""

from __future__ import annotations

import json
from typing import Any

from fastapi.testclient import TestClient

from app.errors import AppError
from app.llm.base import LLMResult

PROJECTS_URL = "/api/v1/projects"
NODES_URL = "/api/v1/nodes"


def _create_project(client: TestClient) -> str:
    response = client.post(PROJECTS_URL, json={"title": "正文测试项目"})
    assert response.status_code == 201, response.text
    return response.json()["id"]


def _create_node(client: TestClient, project_id: str, **payload: Any) -> dict[str, Any]:
    body = {
        "title": "01 开场",
        "summary": "开场事件",
        "core": "建立世界",
        "parent_id": None,
        "writing_mode": "ai",
    }
    body.update(payload)
    response = client.post(f"{PROJECTS_URL}/{project_id}/nodes", json=body)
    assert response.status_code == 201, response.text
    return response.json()


def _generate(client: TestClient, node_id: str, **payload: Any):
    return client.post(f"{NODES_URL}/{node_id}/content:generate", json=payload)


def _polish(client: TestClient, node_id: str, **payload: Any):
    return client.post(f"{NODES_URL}/{node_id}/content:polish", json=payload)


def test_generate_content_saves_and_records_later_revision(
    client: TestClient,
) -> None:
    project_id = _create_project(client)
    node = _create_node(client, project_id)

    response = _generate(client, node["id"], instruction="更克制")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["content"].startswith("【假模型】")
    assert body["node"]["content"] == body["content"]
    assert body["meta"]["model"]
    assert len(body["meta"]["style_hash"]) == 12
    assert body["meta"]["temperature"] == 1.2
    assert body["meta"]["thinking"] is False
    assert body["audit"] is not None
    assert body["audit"]["stats"]["chars"] > 0
    assert isinstance(body["audit"]["issues"], list)

    revisions = client.get(f"{NODES_URL}/{node['id']}/revisions").json()["revisions"]
    assert revisions == []

    patched = client.patch(
        f"{NODES_URL}/{node['id']}", json={"content": "人工改过的正文"}
    )
    assert patched.status_code == 200, patched.text
    revisions = client.get(f"{NODES_URL}/{node['id']}/revisions").json()["revisions"]
    assert len(revisions) == 1
    assert revisions[0]["content"] == body["content"]


def test_generate_preview_returns_text_without_saving(client: TestClient) -> None:
    project_id = _create_project(client)
    node = _create_node(client, project_id, content="旧正文：雨还在下。")

    response = _generate(
        client,
        node["id"],
        instruction="更克制",
        writing_mode="polish",
        preview=True,
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["content"].startswith("【假模型】")
    assert body["content"] != "旧正文：雨还在下。"
    assert body["node"]["content"] == "旧正文：雨还在下。"
    assert body["node"]["writing_mode"] == "ai"

    tree = client.get(f"{PROJECTS_URL}/{project_id}/tree").json()
    saved = next(item for item in tree["nodes"] if item["id"] == node["id"])
    assert saved["content"] == "旧正文：雨还在下。"
    assert saved["writing_mode"] == "ai"

    revisions = client.get(f"{NODES_URL}/{node['id']}/revisions").json()["revisions"]
    assert revisions == []


def test_polish_preview_does_not_save_or_record_revision(client: TestClient) -> None:
    project_id = _create_project(client)
    node = _create_node(client, project_id, content="旧正文：雨还在下。")

    response = _polish(client, node["id"], instruction="更冷", preview=True)

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["content"].startswith("【假模型】")
    assert body["node"]["content"] == "旧正文：雨还在下。"

    tree = client.get(f"{PROJECTS_URL}/{project_id}/tree").json()
    saved = next(item for item in tree["nodes"] if item["id"] == node["id"])
    assert saved["content"] == "旧正文：雨还在下。"

    revisions = client.get(f"{NODES_URL}/{node['id']}/revisions").json()["revisions"]
    assert revisions == []


def test_polish_requires_existing_content(client: TestClient) -> None:
    project_id = _create_project(client)
    node = _create_node(client, project_id)

    response = _polish(client, node["id"])
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "CONTENT_REQUIRED"


def test_human_mode_allows_ai_generation(client: TestClient) -> None:
    project_id = _create_project(client)
    node = _create_node(client, project_id, writing_mode="human", content="旧正文")

    generate = _generate(client, node["id"])
    assert generate.status_code == 200, generate.text
    assert generate.json()["node"]["writing_mode"] == "human"

    polish = _polish(client, node["id"])
    assert polish.status_code == 200, polish.text
    assert polish.json()["node"]["writing_mode"] == "human"


def test_polish_saves_previous_content_as_revision(client: TestClient) -> None:
    project_id = _create_project(client)
    node = _create_node(client, project_id, content="旧正文：雨还在下。")

    response = _polish(client, node["id"], instruction="更冷")
    assert response.status_code == 200, response.text
    assert response.json()["content"].startswith("【假模型】")

    revisions = client.get(f"{NODES_URL}/{node['id']}/revisions").json()["revisions"]
    assert len(revisions) == 1
    assert revisions[0]["content"] == "旧正文：雨还在下。"


def test_revisions_are_trimmed_to_ten(client: TestClient) -> None:
    project_id = _create_project(client)
    node = _create_node(client, project_id, content="v0")
    for index in range(1, 13):
        response = client.patch(
            f"{NODES_URL}/{node['id']}", json={"content": f"v{index}"}
        )
        assert response.status_code == 200, response.text

    revisions = client.get(f"{NODES_URL}/{node['id']}/revisions").json()["revisions"]
    assert len(revisions) == 10


def test_generation_persists_requested_writing_mode(client: TestClient) -> None:
    project_id = _create_project(client)
    node = _create_node(client, project_id, content="旧正文")

    response = _generate(client, node["id"], writing_mode="polish")
    assert response.status_code == 200, response.text
    assert response.json()["node"]["writing_mode"] == "polish"

    tree = client.get(f"{PROJECTS_URL}/{project_id}/tree").json()
    saved = next(item for item in tree["nodes"] if item["id"] == node["id"])
    assert saved["writing_mode"] == "polish"


def _set_style(client: TestClient, project_id: str) -> None:
    response = client.patch(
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
    assert response.status_code == 200, response.text


def test_content_brief_static_and_conflicts(client: TestClient) -> None:
    project_id = _create_project(client)
    _set_style(client, project_id)
    node = _create_node(client, project_id, content="旧正文。")
    response = client.post(
        f"{NODES_URL}/{node['id']}/content:brief",
        json={"direction": "更细腻的心理描写"},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["has_content"] is True
    assert len(body["directions"]) >= 3
    assert all(item["source"] == "static" for item in body["directions"])
    assert body["conflicts"]
    assert any(item["label"] == "不成段内心戏" for item in body["conflicts"])
    assert len(body["contract_rules"]) >= 4


def test_content_brief_ai_and_no_content(client: TestClient) -> None:
    project_id = _create_project(client)
    _set_style(client, project_id)
    node = _create_node(client, project_id, content="旧正文。")
    response = client.post(
        f"{NODES_URL}/{node['id']}/content:brief",
        json={"use_ai": True},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["directions"][0]["source"] == "ai"
    assert body["meta"]["model"]

    child = _create_node(
        client,
        project_id,
        title="02 无正文",
        parent_id=node["id"],
    )
    selected = client.post(f"{NODES_URL}/{child['id']}/select")
    assert selected.status_code == 200, selected.text
    response = client.post(
        f"{NODES_URL}/{child['id']}/content:brief",
        json={"use_ai": True},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["has_content"] is False
    assert all(item["source"] == "static" for item in body["directions"])
    assert body["meta"] is None


def test_content_brief_prompt_is_split_by_mode(
    client: TestClient, monkeypatch
) -> None:
    """矩阵 6a/6b：起草读事实/路径/完整台账 + 旧稿片段，润色只读正文全文 + 体检。"""
    captured: list[dict[str, str]] = []

    class BriefProvider:
        name = "capture"
        model = "capture"

        def generate_text(
            self, *, system: str, user: str, max_tokens: int, **kwargs: Any
        ) -> LLMResult:
            raise AssertionError("content:brief 只应调用 generate_json")

        def generate_json(
            self, *, system: str, user: str, max_tokens: int, task: str, **kwargs: Any
        ) -> LLMResult:
            captured.append({"task": task, "system": system, "user": user})
            return LLMResult(
                text=json.dumps(
                    {"directions": [{"text": "从动作切入", "reason": "少写过程"}]}
                ),
                model=self.model,
            )

    monkeypatch.setattr(
        "app.routers.tree.build_provider", lambda settings: BriefProvider()
    )
    project_id = _create_project(client)
    _set_style(client, project_id)
    node = _create_node(client, project_id, content="甲" * 3500)
    response = client.post(
        f"{PROJECTS_URL}/{project_id}/ledger:update",
        json={
            "kind": "fact",
            "node_id": node["id"],
            "data": {
                "subject_type": "character",
                "subject_name": "他",
                "predicate": "location",
                "value": "出租屋",
            },
        },
    )
    assert response.status_code == 200, response.text

    for mode in ("generate", "polish"):
        response = client.post(
            f"{NODES_URL}/{node['id']}/content:brief",
            json={"use_ai": True, "mode": mode},
        )
        assert response.status_code == 200, response.text
        directions = response.json()["directions"]
        assert directions[0]["text"] == "从动作切入"
        assert directions[0]["source"] == "ai"

    assert [item["task"] for item in captured] == ["content_directions"] * 2
    draft = captured[0]["user"]
    polish = captured[1]["user"]
    assert "重写策略" in captured[0]["system"]
    assert "语言体检" in captured[1]["system"]

    # 6a：事实/路径/完整台账注入，旧稿只给 300 字诊断片段
    assert "【故事事实】" in draft
    assert "【当前路径】" in draft
    assert "【叙事台账·事实｜当前节点有效】" in draft
    assert "他｜location：出租屋（自" in draft
    assert "（已省略" not in draft
    assert "甲" * 300 in draft
    assert "甲" * 301 not in draft
    assert draft.count("甲" * 300) == 1

    # 6b：正文全文注入（超过旧的 3000 字上限），不读事实/路径/台账
    assert "【确定性体检】" in polish
    assert "甲" * 3500 in polish
    assert "全文" in polish
    assert "【故事事实】" not in polish
    assert "【当前路径】" not in polish
    assert "【叙事台账" not in polish
    assert "出租屋" not in polish


def test_generate_includes_direction_and_relaxed_rule(
    client: TestClient, monkeypatch
) -> None:
    captured: dict[str, str] = {}

    class CapturingProvider:
        name = "capture"
        model = "capture"

        def generate_text(
            self, *, system: str, user: str, max_tokens: int, **kwargs: Any
        ) -> LLMResult:
            captured["system"] = system
            captured["user"] = user
            return LLMResult(text="生成正文", model=self.model)

        def generate_json(
            self, *, system: str, user: str, max_tokens: int, task: str, **kwargs: Any
        ) -> LLMResult:
            return LLMResult(text="{}", model=self.model)

    monkeypatch.setattr(
        "app.routers.tree.build_provider", lambda settings: CapturingProvider()
    )
    project_id = _create_project(client)
    _set_style(client, project_id)
    node = _create_node(client, project_id)
    response = client.post(
        f"{NODES_URL}/{node['id']}/content:generate",
        json={
            "direction": "更细腻的心理描写",
            "relaxed_rule_ids": ["R3"],
        },
    )
    assert response.status_code == 200, response.text
    assert "更细腻的心理描写" in captured["user"]
    assert "【本次例外】" in captured["user"]
    assert "R3 不成段内心戏" in captured["user"]
    assert "每个节点最多 1 句简短心理判断" not in captured["system"]


def test_generate_defaults_to_scene_granularity(
    client: TestClient, monkeypatch
) -> None:
    captured: dict[str, str] = {}

    class CapturingProvider:
        name = "capture"
        model = "capture"

        def generate_text(
            self, *, system: str, user: str, max_tokens: int, **kwargs: Any
        ) -> LLMResult:
            captured.setdefault("system", system)
            captured.setdefault("user", user)
            return LLMResult(text="生成正文", model=self.model)

        def generate_json(
            self, *, system: str, user: str, max_tokens: int, task: str, **kwargs: Any
        ) -> LLMResult:
            return LLMResult(text="{}", model=self.model)

    monkeypatch.setattr(
        "app.routers.tree.build_provider", lambda settings: CapturingProvider()
    )
    project_id = _create_project(client)
    _set_style(client, project_id)
    node = _create_node(client, project_id)
    response = client.post(f"{NODES_URL}/{node['id']}/content:generate", json={})
    assert response.status_code == 200, response.text
    assert "1000–1800" in captured["user"]
    assert "2–5 句" not in captured["user"]


def test_generate_preview_reports_semantic_pass(client: TestClient) -> None:
    project_id = _create_project(client)
    node = _create_node(client, project_id)

    response = _generate(client, node["id"], preview=True)
    assert response.status_code == 200, response.text
    quality = response.json()["quality"]
    assert quality["semantic"] == "pass"
    assert quality["semantic_failures"] == 0
    assert quality["semantic_findings"] == []


def test_semantic_fail_triggers_rewrite(
    client: TestClient, monkeypatch
) -> None:
    outputs = iter(["初稿。", "语义改写稿。"])
    semantic_calls = {"count": 0}

    class SemanticProvider:
        name = "semantic"
        model = "semantic"

        def generate_text(
            self, *, system: str, user: str, max_tokens: int, **kwargs: Any
        ) -> LLMResult:
            return LLMResult(text=next(outputs), model=self.model)

        def generate_json(
            self, *, task: str, **kwargs: Any
        ) -> LLMResult:
            if task == "semantic_audit":
                semantic_calls["count"] += 1
                payload = (
                    {
                        "findings": [
                            {
                                "rule_id": "semantic.hollow_assertion",
                                "severity": "FAIL",
                                "excerpt": "他觉得很孤独。",
                                "reason": "只有抽象判断",
                                "suggestion": "写一个具体动作",
                            }
                        ]
                    }
                    if semantic_calls["count"] == 1
                    else {"findings": []}
                )
                return LLMResult(
                    text=json.dumps(payload, ensure_ascii=False),
                    model=self.model,
                )
            return LLMResult(text="{}", model=self.model)

    monkeypatch.setattr(
        "app.routers.tree.build_provider", lambda settings: SemanticProvider()
    )
    project_id = _create_project(client)
    node = _create_node(client, project_id)

    response = _generate(client, node["id"], preview=True)
    assert response.status_code == 200, response.text
    body = response.json()
    from app.services.continuation_flow import enabled
    if enabled():
        # The simulated excerpt cannot be located in this draft.
        assert body["content"] == "初稿。"
        assert body["quality"]["semantic"] == "error"
        assert body["quality"]["review_complete"] is False
        assert body["quality"]["lint_rounds"] == 0
        assert semantic_calls["count"] == 1
        return
    assert body["content"] == "语义改写稿。"
    assert body["quality"]["semantic"] == "pass"
    assert body["quality"]["lint_rounds"] == 1
    assert semantic_calls["count"] == 2


def test_semantic_error_does_not_block(
    client: TestClient, monkeypatch
) -> None:
    class BrokenSemanticProvider:
        name = "broken"
        model = "broken"

        def generate_text(
            self, *, system: str, user: str, max_tokens: int, **kwargs: Any
        ) -> LLMResult:
            return LLMResult(text="正文。", model=self.model)

        def generate_json(
            self, *, task: str, **kwargs: Any
        ) -> LLMResult:
            if task == "semantic_audit":
                raise AppError(503, "SEMANTIC_DOWN", "语义体检不可用", False)
            return LLMResult(text="{}", model=self.model)

    monkeypatch.setattr(
        "app.routers.tree.build_provider",
        lambda settings: BrokenSemanticProvider(),
    )
    project_id = _create_project(client)
    node = _create_node(client, project_id)

    response = _generate(client, node["id"], preview=True)
    assert response.status_code == 200, response.text
    quality = response.json()["quality"]
    assert quality["semantic"] == "error"
    assert quality["blocked"] is False
    from app.services.continuation_flow import enabled
    if enabled():
        assert quality["passed"] is False
        assert quality["review_complete"] is False
    else:
        assert quality["passed"] is True
    assert any("跳过" in note for note in quality["notes"])


def test_unknown_node_returns_404(client: TestClient) -> None:
    for response in (
        _generate(client, "missing-node"),
        _polish(client, "missing-node"),
        client.get(f"{NODES_URL}/missing-node/revisions"),
    ):
        assert response.status_code == 404
        assert response.json()["error"]["code"] == "NODE_NOT_FOUND"

def test_off_active_path_node_is_rejected(client: TestClient) -> None:
    """未选中的候选节点不能直接生成/检查，避免拿到另一条分支的上下文。"""
    project_id = _create_project(client)
    root = _create_node(client, project_id)
    child = _create_node(
        client,
        project_id,
        title="候选分支",
        summary="还没被选中的分支",
        content="候选分支的正文。",
        parent_id=root["id"],
    )

    rejected = _generate(client, child["id"], preview=True)
    assert rejected.status_code == 409
    assert rejected.json()["error"]["code"] == "NODE_NOT_ON_ACTIVE_PATH"
    for response in (
        _polish(client, child["id"], preview=True),
        client.post(
            f"{NODES_URL}/{child['id']}/content:audit",
            json={"content": "候选分支的正文。"},
        ),
        client.post(
            f"{NODES_URL}/{child['id']}/content:brief",
            json={"use_ai": False},
        ),
    ):
        assert response.status_code == 409
        assert response.json()["error"]["code"] == "NODE_NOT_ON_ACTIVE_PATH"

    selected = client.post(f"{NODES_URL}/{child['id']}/select")
    assert selected.status_code == 200, selected.text
    accepted = _generate(client, child["id"], preview=True)
    assert accepted.status_code == 200, accepted.text
