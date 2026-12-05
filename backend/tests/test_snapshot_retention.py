"""任务 5：快照摘录的 64 KiB 上限与 90 天保留窗口（方案 §4.6 / §9.2 / §9.3）。"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient

from app.llm.context_manifest import (
    EXCERPT_BLOCK_BYTES,
    EXCERPT_LIMIT_BYTES,
    ContextBlock,
    build_excerpts,
    build_manifest,
    encode_manifest,
)
from app.models import AgentContextSnapshot
from app.services import snapshot_retention


def _block(
    block_id: str,
    text: str,
    *,
    dropped: bool = False,
    reason: str = "included",
) -> ContextBlock:
    return ContextBlock(
        id=block_id,
        priority=0,
        label=block_id,
        text=text,
        source="nodes",
        source_type="node",
        source_id=f"src-{block_id}",
        dropped=dropped,
        reason=reason,
    )


def test_excerpt_limit_is_enforced_in_utf8_bytes() -> None:
    """方案写的是 64 KiB，不是 64K 字符；一个汉字 3 字节。"""
    # 30000 个汉字 = 90000 字节，明显超过 64 KiB。
    text = "字" * 30000
    blocks = [_block(f"b{index}", text) for index in range(3)]
    excerpts = build_excerpts(blocks)

    total_bytes = sum(len(value.encode("utf-8")) for value in excerpts["items"].values())
    assert total_bytes <= EXCERPT_LIMIT_BYTES
    assert excerpts["incomplete"] is True
    assert excerpts["truncated_blocks"] >= 1
    # 每块也不应独占整个额度，否则其余来源就没有副本可查。
    for value in excerpts["items"].values():
        assert len(value.encode("utf-8")) <= EXCERPT_BLOCK_BYTES


def test_excerpt_never_splits_a_multibyte_char() -> None:
    """按字节硬切会切出半个汉字，解出来是替换符。"""
    blocks = [_block("only", "汉" * 1000)]
    excerpts = build_excerpts(blocks, limit=1000, block_limit=1000)
    kept = excerpts["items"]["only"]
    # 1000 字节只能放下 333 个汉字（999 字节），第 334 个放不下就停。
    assert len(kept) == 333
    assert kept.encode("utf-8").decode("utf-8") == kept
    assert "\ufffd" not in kept


def test_excerpt_skips_dropped_blocks() -> None:
    """被排除或预算丢掉的块没进 prompt，存它的原文会让审计变模糊。"""
    blocks = [
        _block("current_node", "已注入的正文"),
        _block("adjacent_chapters", "被丢掉的正文", dropped=True, reason="dropped_by_budget"),
        _block("empty_block", ""),
    ]
    excerpts = build_excerpts(blocks)
    assert list(excerpts["items"]) == ["current_node"]
    assert excerpts["incomplete"] is False


def test_build_manifest_excerpt_budget_is_optional() -> None:
    """草稿清单默认不带摘录，避免正文被复制两份。"""
    blocks = [_block("current_node", "正文" * 10)]
    plain = build_manifest(blocks, "f" * 64)
    assert "excerpt" not in plain["blocks"][0]
    assert "excerpt_bytes" not in plain

    with_excerpt = build_manifest(blocks, "f" * 64, excerpt_bytes=1024)
    assert with_excerpt["blocks"][0]["excerpt"]
    assert with_excerpt["excerpt_incomplete"] is False
    assert with_excerpt["excerpt_limit"] == EXCERPT_LIMIT_BYTES


def _seed_run(session, *, project_id: str | None = None) -> tuple[str, str]:
    """建一个满足外键的最小项目 + Run，返回 (project_id, run_id)。

    快照表对 projects / agent_runs 都有外键，直接写 "project-1" 会被
    SQLite 的 foreign_keys=ON 拒绝——这也顺带验证了约束确实生效。
    """
    from app.models import AgentConversation, AgentRun, Project

    project = Project(id=project_id or "project-1", title="保留策略")
    session.add(project)
    session.flush()
    conversation = AgentConversation(project_id=project.id, title="保留策略")
    session.add(conversation)
    session.flush()
    run = AgentRun(
        conversation_id=conversation.id,
        project_id=project.id,
        user_goal="续写",
        status="queued",
        authorized_tools_json="[]",
        write_scope_json="{}",
        prompt_version="v1",
        prompt_hash="0" * 64,
        model="test",
    )
    session.add(run)
    session.flush()
    return project.id, run.id


def test_purge_expired_excerpts_keeps_manifest_hash(
    session_factory,
) -> None:
    """90 天后只清原文副本，manifest 的 hash 与 reason 必须原样保留。"""
    manifest_json = encode_manifest(
        [_block("current_node", "当时的正文")], "f" * 64
    )
    old = (datetime.now(timezone.utc) - timedelta(days=120)).replace(microsecond=0)
    old_iso = old.isoformat().replace("+00:00", "Z")

    with session_factory() as session:
        project_id, run_id = _seed_run(session)
        snapshot = AgentContextSnapshot(
            run_id=run_id,
            project_id=project_id,
            node_id=None,
            context_fingerprint="f" * 64,
            manifest_json=manifest_json,
            excerpt_json=json.dumps({"current_node": "当时的正文"}, ensure_ascii=False),
            excerpt_state="full",
            created_at=old_iso,
        )
        session.add(snapshot)
        session.commit()
        snapshot_id = snapshot.id

    with session_factory() as session:
        assert snapshot_retention.purge_expired_excerpts(session) == 1

    with session_factory() as session:
        row = session.get(AgentContextSnapshot, snapshot_id)
        assert row is not None
        assert row.excerpt_json is None
        assert row.excerpt_state == "purged"
        assert row.excerpt_purged_at
        # hash-only：清单本身一点没动。
        assert row.manifest_json == manifest_json
        manifest = json.loads(row.manifest_json)
        assert manifest["blocks"][0]["content_hash"]
        assert manifest["blocks"][0]["reason"] == "included"


def test_purge_is_idempotent(session_factory) -> None:
    old_iso = (
        datetime.now(timezone.utc) - timedelta(days=200)
    ).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    with session_factory() as session:
        project_id, run_id = _seed_run(session)
        session.add(
            AgentContextSnapshot(
                run_id=run_id,
                project_id=project_id,
                node_id=None,
                context_fingerprint="f" * 64,
                manifest_json=encode_manifest([], "f" * 64),
                excerpt_json=json.dumps({"a": "x"}),
                excerpt_state="full",
                created_at=old_iso,
            )
        )
        session.commit()

    with session_factory() as session:
        assert snapshot_retention.purge_expired_excerpts(session) == 1
    with session_factory() as session:
        first = session.query(AgentContextSnapshot).one().excerpt_purged_at
        # 重复执行不该再次计数，也不该刷新「第一次过期的时间」。
        assert snapshot_retention.purge_expired_excerpts(session) == 0
    with session_factory() as session:
        assert session.query(AgentContextSnapshot).one().excerpt_purged_at == first


def test_fresh_snapshot_is_not_purged(session_factory) -> None:
    with session_factory() as session:
        project_id, run_id = _seed_run(session)
        session.add(
            AgentContextSnapshot(
                run_id=run_id,
                project_id=project_id,
                node_id=None,
                context_fingerprint="f" * 64,
                manifest_json=encode_manifest([], "f" * 64),
                excerpt_json=json.dumps({"a": "x"}),
                excerpt_state="full",
            )
        )
        session.commit()

    with session_factory() as session:
        assert snapshot_retention.purge_expired_excerpts(session) == 0
    with session_factory() as session:
        row = session.query(AgentContextSnapshot).one()
        assert row.excerpt_state == "full"
        assert row.excerpt_json


def test_check_excerpt_budget_reports_over_limit(session_factory) -> None:
    with session_factory() as session:
        project_id, run_id = _seed_run(session)
        snapshot = AgentContextSnapshot(
            run_id=run_id,
            project_id=project_id,
            node_id=None,
            context_fingerprint="f" * 64,
            manifest_json=encode_manifest([], "f" * 64),
            excerpt_json=json.dumps({"a": "字" * 30000}),
            excerpt_state="full",
        )
        session.add(snapshot)
        session.commit()
        report = snapshot_retention.check_excerpt_budget(snapshot)
        assert report["over_limit"] is True
        assert report["bytes"] == 90000
        assert report["limit"] == EXCERPT_LIMIT_BYTES


def test_snapshot_api_exposes_excerpt_and_state(
    client: TestClient, session_factory
) -> None:
    """端到端：接口要能说明「有原文副本」与「原文已过保留窗口」。"""
    project_id = client.post("/api/v1/projects", json={"title": "摘录"}).json()["id"]
    node = client.post(
        f"/api/v1/projects/{project_id}/nodes",
        json={
            "title": "第一章",
            "summary": "摘要",
            "core": "核心",
            "content": "旧正文。",
            "writing_mode": "ai",
        },
    ).json()
    conversation_id = client.post(
        f"/api/v1/projects/{project_id}/agent/conversations",
        json={"title": "摘录"},
    ).json()["id"]

    from app.agent.base import ScriptedAgentProvider
    from app.agent.runtime import ALLOWED_TOOL_NAMES, run_agent
    from app.agent.tools import build_registry
    from app.models import AgentRun

    with session_factory() as session:
        run = AgentRun(
            conversation_id=conversation_id,
            project_id=project_id,
            user_goal="续写",
            target_node_id=node["id"],
            status="queued",
            authorized_tools_json=json.dumps(list(ALLOWED_TOOL_NAMES)),
            write_scope_json=json.dumps({"draft": True}),
            prompt_version="v1",
            prompt_hash="0" * 64,
            model="test",
        )
        session.add(run)
        session.commit()
        run_id = run.id

    provider = ScriptedAgentProvider(
        [
            {"kind": "tool", "tool_name": "generate_content_draft", "arguments": {}},
            {"kind": "final", "message": "完成"},
        ]
    )
    with session_factory() as session:
        run_agent(session, run_id, provider_override=provider, tool_registry=build_registry())

    body = client.get(
        f"/api/v1/projects/{project_id}/agent/runs/{run_id}/context"
    ).json()
    snapshot = body["items"][0]
    assert snapshot["excerpt_state"] == "full"
    assert snapshot["excerpt_bytes"] > 0
    assert snapshot["excerpt_purged_at"] is None
    # 摘录应挂回对应块，前端不必关心它单独存。
    with_excerpt = [block for block in snapshot["blocks"] if block.get("excerpt")]
    assert with_excerpt
    assert all(block["included"] for block in with_excerpt)

    # 手动把它标记为过期，接口应如实报告原文已清除。
    snapshot_id = snapshot["id"]
    with session_factory() as session:
        row = session.get(AgentContextSnapshot, snapshot_id)
        assert row is not None
        row.excerpt_json = None
        row.excerpt_state = "purged"
        row.excerpt_purged_at = "2026-01-01T00:00:00Z"
        session.commit()

    after = client.get(f"/api/v1/projects/{project_id}/agent/context/{snapshot_id}").json()
    assert after["excerpt_state"] == "purged"
    assert after["excerpt_purged_at"] == "2026-01-01T00:00:00Z"
    assert after["excerpt_bytes"] == 0
    assert all("excerpt" not in block for block in after["blocks"])