"""C2 后台部分：正文保存后刷新已有摘要、按项目每日限流。

与方案的已知偏差（写在文档里）：
1. 没有「停止编辑 5 分钟」的延迟，保存后立刻排队——本地保存频率低，等 5
   分钟只会让摘要更旧；
2. 只刷新已有摘要，不自动首建——一本次数不可控，首建仍由作者点一次。
"""

from __future__ import annotations

from types import SimpleNamespace

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import AppConfig, Node, NodeSummary
from app.services import content_save, ledger_sync, summaries
from app.services.ledger_sync import content_hash

LONG = "雨从钟楼落下。" * 60


def _project_and_node(client, body: str = LONG) -> tuple[str, str]:
    project = client.post("/api/v1/projects", json={"title": "摘要刷新"}).json()
    node = client.post(
        f"/api/v1/projects/{project['id']}/nodes",
        json={
            "title": "第一章",
            "summary": "开端",
            "core": "推进",
            "content": body,
        },
    ).json()
    return project["id"], node["id"]


def _generate(client, node_id: str) -> None:
    response = client.post(f"/api/v1/nodes/{node_id}/summary")
    assert response.status_code == 200, response.text


def _latest(session: Session, node_id: str) -> NodeSummary | None:
    return summaries.latest_summary(session, node_id)


def test_refresh_never_creates_a_first_summary(client, session_factory) -> None:
    """没有摘要说明作者还没点过，后台不该替他花钱。"""
    _, node_id = _project_and_node(client)
    summaries._refresh_once(node_id, session_factory)
    with session_factory() as session:
        assert _latest(session, node_id) is None


def test_refresh_regenerates_stale_summary(client, session_factory) -> None:
    _, node_id = _project_and_node(client)
    _generate(client, node_id)
    with session_factory() as session:
        first = _latest(session, node_id)
        assert first is not None and first.status == "active"

    new_body = "雨停了，钟楼上的水痕还在。" * 40
    patched = client.patch(f"/api/v1/nodes/{node_id}", json={"content": new_body})
    assert patched.status_code == 200, patched.text
    with session_factory() as session:
        after_save = _latest(session, node_id)
        assert after_save is not None and after_save.status == "stale"

    summaries._refresh_once(node_id, session_factory)
    with session_factory() as session:
        refreshed = _latest(session, node_id)
        assert refreshed is not None
        assert refreshed.status == "active"
        assert refreshed.source_hash == content_hash(new_body)
        assert refreshed.id != first.id


def test_refresh_skips_when_summary_is_fresh(client, session_factory) -> None:
    _, node_id = _project_and_node(client)
    _generate(client, node_id)
    with session_factory() as session:
        before = _latest(session, node_id)
        count_before = len(session.scalars(select(NodeSummary)).all())
    summaries._refresh_once(node_id, session_factory)
    with session_factory() as session:
        after = _latest(session, node_id)
        count_after = len(session.scalars(select(NodeSummary)).all())
    assert after is not None and before is not None and after.id == before.id
    assert count_after == count_before


def test_daily_quota_blocks_refresh(client, session_factory) -> None:
    project_id, node_id = _project_and_node(client)
    _generate(client, node_id)
    patched = client.patch(
        f"/api/v1/nodes/{node_id}", json={"content": "另一版正文。" * 60}
    )
    assert patched.status_code == 200, patched.text

    with session_factory() as session:
        session.add(
            AppConfig(
                key=summaries.quota_key(project_id),
                value=str(summaries.DAILY_LIMIT_PER_PROJECT),
            )
        )
        session.commit()
        stale = _latest(session, node_id)
        assert stale is not None and stale.status == "stale"

    summaries._refresh_once(node_id, session_factory)
    with session_factory() as session:
        still = _latest(session, node_id)
        assert still is not None and still.status == "stale"


def test_refresh_consumes_one_quota_unit(client, session_factory) -> None:
    project_id, node_id = _project_and_node(client)
    _generate(client, node_id)
    client.patch(f"/api/v1/nodes/{node_id}", json={"content": "又一版正文。" * 60})
    with session_factory() as session:
        assert summaries.remaining_quota(session, project_id) == 10
    summaries._refresh_once(node_id, session_factory)
    with session_factory() as session:
        assert summaries.remaining_quota(session, project_id) == 9


def test_save_schedules_refresh_only_when_enabled(
    client, session_factory, monkeypatch
) -> None:
    _, node_id = _project_and_node(client)
    _generate(client, node_id)

    calls: list[str] = []
    monkeypatch.setattr(
        summaries, "schedule_refresh", lambda node, factory: calls.append(node)
    )
    monkeypatch.setattr(
        content_save,
        "get_settings",
        lambda: SimpleNamespace(summary_refresh_enabled=True),
    )
    patched = client.patch(
        f"/api/v1/nodes/{node_id}", json={"content": "第三版正文。" * 60}
    )
    assert patched.status_code == 200, patched.text
    assert calls == [node_id]

    calls.clear()
    monkeypatch.setattr(
        content_save,
        "get_settings",
        lambda: SimpleNamespace(summary_refresh_enabled=False),
    )
    client.patch(f"/api/v1/nodes/{node_id}", json={"content": "第四版正文。" * 60})
    assert calls == []


def test_save_does_not_schedule_without_summary(
    client, session_factory, monkeypatch
) -> None:
    """没有摘要的章节保存时不该排队：首建仍然由作者点。"""
    _, node_id = _project_and_node(client)
    calls: list[str] = []
    monkeypatch.setattr(
        summaries, "schedule_refresh", lambda node, factory: calls.append(node)
    )
    monkeypatch.setattr(
        content_save,
        "get_settings",
        lambda: SimpleNamespace(summary_refresh_enabled=True),
    )
    patched = client.patch(
        f"/api/v1/nodes/{node_id}", json={"content": "第五版正文。" * 60}
    )
    assert patched.status_code == 200, patched.text
    assert calls == []


def test_inline_schedule_runs_worker(client, session_factory) -> None:
    """内联模式下 schedule_refresh 同步执行，测试与本地才能确定地看到结果。"""
    _, node_id = _project_and_node(client)
    _generate(client, node_id)
    client.patch(f"/api/v1/nodes/{node_id}", json={"content": "第六版正文。" * 60})
    summaries.schedule_refresh(node_id, session_factory)
    with session_factory() as session:
        row = _latest(session, node_id)
        assert row is not None and row.status == "active"
