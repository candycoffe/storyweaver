"""台账 API：提取、手动更新、裁决，以及正文审核 blocked 分支。"""

from __future__ import annotations

from typing import Any

from fastapi.testclient import TestClient

from app.llm.base import LLMResult

PROJECTS_URL = "/api/v1/projects"
NODES_URL = "/api/v1/nodes"


def _create_project(client: TestClient) -> str:
    response = client.post(PROJECTS_URL, json={"title": "台账 API 测试"})
    assert response.status_code == 201, response.text
    return response.json()["id"]


def _create_node(
    client: TestClient,
    project_id: str,
    *,
    content: str | None = None,
    parent_id: str | None = None,
) -> dict[str, Any]:
    body: dict[str, Any] = {
        "title": "01 开场",
        "summary": "林默在旧书店擦杯子。",
        "parent_id": parent_id,
    }
    if content is not None:
        body["content"] = content
    response = client.post(f"{PROJECTS_URL}/{project_id}/nodes", json=body)
    assert response.status_code == 201, response.text
    return response.json()


def _ledger(client: TestClient, project_id: str, **params: Any):
    return client.get(f"{PROJECTS_URL}/{project_id}/ledger", params=params)


def test_extract_writes_without_extra_confirmation(client: TestClient) -> None:
    project_id = _create_project(client)
    node = _create_node(client, project_id, content="林默在旧书店里擦杯子。")

    response = client.post(
        f"{PROJECTS_URL}/{project_id}/ledger:extract",
        json={"node_id": node["id"]},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["counts"]["facts"]["created"] == 1
    assert body["facts"]
    assert body["facts"][0]["subject_name"] == "主角"
    assert body["facts"][0]["confidence"] == "inferred"

    # 再提取一次：同值不重复写入
    again = client.post(
        f"{PROJECTS_URL}/{project_id}/ledger:extract",
        json={"node_id": node["id"]},
    )
    assert again.status_code == 200, again.text
    assert again.json()["counts"]["facts"]["created"] == 0
    assert len(_ledger(client, project_id).json()["facts"]) == 1


def test_extract_requires_node_content(client: TestClient) -> None:
    project_id = _create_project(client)
    node = _create_node(client, project_id)
    response = client.post(
        f"{PROJECTS_URL}/{project_id}/ledger:extract",
        json={"node_id": node["id"]},
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "LEDGER_TEXT_REQUIRED"


def test_manual_update_and_resolve(client: TestClient) -> None:
    project_id = _create_project(client)
    node = _create_node(client, project_id)

    created = client.post(
        f"{PROJECTS_URL}/{project_id}/ledger:update",
        json={
            "kind": "fact",
            "node_id": node["id"],
            "data": {
                "subject_type": "character",
                "subject_name": "林默",
                "predicate": "location",
                "value": "旧书店",
                "confidence": "fact",
                "evidence": "他一直在旧书店擦杯子。",
            },
        },
    )
    assert created.status_code == 200, created.text
    fact = created.json()["facts"][0]
    assert fact["valid_at_node"] is True
    assert fact["source"] == "author"

    edited = client.post(
        f"{PROJECTS_URL}/{project_id}/ledger:update",
        json={
            "kind": "fact",
            "id": fact["id"],
            "node_id": node["id"],
            "data": {"value": "码头"},
        },
    )
    assert edited.status_code == 200, edited.text
    assert edited.json()["facts"][0]["value"] == "码头"

    voided = client.post(
        f"{PROJECTS_URL}/{project_id}/ledger:resolve",
        json={"kind": "fact", "id": fact["id"], "action": "void"},
    )
    assert voided.status_code == 200, voided.text
    assert voided.json()["facts"] == []

    with_old = _ledger(client, project_id, include_superseded=True).json()
    assert with_old["facts"][0]["status"] == "superseded"

    restored = client.post(
        f"{PROJECTS_URL}/{project_id}/ledger:resolve",
        json={"kind": "fact", "id": fact["id"], "action": "restore"},
    )
    assert restored.status_code == 200, restored.text
    assert restored.json()["facts"][0]["status"] == "active"

    relation = client.post(
        f"{PROJECTS_URL}/{project_id}/ledger:update",
        json={
            "kind": "relation",
            "node_id": node["id"],
            "data": {
                "a_name": "林默",
                "b_name": "苏眠",
                "surface": "信任",
                "true_relation": "卧底-伪装中",
                "known_by": {"林默": False, "读者": True},
                "facade": True,
            },
        },
    )
    assert relation.status_code == 200, relation.text
    assert relation.json()["relations"][0]["known_by"] == {
        "林默": False,
        "读者": True,
    }

    event = client.post(
        f"{PROJECTS_URL}/{project_id}/ledger:update",
        json={
            "kind": "event",
            "node_id": node["id"],
            "data": {
                "kind": "foreshadow",
                "description": "断剑的来历",
                "keywords": ["断剑", "来历"],
                "state": "planned",
                "planned_reveal_node": node["id"],
            },
        },
    )
    assert event.status_code == 200, event.text
    event_id = event.json()["events"][0]["id"]
    recovered = client.post(
        f"{PROJECTS_URL}/{project_id}/ledger:resolve",
        json={
            "kind": "event",
            "id": event_id,
            "action": "recover",
            "node_id": node["id"],
        },
    )
    assert recovered.status_code == 200, recovered.text
    assert recovered.json()["events"][0]["state"] == "recovered"
    assert recovered.json()["events"][0]["recovered_node"] == node["id"]


def test_extract_marks_due_event_deferred(client: TestClient) -> None:
    project_id = _create_project(client)
    node = _create_node(client, project_id, content="林默在旧书店擦杯子。")

    created = client.post(
        f"{PROJECTS_URL}/{project_id}/ledger:update",
        json={
            "kind": "event",
            "node_id": node["id"],
            "data": {
                "kind": "foreshadow",
                "description": "断剑的来历",
                "keywords": ["断剑", "来历"],
                "state": "planned",
                "planned_reveal_node": node["id"],
            },
        },
    )
    assert created.status_code == 200, created.text

    extracted = client.post(
        f"{PROJECTS_URL}/{project_id}/ledger:extract",
        json={"node_id": node["id"]},
    )
    assert extracted.status_code == 200, extracted.text
    assert extracted.json()["deferred_count"] == 1

    events = _ledger(client, project_id).json()["events"]
    assert events[0]["review_count"] == 1
    assert events[0]["defer_reason"] == "本章评估未回收"


def test_content_audit_flags_dead_character(client: TestClient) -> None:
    project_id = _create_project(client)
    node = _create_node(client, project_id)

    created = client.post(
        f"{PROJECTS_URL}/{project_id}/ledger:update",
        json={
            "kind": "fact",
            "node_id": node["id"],
            "data": {
                "subject_type": "character",
                "subject_name": "老周",
                "predicate": "状态",
                "value": "已死亡",
            },
        },
    )
    assert created.status_code == 200, created.text

    blocked = client.post(
        f"{NODES_URL}/{node['id']}/content:audit",
        json={"content": "老周推门进来，站在柜台后面。"},
    )
    assert blocked.status_code == 200, blocked.text
    body = blocked.json()
    assert body["conflicts"]
    assert body["conflicts"][0]["rule_id"] == "ledger.dead_character"
    assert body["quality"]["blocked"] is True
    assert body["quality"]["passed"] is False

    safe = client.post(
        f"{NODES_URL}/{node['id']}/content:audit",
        json={"content": "林默把钥匙放在桌上，出门。"},
    )
    assert safe.status_code == 200, safe.text
    assert safe.json()["conflicts"] == []
    assert safe.json()["quality"]["blocked"] is False


def test_generate_preview_returns_manifest_and_blocked_conflicts(
    client: TestClient, monkeypatch
) -> None:
    project_id = _create_project(client)
    node = _create_node(client, project_id)

    client.post(
        f"{PROJECTS_URL}/{project_id}/ledger:update",
        json={
            "kind": "fact",
            "node_id": node["id"],
            "data": {
                "subject_type": "character",
                "subject_name": "老周",
                "predicate": "状态",
                "value": "已死亡",
            },
        },
    )

    class ConflictProvider:
        name = "conflict"
        model = "conflict"

        def generate_text(
            self, *, system: str, user: str, max_tokens: int, **kwargs: Any
        ) -> LLMResult:
            return LLMResult(text="老周推门进来。", model=self.model)

        def generate_json(
            self, *, system: str, user: str, max_tokens: int, task: str, **kwargs: Any
        ) -> LLMResult:
            return LLMResult(text="{}", model=self.model)

    monkeypatch.setattr(
        "app.routers.tree.build_provider", lambda settings: ConflictProvider()
    )

    response = client.post(
        f"{NODES_URL}/{node['id']}/content:generate",
        json={"preview": True},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["content"] == "老周推门进来。"
    assert body["conflicts"]
    assert body["quality"]["blocked"] is True
    assert body["quality"]["conflict_rounds"] == 2
    manifest = body["context_manifest"]
    ledger_block = next(
        block for block in manifest if block["id"] == "ledger_facts"
    )
    assert ledger_block["chars"] > 0
    assert ledger_block["dropped"] is False

    # 非预览写入被拒绝
    write = client.post(
        f"{NODES_URL}/{node['id']}/content:generate",
        json={"preview": False},
    )
    assert write.status_code == 409
    assert write.json()["error"]["code"] == "CONTENT_CONFLICTS_UNRESOLVED"

def test_read_historical_node_exposes_its_effective_state(client):
    p=client.post('/api/v1/projects',json={'title':'anonymous temporal fixture'}).json()['id']
    base=f'/api/v1/projects/{p}'
    root=client.post(base+'/nodes',json={'title':'root','summary':'root'}).json()['id']
    child=client.post(base+'/nodes',json={'title':'next','summary':'next','parent_id':root}).json()['id']
    for node,value in [(root,'before'),(child,'after')]:
        r=client.post(base+'/ledger:update',json={'kind':'fact','node_id':node,'data':{'subject_type':'character','subject_name':'A','predicate':'state','value':value}})
        assert r.status_code==200,r.text
    for node,value in [(root,'before'),(child,'after')]:
        response=client.get(base+'/ledger',params={'node_id':node}).json()
        assert [f['value'] for f in response['facts'] if f['valid_at_node']]==[value]
