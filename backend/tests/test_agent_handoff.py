"""C3：跨 Run 交接摘要（方案 §4.4 第 10 步）——预览、保存、回退与失效。"""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.errors import AppError
from app.models import AgentRun, LLMCall, NodeRevision, Node


def _project(client: TestClient, title: str = "交接测试") -> str:
    response = client.post("/api/v1/projects", json={"title": title})
    assert response.status_code == 201, response.text
    return response.json()["id"]


def _node(
    client: TestClient,
    project_id: str,
    *,
    title: str = "第一章",
    content: str = "旧正文。",
) -> str:
    response = client.post(
        f"/api/v1/projects/{project_id}/nodes",
        json={"title": title, "summary": "摘要", "core": "核心", "content": content},
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


def _conversation(client: TestClient, project_id: str) -> str:
    response = client.post(
        f"/api/v1/projects/{project_id}/agent/conversations",
        json={"title": "交接对话"},
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


def _run_via_turn(
    client: TestClient, project_id: str, node_id: str | None
) -> str:
    """走真实 Run 流程（fake provider 内联执行），拿到带步骤与提案的 Run。"""
    conversation_id = _conversation(client, project_id)
    body: dict = {"goal": "续写第一章，保留铜铃线索"}
    if node_id:
        body["node_id"] = node_id
    turn = client.post(
        f"/api/v1/projects/{project_id}/agent/conversations/{conversation_id}/turns",
        json=body,
    )
    assert turn.status_code == 202, turn.text
    return turn.json()["run_id"]


def _handoff_url(project_id: str, run_id: str) -> str:
    return f"/api/v1/projects/{project_id}/agent/runs/{run_id}/handoff"


def _generate(client: TestClient, project_id: str, run_id: str, **body):
    return client.post(
        f"/api/v1/projects/{project_id}/agent/runs/{run_id}:handoff",
        json=body or {},
    )


def _save(client: TestClient, project_id: str, run_id: str, **body):
    return client.put(_handoff_url(project_id, run_id), json=body)


def _read(client: TestClient, project_id: str, run_id: str):
    return client.get(_handoff_url(project_id, run_id))


def test_preview_uses_model_and_does_not_write(
    client: TestClient, session_factory
) -> None:
    project_id = _project(client)
    node_id = _node(client, project_id)
    run_id = _run_via_turn(client, project_id, node_id)

    # 预览之前：GET 是 null，不编一份空交接出来。
    assert _read(client, project_id, run_id).json() is None

    response = _generate(client, project_id, run_id)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["generator"] == "model"
    assert body["saved"] is False
    assert body["fallback_reason"] is None
    assert body["goal"]
    assert body["confirmed"]
    assert body["next_steps"]
    assert body["sources"], body
    assert any(
        source["node_id"] == node_id for source in body["sources"]
    )
    assert body["stale"] is False
    assert "## 目标" in body["markdown"]
    assert body["meta"]["model"]

    with session_factory() as session:
        run = session.get(AgentRun, run_id)
        assert run is not None
        # 预览不落库：作者没点保存之前，数据库里不该有交接。
        assert run.handoff_json is None

    assert _read(client, project_id, run_id).json() is None


def test_author_choice_skips_model_call(client: TestClient, session_factory) -> None:
    project_id = _project(client)
    node_id = _node(client, project_id)
    run_id = _run_via_turn(client, project_id, node_id)

    response = _generate(client, project_id, run_id, use_model=False)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["generator"] == "deterministic"
    assert body["fallback_reason"] == "author_choice"
    assert any("没有调用模型" in note for note in body["notes"])
    assert body["meta"] is None

    with session_factory() as session:
        calls = (
            session.query(LLMCall)
            .filter(LLMCall.endpoint == "agent:handoff")
            .all()
        )
        assert calls == []


def test_budget_exhausted_uses_deterministic_draft(
    client: TestClient, session_factory
) -> None:
    project_id = _project(client)
    node_id = _node(client, project_id)
    run_id = _run_via_turn(client, project_id, node_id)

    with session_factory() as session:
        run = session.get(AgentRun, run_id)
        assert run is not None
        # 剩余额度不可能再腾出 2000 tokens。
        run.max_tokens = 100
        session.commit()

    body = _generate(client, project_id, run_id).json()
    assert body["generator"] == "deterministic"
    assert body["fallback_reason"] == "budget_exhausted"
    assert any("2000" in note for note in body["notes"])


def test_provider_failure_falls_back_and_logs_error(
    client: TestClient, session_factory, monkeypatch
) -> None:
    project_id = _project(client)
    node_id = _node(client, project_id)
    run_id = _run_via_turn(client, project_id, node_id)

    class _BrokenProvider:
        model = "broken"

        def generate_json(self, **_kwargs):
            raise AppError(502, "LLM_INVALID_JSON", "模型返回的 JSON 无法解析", False)

        def close(self) -> None:
            pass

    monkeypatch.setattr(
        "app.routers.agent_handoff.build_provider",
        lambda _settings: _BrokenProvider(),
    )

    response = _generate(client, project_id, run_id)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["generator"] == "deterministic"
    assert body["fallback_reason"] == "provider_error"
    assert any("LLM_INVALID_JSON" in note for note in body["notes"])
    # 回退也要留痕：失败调用同样记进 llm_calls，否则「这次花了没花」无从核对。
    with session_factory() as session:
        calls = (
            session.query(LLMCall)
            .filter(LLMCall.endpoint == "agent:handoff")
            .all()
        )
        assert len(calls) == 1
        assert calls[0].status == "error"
        assert calls[0].run_id == run_id


def test_save_then_get_round_trip(client: TestClient, session_factory) -> None:
    project_id = _project(client)
    node_id = _node(client, project_id)
    run_id = _run_via_turn(client, project_id, node_id)

    draft = _generate(client, project_id, run_id).json()
    saved = _save(
        client,
        project_id,
        run_id,
        goal="把这一章改成倒叙开头",
        confirmed=["读过第一章", "生成过一版草稿"],
        open=["倒叙开头要不要保留铜铃"],
        rejected=["推翻整章重写"],
        next_steps=["先确认开头方式"],
        generator=draft["generator"],
        fallback_reason=draft["fallback_reason"],
        created_at=draft["created_at"],
    )
    assert saved.status_code == 200, saved.text
    body = saved.json()
    assert body["saved"] is True
    assert body["goal"] == "把这一章改成倒叙开头"
    assert body["confirmed"] == ["读过第一章", "生成过一版草稿"]
    assert body["rejected"] == ["推翻整章重写"]
    assert body["saved_at"]
    assert body["stale"] is False

    stored = _read(client, project_id, run_id).json()
    assert stored is not None
    assert stored["saved"] is True
    assert stored["goal"] == "把这一章改成倒叙开头"
    assert stored["next_steps"] == ["先确认开头方式"]

    with session_factory() as session:
        run = session.get(AgentRun, run_id)
        assert run is not None and run.handoff_json


def test_save_recomputes_sources_from_current_content(
    client: TestClient, session_factory
) -> None:
    project_id = _project(client)
    node_id = _node(client, project_id, content="最初的正文。")
    run_id = _run_via_turn(client, project_id, node_id)

    first = _save(client, project_id, run_id, goal="接着写")
    assert first.status_code == 200, first.text
    first_hash = first.json()["sources"][0]["content_hash"]

    patched = client.patch(
        f"/api/v1/nodes/{node_id}", json={"content": "作者改过的正文。"}
    )
    assert patched.status_code == 200, patched.text

    # 作者改完正文再保存：来源 hash 必须跟着走，不能沿用旧值冒充有效。
    second = _save(client, project_id, run_id, goal="接着写")
    assert second.status_code == 200, second.text
    second_hash = second.json()["sources"][0]["content_hash"]
    assert second_hash != first_hash
    assert second.json()["stale"] is False


def test_handoff_goes_stale_after_content_change(
    client: TestClient, session_factory
) -> None:
    project_id = _project(client)
    node_id = _node(client, project_id, content="最初的正文。")
    run_id = _run_via_turn(client, project_id, node_id)
    _save(client, project_id, run_id, goal="接着写")

    patched = client.patch(
        f"/api/v1/nodes/{node_id}", json={"content": "改过的正文。"}
    )
    assert patched.status_code == 200, patched.text

    body = _read(client, project_id, run_id).json()
    assert body["stale"] is True
    statuses = {
        source["node_id"]: source["status"] for source in body["sources"]
    }
    assert statuses[node_id] == "changed"


def test_handoff_marks_deleted_source(
    client: TestClient, session_factory
) -> None:
    project_id = _project(client)
    node_id = _node(client, project_id)
    run_id = _run_via_turn(client, project_id, node_id)
    _save(client, project_id, run_id, goal="接着写")

    deleted = client.delete(f"/api/v1/nodes/{node_id}")
    assert deleted.status_code == 204, deleted.text

    body = _read(client, project_id, run_id).json()
    assert body is not None
    assert body["stale"] is True
    assert any(source["status"] == "deleted" for source in body["sources"])


def test_handoff_without_sources_is_unknown(
    client: TestClient, session_factory
) -> None:
    """整部作品级的任务没有目标章节：没有来源就判不了，返回 None 而不是 False。"""
    project_id = _project(client)
    conversation_id = _conversation(client, project_id)
    with session_factory() as session:
        run = AgentRun(
            conversation_id=conversation_id,
            project_id=project_id,
            user_goal="整理整部作品的节奏",
            target_node_id=None,
            status="completed",
            prompt_version="v2",
            prompt_hash="0" * 64,
            model="test",
        )
        session.add(run)
        session.commit()
        run_id = run.id

    body = _generate(client, project_id, run_id, use_model=False).json()
    assert body["sources"] == []
    assert body["stale"] is None


def test_handoff_does_not_touch_canon(
    client: TestClient, session_factory
) -> None:
    project_id = _project(client)
    node_id = _node(client, project_id, content="作者的原稿。")
    run_id = _run_via_turn(client, project_id, node_id)
    with session_factory() as session:
        before_revisions = (
            session.query(NodeRevision).filter_by(node_id=node_id).count()
        )

    _generate(client, project_id, run_id)
    _save(client, project_id, run_id, goal="接着写")

    with session_factory() as session:
        after_revisions = (
            session.query(NodeRevision).filter_by(node_id=node_id).count()
        )
        assert after_revisions == before_revisions
        # 交接只是 Run 的一列，不写正文、不写版本、不进台账。
        assert session.query(Node).filter_by(id=node_id).one().content == "作者的原稿。"


def test_handoff_unknown_run_returns_404(
    client: TestClient, session_factory
) -> None:
    project_id = _project(client)
    missing = _generate(client, project_id, "not-exist")
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "AGENT_RUN_NOT_FOUND"

    read = _read(client, project_id, "not-exist")
    assert read.status_code == 404
