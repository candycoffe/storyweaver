"""第 6 轮：mock 候选生成 API（W1 假数据，决策 D1）。"""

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


def _create_node(client: TestClient, project_id: str, **payload: Any) -> dict[str, Any]:
    response = client.post(f"{PROJECTS_URL}/{project_id}/nodes", json=payload)
    assert response.status_code == 201, response.text
    return response.json()


def _root(client: TestClient, project_id: str) -> dict[str, Any]:
    return _create_node(
        client, project_id, title="根节点", summary="开场：旧书店的灯还亮着"
    )


def _generate(client: TestClient, node_id: str, **payload: Any) -> Any:
    return client.post(f"{NODES_URL}/{node_id}/candidates:generate", json=payload)


def _tree(client: TestClient, project_id: str) -> dict[str, Any]:
    response = client.get(f"{PROJECTS_URL}/{project_id}/tree")
    assert response.status_code == 200, response.text
    return response.json()


def test_generate_creates_candidates_under_parent(client: TestClient) -> None:
    project_id = _create_project(client)
    root = _root(client, project_id)

    response = _generate(client, root["id"], count=3)
    assert response.status_code == 200, response.text
    candidates = response.json()["candidates"]

    assert len(candidates) == 3
    assert len({candidate["title"] for candidate in candidates}) == 3
    for candidate in candidates:
        assert candidate["parent_id"] == root["id"]
        assert candidate["project_id"] == project_id
        assert candidate["status"] == "candidate"
        assert candidate["source"] == "ai"
        assert candidate["generation_batch"] == 1
        assert candidate["title"]
        assert candidate["summary"]
        assert candidate["core"]
        assert candidate["writing_mode"] == "ai"

    tree = _tree(client, project_id)
    assert tree["node_count"] == 4
    assert tree["active_path"] == [root["id"]]


def test_regenerate_replaces_unselected_ai_candidates(
    client: TestClient,
) -> None:
    project_id = _create_project(client)
    root = _root(client, project_id)

    first = _generate(client, root["id"], count=3).json()["candidates"]
    response = _generate(client, root["id"], count=3)
    assert response.status_code == 200, response.text
    body = response.json()
    second = body["candidates"]

    first_titles = {candidate["title"] for candidate in first}
    second_titles = {candidate["title"] for candidate in second}
    assert first_titles.isdisjoint(second_titles)
    assert body["replaced"] == 3
    assert body["kept_with_children"] == 0
    assert _tree(client, project_id)["node_count"] == 4


def test_regenerate_keeps_selected_candidate(client: TestClient) -> None:
    project_id = _create_project(client)
    root = _root(client, project_id)
    first = _generate(client, root["id"], count=3).json()["candidates"]
    chosen = first[0]
    selected = client.post(f"{NODES_URL}/{chosen['id']}/select").json()
    assert selected["removed_candidates"] == 2

    body = _generate(client, root["id"], count=3).json()
    assert body["replaced"] == 0
    tree = _tree(client, project_id)
    ids = {node["id"] for node in tree["nodes"]}
    assert chosen["id"] in ids
    assert tree["node_count"] == 5
    assert {
        node["id"]: node["status"] for node in tree["nodes"]
    }[chosen["id"]] == "selected"


def test_regenerate_keeps_manual_candidates(client: TestClient) -> None:
    project_id = _create_project(client)
    root = _root(client, project_id)
    manual = _create_node(
        client, project_id, parent_id=root["id"], title="人工候选", summary="人工"
    )
    assert manual["source"] == "human"

    _generate(client, root["id"], count=3)
    body = _generate(client, root["id"], count=3).json()
    assert body["replaced"] == 3
    tree = _tree(client, project_id)
    titles = {node["title"] for node in tree["nodes"]}
    assert "人工候选" in titles
    assert tree["node_count"] == 5


def test_regenerate_keeps_ai_candidate_with_child(client: TestClient) -> None:
    project_id = _create_project(client)
    root = _root(client, project_id)
    first = _generate(client, root["id"], count=3).json()["candidates"]
    kept = first[0]
    _create_node(
        client,
        project_id,
        parent_id=kept["id"],
        title="人工子分支",
        summary="挂在 AI 候选下",
    )

    body = _generate(client, root["id"], count=3).json()
    assert body["replaced"] == 2
    assert body["kept_with_children"] == 1
    tree = _tree(client, project_id)
    ids = {node["id"] for node in tree["nodes"]}
    assert kept["id"] in ids
    assert tree["node_count"] == 6


def test_generate_failure_keeps_old_candidates(
    client: TestClient, monkeypatch
) -> None:
    project_id = _create_project(client)
    root = _root(client, project_id)
    _generate(client, root["id"], count=3)

    class BrokenProvider:
        name = "broken"
        model = "broken"

        def generate_text(
            self, *, system: str, user: str, max_tokens: int, **kwargs: Any
        ) -> LLMResult:
            return LLMResult(text="x", model=self.model)

        def generate_json(
            self, *, system: str, user: str, max_tokens: int, task: str, **kwargs: Any
        ) -> LLMResult:
            return LLMResult(text='{"candidates": ', model=self.model)

    monkeypatch.setattr(
        "app.routers.tree.build_provider", lambda settings: BrokenProvider()
    )
    response = _generate(client, root["id"], count=3)
    assert response.status_code == 502
    assert response.json()["error"]["code"] == "LLM_INVALID_JSON"
    assert _tree(client, project_id)["node_count"] == 4


def test_candidates_continue_sibling_order_indices(client: TestClient) -> None:
    project_id = _create_project(client)
    root = _root(client, project_id)
    manual = _create_node(
        client, project_id, parent_id=root["id"], title="我写的分支", summary="手动"
    )
    assert manual["order_index"] == 0

    candidates = _generate(client, root["id"], count=3).json()["candidates"]
    assert [candidate["order_index"] for candidate in candidates] == [1, 2, 3]


def test_generate_rejects_count_outside_three_to_five(client: TestClient) -> None:
    project_id = _create_project(client)
    root = _root(client, project_id)

    for count in (0, 2, 6):
        response = _generate(client, root["id"], count=count)
        assert response.status_code == 422, count
        assert response.json()["error"]["code"] == "VALIDATION_ERROR"


def test_quick_branch_does_not_switch_away_from_active_path(client: TestClient) -> None:
    project_id = _create_project(client)
    root = _root(client, project_id)
    first = _create_node(client, project_id, parent_id=root["id"], title="当前章", summary="正文")
    other = _create_node(client, project_id, parent_id=root["id"], title="另一章", summary="不要覆盖")
    client.post(f"{NODES_URL}/{first['id']}/select")
    generated = _generate(client, first["id"], count=1)
    assert generated.status_code == 200, generated.text
    candidate = generated.json()["candidates"][0]
    client.post(f"{NODES_URL}/{other['id']}/select")
    rejected = client.post(f"{NODES_URL}/{candidate['id']}/select?only_candidate=true")
    assert rejected.status_code == 409, rejected.text
    tree = _tree(client, project_id)
    assert tree["active_node_id"] == other["id"]
    assert candidate["id"] in {item["id"] for item in tree["nodes"]}
    assert _generate(client, first["id"], count=1).status_code == 409


def test_quick_branch_respects_ending(client: TestClient) -> None:
    project_id = _create_project(client)
    root = _root(client, project_id)
    candidate = _generate(client, root["id"], count=1).json()["candidates"][0]
    assert client.post(f"{NODES_URL}/{root['id']}/ending", json={"is_ending": True}).status_code == 200
    assert client.post(f"{NODES_URL}/{candidate['id']}/select?only_candidate=true").status_code == 409
    assert _tree(client, project_id)["active_node_id"] == root["id"]


def test_generate_accepts_instruction_and_defaults_to_three(client: TestClient) -> None:
    project_id = _create_project(client)
    root = _root(client, project_id)

    response = _generate(client, root["id"], instruction="更悬疑一点")
    assert response.status_code == 200, response.text
    assert len(response.json()["candidates"]) == 3


def test_generate_unknown_node_returns_unified_404(client: TestClient) -> None:
    response = _generate(client, "missing-node", count=3)
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "NODE_NOT_FOUND"


def test_selected_candidate_enters_active_path(client: TestClient) -> None:
    project_id = _create_project(client)
    root = _root(client, project_id)
    candidates = _generate(client, root["id"], count=3).json()["candidates"]

    chosen = candidates[1]
    response = client.post(f"{NODES_URL}/{chosen['id']}/select")
    assert response.status_code == 200, response.text
    result = response.json()

    assert result["active_node_id"] == chosen["id"]
    assert result["active_path"] == [root["id"], chosen["id"]]
    assert result["removed_candidates"] == 2

    tree = _tree(client, project_id)
    assert tree["node_count"] == 2
    ids = {node["id"] for node in tree["nodes"]}
    assert candidates[0]["id"] not in ids
    assert candidates[2]["id"] not in ids
    statuses = {node["id"]: node["status"] for node in tree["nodes"]}
    assert statuses[chosen["id"]] == "selected"


def test_selected_candidate_can_be_edited_through_patch(client: TestClient) -> None:
    project_id = _create_project(client)
    root = _root(client, project_id)
    candidate = _generate(client, root["id"], count=3).json()["candidates"][0]

    response = client.patch(
        f"{NODES_URL}/{candidate['id']}",
        json={"title": "改过的标题", "core": "改过的核心"},
    )
    assert response.status_code == 200, response.text
    assert response.json()["title"] == "改过的标题"

    tree = _tree(client, project_id)
    titles = {node["title"] for node in tree["nodes"]}
    assert "改过的标题" in titles


def test_generate_from_branch_node_does_not_change_active_path(
    client: TestClient,
) -> None:
    project_id = _create_project(client)
    root = _root(client, project_id)
    manual = _create_node(
        client,
        project_id,
        parent_id=root["id"],
        title="人工旧分支",
        summary="手动保留的分支",
    )
    candidates = _generate(client, root["id"], count=3).json()["candidates"]
    client.post(f"{NODES_URL}/{candidates[0]['id']}/select")

    # 未选 AI 候选已被清理；在人工旧分支上继续生成，不打断当前路径。
    response = _generate(client, manual["id"], count=3)
    assert response.status_code == 200, response.text

    tree = _tree(client, project_id)
    assert tree["active_path"] == [root["id"], candidates[0]["id"]]
    assert tree["node_count"] == 6


class _PartialCandidateProvider:
    name = "partial-candidates"
    model = "partial-candidates"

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
                    "title": "可用候选",
                    "summary": (
                        "主角在雨夜关店时发现门缝里塞着一封旧信，"
                        "信上写着三年前失踪者的名字。他决定顺着地址去找，"
                        "却在巷口看见房东正把同样的信交给另一个人，"
                        "对方转身时露出他熟悉的旧伤疤，并叫出了他的名字。"
                    ),
                    "core": "主角拿到信并决定追查，但房东开始怀疑他；他失去安全落脚点，获得一条新线索。",
                },
                {"title": "缺摘要"},
                {"title": "太短候选", "summary": "太短", "core": "变化"},
                {"title": "可用候选", "summary": "同一批重复"},
            ]
        }
        return LLMResult(
            text=json.dumps(payload, ensure_ascii=False), model=self.model
        )


def test_candidates_partial_success_skips_invalid_and_duplicate(
    client: TestClient, monkeypatch
) -> None:
    project_id = _create_project(client)
    root = _root(client, project_id)
    monkeypatch.setattr(
        "app.routers.tree.build_provider",
        lambda settings: _PartialCandidateProvider(),
    )

    response = _generate(client, root["id"], count=3)
    assert response.status_code == 200, response.text
    body = response.json()
    assert [item["title"] for item in body["candidates"]] == ["可用候选"]
    assert body["skipped"] == 3


def test_candidates_all_invalid_returns_502(
    client: TestClient, monkeypatch
) -> None:
    project_id = _create_project(client)
    root = _root(client, project_id)

    class InvalidProvider(_PartialCandidateProvider):
        def generate_json(self, **kwargs: Any) -> LLMResult:
            payload = {
                "candidates": [
                    {"title": "", "summary": "空标题"},
                    {"summary": "缺标题"},
                ]
            }
            return LLMResult(
                text=json.dumps(payload, ensure_ascii=False), model=self.model
            )

    monkeypatch.setattr(
        "app.routers.tree.build_provider", lambda settings: InvalidProvider()
    )
    response = _generate(client, root["id"], count=3)
    assert response.status_code == 502, response.text
    assert response.json()["error"]["code"] == "LLM_INVALID_SCHEMA"
    assert "可用的候选" in response.json()["error"]["message"]