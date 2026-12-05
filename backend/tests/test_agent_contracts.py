"""Agent API 契约与共享正文保存事务边界。"""

from __future__ import annotations

import json
from typing import Any

from fastapi.testclient import TestClient

from app.models import (
    AgentConversation,
    AgentMessage,
    AgentProposal,
    AgentRun,
    AgentRunStep,
    LedgerSyncJob,
    Node,
    NodeRevision,
)
from app.services import content_save
from app.services.agent_save import ProposalApplication, apply_content_proposal


def _project_and_node(
    client: TestClient, *, content: str = "初始正文。"
) -> tuple[str, dict[str, Any]]:
    project = client.post("/api/v1/projects", json={"title": "契约测试"})
    assert project.status_code == 201, project.text
    project_id = project.json()["id"]
    node = client.post(
        f"/api/v1/projects/{project_id}/nodes",
        json={
            "title": "第一章",
            "summary": "开端",
            "core": "人物进入现场",
            "content": content,
            "writing_mode": "ai",
        },
    )
    assert node.status_code == 201, node.text
    return project_id, node.json()


def _conversation(client: TestClient, project_id: str) -> str:
    response = client.post(
        f"/api/v1/projects/{project_id}/agent/conversations",
        json={"title": "持久对话"},
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


def _proposal(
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
            user_goal="生成正文提案",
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
            summary="正文提案",
            idempotency_key=key,
        )
        session.add(proposal)
        session.commit()
        return run.id, proposal.id


def test_conversation_detail_returns_ordered_messages_and_runs(
    client: TestClient, session_factory
) -> None:
    project_id, node = _project_and_node(client)
    conversation_id = _conversation(client, project_id)
    with session_factory() as session:
        run = AgentRun(
            conversation_id=conversation_id,
            project_id=project_id,
            user_goal="读取历史",
            target_node_id=node["id"],
            status="completed",
            prompt_version="v1",
            prompt_hash="0" * 64,
            model="test",
        )
        session.add(run)
        session.flush()
        session.add_all(
            [
                AgentMessage(
                    conversation_id=conversation_id,
                    run_id=run.id,
                    sequence=1,
                    role="user",
                    provider_message_json='{"role":"user","content":"写第一章"}',
                ),
                AgentMessage(
                    conversation_id=conversation_id,
                    run_id=run.id,
                    sequence=2,
                    role="assistant",
                    provider_message_json=(
                        '{"role":"assistant","content":"{\\"kind\\":\\"final\\"}"}'
                    ),
                ),
                AgentRunStep(
                    run_id=run.id,
                    sequence=1,
                    kind="assistant_decision",
                    status="success",
                    result_summary="完成",
                ),
            ]
        )
        session.commit()
        run_id = run.id

    response = client.get(
        f"/api/v1/projects/{project_id}/agent/conversations/{conversation_id}"
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["conversation"]["id"] == conversation_id
    assert [item["role"] for item in body["messages"]] == ["user", "assistant"]
    assert body["messages"][0]["payload"]["content"] == "写第一章"
    assert body["messages"][1]["run_id"] == run_id
    assert [item["id"] for item in body["runs"]] == [run_id]
    assert body["runs"][0]["steps"][0]["summary"] == "完成"


def test_node_patch_and_agent_apply_share_content_save(
    client: TestClient, session_factory, monkeypatch
) -> None:
    project_id, node = _project_and_node(client)
    conversation_id = _conversation(client, project_id)
    _, proposal_id = _proposal(
        session_factory,
        project_id,
        node,
        conversation_id,
        content="Agent 新正文。",
        key="shared-save",
    )
    commands: list[content_save.ContentSaveCommand] = []
    original = content_save.save_content

    def spy(session, command):
        commands.append(command)
        return original(session, command)

    monkeypatch.setattr(content_save, "save_content", spy)

    node_patch = client.patch(
        f"/api/v1/nodes/{node['id']}",
        json={"summary": "作者更新摘要"},
    )
    assert node_patch.status_code == 200, node_patch.text
    applied = client.post(
        f"/api/v1/projects/{project_id}/agent/proposals/{proposal_id}:apply",
        json={"idempotency_key": "apply-shared"},
    )
    assert applied.status_code == 200, applied.text
    assert len(commands) == 2
    assert commands[0].commit is True
    assert commands[1].commit is False
    assert commands[1].base_content_hash == node["content_hash"]


def test_agent_content_save_rolls_back_with_caller_transaction(
    client: TestClient, session_factory
) -> None:
    project_id, node = _project_and_node(client)
    conversation_id = _conversation(client, project_id)
    _, proposal_id = _proposal(
        session_factory,
        project_id,
        node,
        conversation_id,
        content="不应提交的正文。",
        key="rollback-save",
    )
    with session_factory() as session:
        proposal = session.get(AgentProposal, proposal_id)
        assert proposal is not None
        updated, duplicate = apply_content_proposal(
            session,
            ProposalApplication(
                project_id=project_id,
                node_id=node["id"],
                content="不应提交的正文。",
                base_content_hash=proposal.base_content_hash,
                idempotency_key="rollback-apply",
            ),
        )
        assert updated.content == "不应提交的正文。"
        assert duplicate is False
        assert session.query(NodeRevision).filter_by(node_id=node["id"]).count() == 1
        assert (
            session.query(LedgerSyncJob)
            .filter_by(node_id=node["id"], idempotency_key="rollback-apply")
            .count()
            == 1
        )
        session.rollback()

    with session_factory() as session:
        assert session.get(Node, node["id"]).content == "初始正文。"
        assert session.query(NodeRevision).filter_by(node_id=node["id"]).count() == 0
        assert (
            session.query(LedgerSyncJob)
            .filter_by(node_id=node["id"], idempotency_key="rollback-apply")
            .count()
            == 0
        )
