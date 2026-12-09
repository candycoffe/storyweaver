"""Agent 纵切：动态工具、安全写入、断点恢复与幂等。"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from types import SimpleNamespace
from typing import Any

from fastapi.testclient import TestClient

from app.agent.runtime import (
    ALLOWED_TOOL_NAMES,
    fail_stale_runs,
    recover_interrupted_runs,
    run_agent,
)
from app.agent.tools import build_registry
from app.agent.transcript import (
    append_message,
    transcript_usage,
)
from app.errors import AppError
from app.models import (
    AgentDraft,
    AgentMessage,
    AgentProposal,
    AgentRun,
    AgentRunStep,
    LLMCall,
    Project,
)
from app.schemas import GenerationMeta


def _create_project(client: TestClient) -> str:
    response = client.post("/api/v1/projects", json={"title": "Agent 测试"})
    assert response.status_code == 201, response.text
    return response.json()["id"]


def _create_node(
    client: TestClient, project_id: str, content: str = ""
) -> dict[str, Any]:
    response = client.post(
        f"/api/v1/projects/{project_id}/nodes",
        json={
            "title": "第一章",
            "summary": "开端",
            "core": "人物进入现场",
            "content": content,
            "writing_mode": "ai",
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


def _create_conversation(client: TestClient, project_id: str) -> str:
    response = client.post(
        f"/api/v1/projects/{project_id}/agent/conversations",
        json={"title": "续写"},
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


def _make_run(
    client: TestClient,
    session_factory,
    project_id: str,
    node_id: str,
    *,
    status: str = "queued",
) -> AgentRun:
    conversation_id = _create_conversation(client, project_id)
    with session_factory() as session:
        run = AgentRun(
            conversation_id=conversation_id,
            project_id=project_id,
            user_goal="按当前大纲续写第一章，不要提前揭示来客身份",
            target_node_id=node_id,
            status=status,
            authorized_tools_json=json.dumps(list(ALLOWED_TOOL_NAMES)),
            write_scope_json=json.dumps({"draft": True, "proposal": "node_content"}),
            prompt_version="v1",
            prompt_hash="0" * 64,
            model="test",
        )
        session.add(run)
        session.commit()
        session.refresh(run)
        return run


def _scripted(decisions: list[dict[str, Any]]):
    from app.agent.base import ScriptedAgentProvider

    return ScriptedAgentProvider(decisions)


def _make_proposal(
    session_factory,
    project_id: str,
    node: dict[str, Any],
    conversation_id: str,
    *,
    content: str,
    key: str,
) -> tuple[str, str]:
    with session_factory() as session:
        run = AgentRun(
            conversation_id=conversation_id,
            project_id=project_id,
            user_goal="续写",
            target_node_id=node["id"],
            status="completed",
            prompt_version="v1",
            prompt_hash="0" * 64,
            model="test",
        )
        session.add(run)
        session.flush()
        proposal = AgentProposal(
            run_id=run.id,
            project_id=project_id,
            target_type="node_content",
            target_id=node["id"],
            action="replace_content",
            base_content_hash=node["content_hash"],
            payload_json=json.dumps({"content": content}, ensure_ascii=False),
            summary="续写",
            idempotency_key=key,
        )
        session.add(proposal)
        session.commit()
        return run.id, proposal.id


def test_agent_dynamic_tools_creates_proposal_without_writing_canon(
    client: TestClient, session_factory
) -> None:
    project_id = _create_project(client)
    node = _create_node(client, project_id, "旧正文。")
    run = _make_run(client, session_factory, project_id, node["id"])
    provider = _scripted(
        [
            {"kind": "tool", "tool_name": "get_project_snapshot", "arguments": {}},
            {"kind": "tool", "tool_name": "generate_content_draft", "arguments": {}},
            {"kind": "tool", "tool_name": "check_content_draft", "arguments": {}},
            {
                "kind": "tool",
                "tool_name": "create_content_proposal",
                "arguments": {"summary": "续写草稿"},
            },
            {"kind": "final", "message": "草稿与检查已完成，请确认提案。"},
        ]
    )
    with session_factory() as session:
        current = session.get(AgentRun, run.id)
        result = run_agent(
            session,
            run.id,
            provider_override=provider,
            tool_registry=build_registry(),
        )
        assert result.run.status == "completed", result.run.error_message
        assert len(result.proposals) == 1
        assert result.run.provider_calls >= 2

        target = session.get(__import__("app.models", fromlist=["Node"]).Node, node["id"])
        assert target is not None and target.content == "旧正文。"

    detail = client.get(f"/api/v1/projects/{project_id}/agent/runs/{run.id}").json()
    assert [step["tool_name"] for step in detail["steps"] if step["tool_name"]][-1] == (
        "create_content_proposal"
    )
    assert detail["proposals"][0]["summary"] == "续写草稿"
    assert detail["cost_estimate"] is None
    assert len(detail["steps"]) >= 7


def test_agent_final_answer_is_persisted_and_exposed(
    client: TestClient, session_factory
) -> None:
    """`final` 的答复必须留存，否则用户界面上什么都看不到。

    修复前的行为：`final` 分支只把状态置为 completed，`waiting_reason` 被
    显式写成 None，答复文本既没进数据库也没进任何步骤记录。前端只渲染
    `waiting_reason`，于是用户点完发送只会看到一句「本轮已完成」。

    这个缺陷此前躲过了全部测试，因为既有用例都传了 `message`，却没有一条
    断言它被保存下来。所以这里除了断言正文，还要断言它与 waiting_reason
    互斥——否则「是否在等用户」会变成靠文本判断而不是靠状态。
    """
    project_id = _create_project(client)
    node = _create_node(client, project_id, "旧正文。")
    run = _make_run(client, session_factory, project_id, node["id"])
    answer = "他告知死期是在第九章，当时还剩一个星期。"
    provider = _scripted([{"kind": "final", "message": answer}])

    with session_factory() as session:
        result = run_agent(
            session,
            run.id,
            provider_override=provider,
            tool_registry=build_registry(),
        )
        assert result.run.status == "completed"
        assert result.run.final_answer == answer
        assert result.run.waiting_reason is None

    detail = client.get(f"/api/v1/projects/{project_id}/agent/runs/{run.id}")
    assert detail.status_code == 200, detail.text
    payload = detail.json()
    assert payload["status"] == "completed"
    assert payload["final_answer"] == answer
    assert payload["waiting_reason"] is None


def test_agent_turn_api_runs_fake_flow_through_check_and_proposal(
    client: TestClient,
) -> None:
    project_id = _create_project(client)
    node = _create_node(client, project_id, "旧正文。")
    conversation_id = _create_conversation(client, project_id)

    response = client.post(
        f"/api/v1/projects/{project_id}/agent/conversations/{conversation_id}/turns",
        json={
            "goal": "续写第一章，并检查后再给我提案",
            "node_id": node["id"],
            "idempotency_key": "api-turn-1",
        },
    )
    assert response.status_code == 202, response.text
    turn = response.json()
    assert turn["status"] == "completed"

    detail = client.get(
        f"/api/v1/projects/{project_id}/agent/runs/{turn['run_id']}"
    )
    assert detail.status_code == 200, detail.text
    run = detail.json()
    tool_names = [
        step["tool_name"] for step in run["steps"] if step["kind"] == "tool_call"
    ]
    assert tool_names == [
        "get_project_snapshot",
        "generate_content_draft",
        "check_content_draft",
        "create_content_proposal",
    ]
    assert run["status"] == "completed"
    assert len(run["proposals"]) == 1
    tree = client.get(f"/api/v1/projects/{project_id}/tree").json()
    assert next(item for item in tree["nodes"] if item["id"] == node["id"])[
        "content"
    ] == "旧正文。"


def test_agent_rejects_conflicting_draft_and_unscoped_write(
    client: TestClient, session_factory
) -> None:
    project_id = _create_project(client)
    node = _create_node(client, project_id, "旧正文。")
    conflict_run = _make_run(client, session_factory, project_id, node["id"])
    with session_factory() as session:
        session.add(
            AgentDraft(
                run_id=conflict_run.id,
                node_id=node["id"],
                content="冲突草稿",
                base_content_hash=node["content_hash"],
                checks_json=json.dumps(
                    {"conflicts": [{"rule_id": "dead_character", "severity": "error"}]}
                ),
            )
        )
        session.commit()
    provider = _scripted(
        [{"kind": "tool", "tool_name": "create_content_proposal", "arguments": {}}]
    )
    with session_factory() as session:
        run_agent(
            session,
            conflict_run.id,
            provider_override=provider,
            tool_registry=build_registry(),
        )
        assert session.query(AgentProposal).filter_by(run_id=conflict_run.id).count() == 0

    scoped_run = _make_run(client, session_factory, project_id, node["id"])
    with session_factory() as session:
        run = session.get(AgentRun, scoped_run.id)
        run.write_scope_json = None
        session.commit()
    provider = _scripted(
        [
            {"kind": "tool", "tool_name": "generate_content_draft", "arguments": {}},
            {"kind": "final", "message": "结束"},
        ]
    )
    with session_factory() as session:
        run_agent(
            session,
            scoped_run.id,
            provider_override=provider,
            tool_registry=build_registry(),
        )
        assert session.query(AgentDraft).filter_by(run_id=scoped_run.id).count() == 0


def test_agent_requires_check_before_proposal(
    client: TestClient, session_factory
) -> None:
    project_id = _create_project(client)
    node = _create_node(client, project_id, "旧正文。")
    run = _make_run(client, session_factory, project_id, node["id"])
    with session_factory() as session:
        session.add(
            AgentDraft(
                run_id=run.id,
                node_id=node["id"],
                content="未检查草稿。",
                base_content_hash=node["content_hash"],
            )
        )
        session.commit()

    provider = _scripted(
        [
            {
                "kind": "tool",
                "tool_name": "create_content_proposal",
                "arguments": {},
            },
            {"kind": "final", "message": "缺少检查，停止提案"},
        ]
    )
    with session_factory() as session:
        result = run_agent(
            session,
            run.id,
            provider_override=provider,
            tool_registry=build_registry(),
        )
        assert result.run.status == "completed"
        proposal_step = next(
            step for step in result.steps if step.tool_name == "create_content_proposal"
        )
        assert proposal_step.error_code == "AGENT_CHECK_REQUIRED"
        assert session.query(AgentProposal).filter_by(run_id=run.id).count() == 0


def test_agent_proposal_apply_single_transaction_stale_and_idempotent(
    client: TestClient, session_factory
) -> None:
    project_id = _create_project(client)
    node = _create_node(client, project_id, "旧正文。")
    conversation_id = _create_conversation(client, project_id)
    run_id, proposal_id = _make_proposal(
        session_factory, project_id, node, conversation_id, content="新正文。", key="p1"
    )
    first = client.post(
        f"/api/v1/projects/{project_id}/agent/proposals/{proposal_id}:apply",
        json={"idempotency_key": "apply-1"},
    )
    assert first.status_code == 200, first.text
    second = client.post(
        f"/api/v1/projects/{project_id}/agent/proposals/{proposal_id}:apply",
        json={"idempotency_key": "apply-1"},
    )
    assert second.status_code == 200, second.text
    revisions = client.get(f"/api/v1/nodes/{node['id']}/revisions").json()
    assert len(revisions["revisions"]) == 1
    tree = client.get(f"/api/v1/projects/{project_id}/tree").json()
    assert next(x for x in tree["nodes"] if x["id"] == node["id"])["content"] == "新正文。"
    with session_factory() as session:
        assert session.get(AgentProposal, proposal_id).status == "applied"
        assert session.get(AgentRun, run_id) is not None

    stale_project_id = _create_project(client)
    stale_node = _create_node(client, stale_project_id, "旧正文。")
    _, stale_id = _make_proposal(
        session_factory,
        stale_project_id,
        stale_node,
        conversation_id,
        content="过期草稿。",
        key="p2",
    )
    assert client.patch(
        f"/api/v1/nodes/{stale_node['id']}", json={"content": "作者修改。"}
    ).status_code == 200
    stale = client.post(
        f"/api/v1/projects/{stale_project_id}/agent/proposals/{stale_id}:apply",
        json={"idempotency_key": "apply-2"},
    )
    assert stale.status_code == 409, stale.text
    assert stale.json()["error"]["code"] == "AGENT_PROPOSAL_STALE"
    with session_factory() as session:
        assert session.get(AgentProposal, stale_id).status == "stale"
    tree = client.get(f"/api/v1/projects/{stale_project_id}/tree").json()
    assert next(x for x in tree["nodes"] if x["id"] == stale_node["id"])["content"] == (
        "作者修改。"
    )


def test_resume_requeues_and_recovery_marks_running_partial(
    client: TestClient, session_factory
) -> None:
    project_id = _create_project(client)
    node = _create_node(client, project_id)
    conversation_id = _create_conversation(client, project_id)
    with session_factory() as session:
        running = AgentRun(
            conversation_id=conversation_id,
            project_id=project_id,
            user_goal="正在执行",
            target_node_id=node["id"],
            status="running",
            prompt_version="v1",
            prompt_hash="0" * 64,
            model="test",
        )
        queued = AgentRun(
            conversation_id=conversation_id,
            project_id=project_id,
            user_goal="等待执行",
            target_node_id=node["id"],
            status="queued",
            prompt_version="v1",
            prompt_hash="0" * 64,
            model="test",
        )
        session.add_all([running, queued])
        session.flush()
        session.add(
            AgentRunStep(
                run_id=running.id,
                sequence=1,
                kind="tool_call",
                tool_name="get_project_snapshot",
                status="running",
            )
        )
        session.add(
            AgentMessage(
                conversation_id=conversation_id,
                run_id=running.id,
                sequence=1,
                role="user",
                provider_message_json='{"role":"user","content":"正在执行"}',
            )
        )
        session.commit()
        running_id, queued_id = running.id, queued.id

    with session_factory() as session:
        assert recover_interrupted_runs(session) == [queued_id]
        assert session.get(AgentRun, running_id).status == "partial"
        assert session.get(AgentRun, queued_id).status == "queued"
        assert session.query(AgentRunStep).filter_by(run_id=running_id).one().status == "partial"


def test_unknown_tool_is_rejected_without_side_effect(
    client: TestClient, session_factory
) -> None:
    project_id = _create_project(client)
    node = _create_node(client, project_id)
    run = _make_run(client, session_factory, project_id, node["id"])
    provider = _scripted([{"kind": "tool", "tool_name": "run_sql", "arguments": {}}])
    with session_factory() as session:
        result = run_agent(
            session, run.id, provider_override=provider, tool_registry=build_registry()
        )
        assert result.run.status == "failed"
        assert result.run.error_code == "AGENT_TOOL_UNAUTHORIZED"
        assert result.run.tool_calls == 0


def test_known_tool_must_be_in_run_authorization(
    client: TestClient, session_factory
) -> None:
    project_id = _create_project(client)
    node = _create_node(client, project_id)
    run = _make_run(client, session_factory, project_id, node["id"])
    with session_factory() as session:
        current = session.get(AgentRun, run.id)
        current.authorized_tools_json = json.dumps(["get_project_snapshot"])
        session.commit()

    provider = _scripted(
        [
            {"kind": "tool", "tool_name": "generate_content_draft", "arguments": {}},
            {"kind": "final", "message": "工具授权受限"},
        ]
    )
    with session_factory() as session:
        result = run_agent(
            session, run.id, provider_override=provider, tool_registry=build_registry()
        )
        assert result.run.status == "completed"
        tool_step = next(
            step for step in result.steps if step.tool_name == "generate_content_draft"
        )
        assert tool_step.error_code == "AGENT_TOOL_UNAUTHORIZED"
        assert session.query(AgentDraft).filter_by(run_id=run.id).count() == 0


def test_provider_budget_is_checked_before_tool_provider_call(
    client: TestClient, session_factory
) -> None:
    project_id = _create_project(client)
    node = _create_node(client, project_id)
    run = _make_run(client, session_factory, project_id, node["id"])
    with session_factory() as session:
        current = session.get(AgentRun, run.id)
        current.max_provider_calls = 1
        session.commit()

    provider = _scripted(
        [
            {"kind": "tool", "tool_name": "generate_content_draft", "arguments": {}},
        ]
    )
    with session_factory() as session:
        result = run_agent(
            session, run.id, provider_override=provider, tool_registry=build_registry()
        )
        assert result.run.status == "partial"
        assert result.run.error_code == "AGENT_PROVIDER_BUDGET"
        assert result.run.provider_calls == 1
        assert len(provider.calls) == 1
        assert session.query(AgentDraft).filter_by(run_id=run.id).count() == 0


def test_identical_tool_call_is_blocked_after_two_executions(
    client: TestClient, session_factory
) -> None:
    project_id = _create_project(client)
    node = _create_node(client, project_id)
    run = _make_run(client, session_factory, project_id, node["id"])
    snapshot = {
        "kind": "tool",
        "tool_name": "get_project_snapshot",
        "arguments": {},
    }
    provider = _scripted(
        [snapshot, snapshot, snapshot, {"kind": "final", "message": "结束"}]
    )
    with session_factory() as session:
        result = run_agent(
            session,
            run.id,
            provider_override=provider,
            tool_registry=build_registry(),
        )
        assert result.run.status == "completed"
        assert result.run.tool_calls == 2
        tool_steps = [
            step for step in result.steps if step.tool_name == "get_project_snapshot"
        ]
        assert [step.status for step in tool_steps] == [
            "success",
            "success",
            "error",
        ]
        assert tool_steps[-1].error_code == "AGENT_REPEATED_TOOL_CALL"


def test_identical_tool_call_limit_survives_resume(
    client: TestClient, session_factory
) -> None:
    project_id = _create_project(client)
    node = _create_node(client, project_id)
    run = _make_run(client, session_factory, project_id, node["id"], status="partial")
    arguments = "{}"
    with session_factory() as session:
        current = session.get(AgentRun, run.id)
        current.tool_calls = 2
        for sequence in (1, 2):
            session.add(
                AgentRunStep(
                    run_id=run.id,
                    sequence=sequence,
                    kind="tool_call",
                    tool_name="get_project_snapshot",
                    status="success",
                    arguments_json=arguments,
                )
            )
        session.commit()

    provider = _scripted(
        [
            {
                "kind": "tool",
                "tool_name": "get_project_snapshot",
                "arguments": {},
            },
            {"kind": "final", "message": "结束"},
        ]
    )
    with session_factory() as session:
        result = run_agent(
            session,
            run.id,
            provider_override=provider,
            tool_registry=build_registry(),
        )
        assert result.run.status == "completed", result.run.error_message
        assert result.run.tool_calls == 2
        latest = [
            step
            for step in result.steps
            if step.kind == "tool_call" and step.tool_name == "get_project_snapshot"
        ][-1]
        assert latest.status == "error"
        sequences = [step.sequence for step in result.steps]
        assert sequences == sorted(sequences)
        assert len(sequences) == len(set(sequences))
        assert latest.error_code == "AGENT_REPEATED_TOOL_CALL"


def test_agent_watchdog_marks_only_stale_running_run_partial(
    client: TestClient, session_factory
) -> None:
    project_id = _create_project(client)
    node = _create_node(client, project_id)
    conversation_id = _create_conversation(client, project_id)
    with session_factory() as session:
        stale = AgentRun(
            conversation_id=conversation_id,
            project_id=project_id,
            user_goal="卡住的运行",
            target_node_id=node["id"],
            status="running",
            heartbeat_at="2000-01-01T00:00:00Z",
            prompt_version="v1",
            prompt_hash="0" * 64,
            model="test",
        )
        live = AgentRun(
            conversation_id=conversation_id,
            project_id=project_id,
            user_goal="仍在运行",
            target_node_id=node["id"],
            status="running",
            heartbeat_at="9999-01-01T00:00:00Z",
            prompt_version="v1",
            prompt_hash="0" * 64,
            model="test",
        )
        session.add_all([stale, live])
        session.flush()
        session.add(
            AgentRunStep(
                run_id=stale.id,
                sequence=1,
                kind="tool_call",
                tool_name="get_project_snapshot",
                status="running",
            )
        )
        session.commit()
        stale_id, live_id = stale.id, live.id

    with session_factory() as session:
        assert fail_stale_runs(session, timeout_seconds=60) == 1
        assert session.get(AgentRun, stale_id).status == "partial"
        assert session.get(AgentRun, stale_id).error_code == "AGENT_STALE"
        assert session.get(AgentRun, live_id).status == "running"
        step = session.query(AgentRunStep).filter_by(run_id=stale_id).one()
        assert step.status == "partial"


def test_active_multistep_run_refreshes_heartbeat_before_watchdog(
    client: TestClient, session_factory
) -> None:
    project_id = _create_project(client)
    node = _create_node(client, project_id)
    run = _make_run(client, session_factory, project_id, node["id"])

    class HeartbeatProbeProvider:
        name = "heartbeat-probe"
        model = "heartbeat-probe"

        def __init__(self) -> None:
            self.calls = 0

        def generate_text(self, **_kwargs: Any):
            raise AssertionError("unexpected text generation")

        def generate_json(self, **_kwargs: Any):
            raise AssertionError("unexpected json generation")

        def generate_agent_decision(self, **_kwargs: Any):
            from app.llm.base import LLMResult

            self.calls += 1
            with session_factory() as probe:
                current = probe.get(AgentRun, run.id)
                assert current is not None
                if self.calls == 1:
                    # 模拟启动已久的 Run；本轮决策返回后必须刷新心跳。
                    current.started_at = "2000-01-01T00:00:00Z"
                    current.heartbeat_at = "2000-01-01T00:00:00Z"
                    current.updated_at = "2000-01-01T00:00:00Z"
                    probe.commit()
                    decision = {
                        "kind": "tool",
                        "tool_name": "get_project_snapshot",
                        "arguments": {},
                    }
                else:
                    heartbeat = datetime.fromisoformat(
                        str(current.heartbeat_at).replace("Z", "+00:00")
                    )
                    if heartbeat.tzinfo is None:
                        heartbeat = heartbeat.replace(tzinfo=timezone.utc)
                    assert (
                        datetime.now(timezone.utc) - heartbeat
                    ).total_seconds() < 60
                    assert fail_stale_runs(probe, timeout_seconds=60) == 0
                    decision = {"kind": "final", "message": "多步骤完成"}
            return LLMResult(
                text=json.dumps(decision, ensure_ascii=False),
                model=self.model,
                prompt_tokens=1,
                completion_tokens=1,
            )

    provider = HeartbeatProbeProvider()
    with session_factory() as session:
        result = run_agent(
            session,
            run.id,
            provider_override=provider,
            tool_registry=build_registry(),
        )
        assert result.run.status == "completed", result.run.error_message
        assert provider.calls == 2


def test_external_partial_state_stops_old_runtime_before_tool_side_effect(
    client: TestClient, session_factory
) -> None:
    project_id = _create_project(client)
    node = _create_node(client, project_id)
    run = _make_run(client, session_factory, project_id, node["id"])

    class SupersededProvider:
        name = "superseded-probe"
        model = "superseded-probe"

        def generate_text(self, **_kwargs: Any):
            raise AssertionError("unexpected text generation")

        def generate_json(self, **_kwargs: Any):
            raise AssertionError("unexpected json generation")

        def generate_agent_decision(self, **_kwargs: Any):
            from app.llm.base import LLMResult

            with session_factory() as probe:
                current = probe.get(AgentRun, run.id)
                assert current is not None
                current.status = "partial"
                current.error_code = "AGENT_STALE"
                current.error_message = "看门狗已标记"
                probe.commit()
            return LLMResult(
                text=json.dumps(
                    {
                        "kind": "tool",
                        "tool_name": "get_project_snapshot",
                        "arguments": {},
                    },
                    ensure_ascii=False,
                ),
                model=self.model,
                prompt_tokens=1,
                completion_tokens=1,
            )

    with session_factory() as session:
        result = run_agent(
            session,
            run.id,
            provider_override=SupersededProvider(),
            tool_registry=build_registry(),
        )
        assert result.run.status == "partial"
        assert result.run.error_code == "AGENT_STALE"
        assert not [
            step for step in result.steps if step.kind == "tool_call"
        ]


def test_transcript_append_stops_at_exact_char_and_byte_limits(
    client: TestClient, session_factory
) -> None:
    project_id = _create_project(client)
    node = _create_node(client, project_id)
    run = _make_run(client, session_factory, project_id, node["id"])
    payload = {"role": "user", "content": "汉字"}
    encoded = json.dumps(payload, ensure_ascii=False)

    with session_factory() as session:
        current = session.get(AgentRun, run.id)
        assert current is not None
        first = append_message(
            session,
            current,
            "user",
            payload,
            max_chars=len(encoded),
            max_bytes=10_000,
        )
        assert first.rejected is False
        assert first.limit_reached is True
        assert first.usage.chars == len(encoded)
        assert session.query(AgentMessage).filter_by(run_id=run.id).count() == 1

        second = append_message(
            session,
            current,
            "user",
            {"role": "user", "content": "再来一条"},
            max_chars=len(encoded),
            max_bytes=10_000,
        )
        assert second.rejected is True
        assert second.message is None
        assert session.query(AgentMessage).filter_by(run_id=run.id).count() == 1

    byte_payload = {"role": "user", "content": "😀"}
    byte_encoded = json.dumps(byte_payload, ensure_ascii=False)
    with session_factory() as session:
        current = session.get(AgentRun, run.id)
        assert current is not None
        byte_result = append_message(
            session,
            current,
            "user",
            byte_payload,
            max_chars=10_000,
            max_bytes=len(byte_encoded.encode("utf-8")) - 1,
        )
        assert byte_result.rejected is True
        assert byte_result.message is None


def test_runtime_transcript_limit_stops_before_tool_execution(
    client: TestClient, session_factory, monkeypatch
) -> None:
    project_id = _create_project(client)
    node = _create_node(client, project_id)
    run = _make_run(client, session_factory, project_id, node["id"])
    decision = {
        "kind": "tool",
        "tool_name": "get_project_snapshot",
        "arguments": {},
    }
    existing_payload = {"role": "user", "content": "已有上下文" * 8}
    assistant_payload = {
        "role": "assistant",
        "content": json.dumps(decision, ensure_ascii=False),
    }
    existing_size = len(json.dumps(existing_payload, ensure_ascii=False))
    exact_limit = existing_size + len(
        json.dumps(assistant_payload, ensure_ascii=False)
    )
    monkeypatch.setattr(
        "app.agent.transcript.get_settings",
        lambda: SimpleNamespace(
            agent_transcript_max_chars=exact_limit,
            agent_transcript_max_bytes=100_000,
        ),
    )
    with session_factory() as session:
        session.add(
            AgentMessage(
                conversation_id=run.conversation_id,
                run_id=run.id,
                sequence=1,
                role="user",
                provider_message_json=json.dumps(
                    existing_payload, ensure_ascii=False
                ),
            )
        )
        session.commit()

    provider = _scripted([decision])
    with session_factory() as session:
        result = run_agent(
            session,
            run.id,
            provider_override=provider,
            tool_registry=build_registry(),
        )
        assert result.run.status == "partial"
        assert result.run.error_code == "AGENT_TRANSCRIPT_LIMIT"
        assert len(provider.calls) == 1
        assert not [step for step in result.steps if step.kind == "tool_call"]
        assert transcript_usage(session, run.id).chars == exact_limit


def test_continue_api_stops_run_when_user_message_reaches_transcript_limit(
    client: TestClient, session_factory, monkeypatch
) -> None:
    project_id = _create_project(client)
    node = _create_node(client, project_id)
    run = _make_run(
        client,
        session_factory,
        project_id,
        node["id"],
        status="waiting_for_user",
    )
    existing_payload = {"role": "user", "content": "请补充说明"}
    continuation = "继续写，但不要揭示来客身份"
    appended_payload = {"role": "user", "content": continuation}
    exact_limit = len(
        json.dumps(existing_payload, ensure_ascii=False)
    ) + len(json.dumps(appended_payload, ensure_ascii=False))
    monkeypatch.setattr(
        "app.agent.transcript.get_settings",
        lambda: SimpleNamespace(
            agent_transcript_max_chars=exact_limit,
            agent_transcript_max_bytes=100_000,
        ),
    )
    with session_factory() as session:
        session.add(
            AgentMessage(
                conversation_id=run.conversation_id,
                run_id=run.id,
                sequence=1,
                role="user",
                provider_message_json=json.dumps(
                    existing_payload, ensure_ascii=False
                ),
            )
        )
        session.commit()

    response = client.post(
        f"/api/v1/projects/{project_id}/agent/runs/{run.id}:continue",
        json={"message": continuation},
    )
    assert response.status_code == 202, response.text
    detail = response.json()
    assert detail["status"] == "partial"
    assert detail["error_code"] == "AGENT_TRANSCRIPT_LIMIT"
    with session_factory() as session:
        assert transcript_usage(session, run.id).chars == exact_limit


def test_agent_write_scopes_are_independent(
    client: TestClient, session_factory
) -> None:
    project_id = _create_project(client)
    node = _create_node(client, project_id)
    draft_only = _make_run(client, session_factory, project_id, node["id"])
    with session_factory() as session:
        current = session.get(AgentRun, draft_only.id)
        current.write_scope_json = json.dumps({"draft": True})
        session.add(
            AgentDraft(
                run_id=current.id,
                node_id=node["id"],
                content="已检查草稿。",
                base_content_hash=node["content_hash"],
                checks_json=json.dumps({"audit": {}, "conflicts": []}),
            )
        )
        session.commit()

    provider = _scripted(
        [
            {
                "kind": "tool",
                "tool_name": "create_content_proposal",
                "arguments": {},
            },
            {"kind": "final", "message": "未授权，结束"},
        ]
    )
    with session_factory() as session:
        result = run_agent(
            session,
            draft_only.id,
            provider_override=provider,
            tool_registry=build_registry(),
        )
        proposal_step = next(
            step
            for step in result.steps
            if step.tool_name == "create_content_proposal"
        )
        assert proposal_step.error_code == "AGENT_WRITE_UNAUTHORIZED"
        assert session.query(AgentProposal).filter_by(run_id=draft_only.id).count() == 0

    proposal_only = _make_run(client, session_factory, project_id, node["id"])
    with session_factory() as session:
        current = session.get(AgentRun, proposal_only.id)
        current.write_scope_json = json.dumps({"proposal": "node_content"})
        session.commit()
    provider = _scripted(
        [
            {
                "kind": "tool",
                "tool_name": "generate_content_draft",
                "arguments": {},
            },
            {"kind": "final", "message": "未授权，结束"},
        ]
    )
    with session_factory() as session:
        result = run_agent(
            session,
            proposal_only.id,
            provider_override=provider,
            tool_registry=build_registry(),
        )
        generate_step = next(
            step
            for step in result.steps
            if step.tool_name == "generate_content_draft"
        )
        assert generate_step.error_code == "AGENT_WRITE_UNAUTHORIZED"
        assert session.query(AgentDraft).filter_by(run_id=proposal_only.id).count() == 0


def test_resume_count_is_persisted_and_capped_on_http_path(
    client: TestClient, session_factory, monkeypatch
) -> None:
    from app.routers import agent as agent_router

    project_id = _create_project(client)
    node = _create_node(client, project_id)
    run = _make_run(
        client,
        session_factory,
        project_id,
        node["id"],
        status="partial",
    )
    with session_factory() as session:
        current = session.get(AgentRun, run.id)
        current.resume_count = 2
        session.commit()

    monkeypatch.setattr(agent_router, "_start", lambda *_args, **_kwargs: None)
    first = client.post(
        f"/api/v1/projects/{project_id}/agent/runs/{run.id}:resume"
    )
    assert first.status_code == 202, first.text
    assert first.json()["status"] == "queued"
    with session_factory() as session:
        current = session.get(AgentRun, run.id)
        assert current.resume_count == 3
        current.status = "partial"
        session.commit()

    second = client.post(
        f"/api/v1/projects/{project_id}/agent/runs/{run.id}:resume"
    )
    assert second.status_code == 409, second.text
    assert second.json()["error"]["code"] == "AGENT_RESUME_LIMIT"


def test_failed_decision_request_consumes_provider_budget(
    client: TestClient, session_factory
) -> None:
    project_id = _create_project(client)
    node = _create_node(client, project_id)
    run = _make_run(client, session_factory, project_id, node["id"])

    class FailingProvider:
        name = "failing"
        model = "failing"

        def generate_text(self, **_kwargs: Any):
            raise AssertionError("unexpected text generation")

        def generate_json(self, **_kwargs: Any):
            raise AssertionError("unexpected json generation")

        def generate_agent_decision(self, **_kwargs: Any):
            raise AppError(502, "AGENT_TEST_PROVIDER_FAILED", "模拟失败")

    with session_factory() as session:
        result = run_agent(
            session,
            run.id,
            provider_override=FailingProvider(),
            tool_registry=build_registry(),
        )
        assert result.run.status == "failed"
        assert result.run.error_code == "AGENT_TEST_PROVIDER_FAILED"
        assert result.run.provider_calls == 1


def test_token_budget_stops_before_another_provider_request(
    client: TestClient, session_factory, monkeypatch
) -> None:
    project_id = _create_project(client)
    node = _create_node(client, project_id)
    run = _make_run(client, session_factory, project_id, node["id"])
    with session_factory() as session:
        current = session.get(AgentRun, run.id)
        current.max_tokens = 100
        session.commit()

    def oversized_generation(**_kwargs: Any):
        from app.services.content_generation import GeneratedContent

        return GeneratedContent(
            text="超预算草稿。",
            meta=GenerationMeta(
                model="oversized",
                prompt_tokens=200,
                completion_tokens=0,
            ),
        )

    monkeypatch.setattr(
        "app.agent.tools.content_generation.generate_once",
        oversized_generation,
    )
    provider = _scripted(
        [
            {
                "kind": "tool",
                "tool_name": "get_project_snapshot",
                "arguments": {},
            },
            {
                "kind": "tool",
                "tool_name": "generate_content_draft",
                "arguments": {},
            },
            {"kind": "final", "message": "不应发出第三次决策请求"},
        ]
    )
    with session_factory() as session:
        result = run_agent(
            session,
            run.id,
            provider_override=provider,
            tool_registry=build_registry(),
        )
        assert result.run.status == "partial"
        assert result.run.error_code == "AGENT_TOKEN_BUDGET"
        # 预算计数覆盖外层决策和正文生成两类 provider 请求。
        assert result.run.provider_calls == 3
        assert len(provider.calls) == 2


def test_content_and_review_calls_are_attributed_to_tool_steps(
    client: TestClient, session_factory
) -> None:
    project_id = _create_project(client)
    node = _create_node(client, project_id, "旧正文。")
    run = _make_run(client, session_factory, project_id, node["id"])
    provider = _scripted(
        [
            {
                "kind": "tool",
                "tool_name": "generate_content_draft",
                "arguments": {},
            },
            {
                "kind": "tool",
                "tool_name": "review_content_draft",
                "arguments": {},
            },
            {"kind": "final", "message": "评审完成"},
        ]
    )
    with session_factory() as session:
        result = run_agent(
            session,
            run.id,
            provider_override=provider,
            tool_registry=build_registry(),
        )
        assert result.run.status == "completed", result.run.error_message
        generate_step = next(
            step
            for step in result.steps
            if step.tool_name == "generate_content_draft"
        )
        review_step = next(
            step
            for step in result.steps
            if step.tool_name == "review_content_draft"
        )
        calls = session.query(LLMCall).filter_by(run_id=run.id).all()
        content_call = next(
            call for call in calls if call.endpoint == "agent:generate:content"
        )
        review_call = next(
            call for call in calls if call.endpoint == "content:semantic"
        )
        assert content_call.step_id == generate_step.id
        assert review_call.step_id == review_step.id


def test_turn_idempotency_key_binds_full_target_payload(
    client: TestClient,
) -> None:
    project_id = _create_project(client)
    node = _create_node(client, project_id)
    conversation_id = _create_conversation(client, project_id)
    payload = {
        "goal": "续写第一章。",
        "node_id": node["id"],
        "idempotency_key": "same-turn-key",
    }
    first = client.post(
        f"/api/v1/projects/{project_id}/agent/conversations/{conversation_id}/turns",
        json=payload,
    )
    assert first.status_code == 202, first.text
    repeated = client.post(
        f"/api/v1/projects/{project_id}/agent/conversations/{conversation_id}/turns",
        json=payload,
    )
    assert repeated.status_code == 202, repeated.text
    assert repeated.json()["run_id"] == first.json()["run_id"]

    changed = client.post(
        f"/api/v1/projects/{project_id}/agent/conversations/{conversation_id}/turns",
        json={**payload, "goal": "改写为另一个完全不同的目标。"},
    )
    assert changed.status_code == 409, changed.text
    assert changed.json()["error"]["code"] == "IDEMPOTENCY_KEY_REUSED"


def test_proposal_apply_rejects_changed_generation_context(
    client: TestClient, session_factory
) -> None:
    project_id = _create_project(client)
    node = _create_node(client, project_id, "旧正文。")
    run = _make_run(client, session_factory, project_id, node["id"])
    provider = _scripted(
        [
            {
                "kind": "tool",
                "tool_name": "generate_content_draft",
                "arguments": {},
            },
            {
                "kind": "tool",
                "tool_name": "check_content_draft",
                "arguments": {},
            },
            {
                "kind": "tool",
                "tool_name": "create_content_proposal",
                "arguments": {"summary": "上下文校验"},
            },
            {"kind": "final", "message": "提案完成"},
        ]
    )
    with session_factory() as session:
        result = run_agent(
            session,
            run.id,
            provider_override=provider,
            tool_registry=build_registry(),
        )
        assert result.run.status == "completed", result.run.error_message
        proposal = result.proposals[0]
        assert proposal.context_fingerprint
        project = session.get(Project, project_id)
        project.title = "生成后修改的项目标题"
        session.commit()

    response = client.post(
        f"/api/v1/projects/{project_id}/agent/proposals/{proposal.id}:apply",
        json={"idempotency_key": "context-stale-apply"},
    )
    assert response.status_code == 409, response.text
    assert response.json()["error"]["code"] == "AGENT_PROPOSAL_STALE"
    with session_factory() as session:
        assert session.get(AgentProposal, proposal.id).status == "stale"


def test_recovery_leaves_fresh_running_run(client: TestClient, session_factory) -> None:
    """心跳还新鲜的 Run 属于另一个 worker，启动恢复不能标 partial。"""
    from app.models import utc_now_iso

    project_id = _create_project(client)
    node = _create_node(client, project_id)
    conversation_id = _create_conversation(client, project_id)
    with session_factory() as session:
        run = AgentRun(
            conversation_id=conversation_id,
            project_id=project_id,
            user_goal="另一个 worker 正在跑",
            target_node_id=node["id"],
            status="running",
            heartbeat_at=utc_now_iso(),
            prompt_version="v1",
            prompt_hash="0" * 64,
            model="test",
        )
        session.add(run)
        session.commit()
        run_id = run.id

    with session_factory() as session:
        recover_interrupted_runs(session)

    with session_factory() as session:
        assert session.get(AgentRun, run_id).status == "running"

