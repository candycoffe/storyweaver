"""§3.11 最后一块：导入的章节纳入台账。

三条边界：
1. 必须显式触发——导入本身仍不排同步，自动提取会烧掉几十次调用；
2. 幂等——同一份正文只提取一次（键 = import:节点:hash）；
3. 跳过要说原因：旁支、空正文、外来节点都不静默丢弃。
"""

from __future__ import annotations

from fastapi.testclient import TestClient
from sqlalchemy import select

from app.models import LedgerSyncJob, NarrativeFact

URL = "/api/v1/projects"
BODY = "雨从钟楼落下，他站在门口很久。" * 12


def _project(client: TestClient, title: str = "导入台账") -> tuple[str, str]:
    """建项目 + 根节点：导入要求已有根节点（不然没有「接到谁后面」）。"""
    response = client.post(URL, json={"title": title})
    assert response.status_code == 201, response.text
    project_id = response.json()["id"]
    root = client.post(
        f"{URL}/{project_id}/nodes",
        json={
            "title": "起点",
            "summary": "起点",
            "core": "起点",
            "content": "起点正文。" * 20,
        },
    )
    assert root.status_code == 201, root.text
    return project_id, root.json()["id"]


def _import(
    client: TestClient,
    project_id: str,
    chapters: list[tuple[str, str]],
    mode: str = "append",
):
    return client.post(
        f"{URL}/{project_id}/import:text:apply",
        json={
            "chapters": [
                {"title": title, "content": body} for title, body in chapters
            ],
            "mode": mode,
        },
    )


def _ledger_sync(client: TestClient, project_id: str, node_ids: list[str]):
    return client.post(
        f"{URL}/{project_id}/import:text:ledger", json={"node_ids": node_ids}
    )


def test_apply_does_not_queue_ledger_by_itself(client: TestClient) -> None:
    project_id, _root = _project(client)
    applied = _import(client, project_id, [("第一章", BODY)])
    assert applied.status_code == 201, applied.text
    assert applied.json()["ledger_sync_queued"] == 0
    assert applied.json()["revisions_created"] == 0


def test_queue_extracts_facts_inline(
    client: TestClient, session_factory
) -> None:
    project_id, _root = _project(client)
    applied = _import(
        client, project_id, [("第一章", BODY), ("第二章", BODY + "续")]
    )
    assert applied.status_code == 201, applied.text
    node_ids = applied.json()["node_ids"]

    response = _ledger_sync(client, project_id, node_ids)
    assert response.status_code == 202, response.text
    body = response.json()
    assert body["queued"] == 2
    assert body["calls"] == 2
    assert body["skipped"] == []

    # 内联模式下任务同步执行完；fake provider 每章给一条事实。
    with session_factory() as session:
        jobs = session.scalars(
            select(LedgerSyncJob).where(LedgerSyncJob.project_id == project_id)
        ).all()
        assert len(jobs) == 2
        assert all(job.status == "succeeded" for job in jobs), [
            (job.status, job.last_error_code) for job in jobs
        ]
        facts = session.scalars(
            select(NarrativeFact).where(NarrativeFact.project_id == project_id)
        ).all()
        # fake 提取对每章都给「主角 / latest_event」同一条谓词，按台账语义
        # 后一条会 supersede 前一条——所以这里只断言「台账里确实有东西」，
        # 两章各自成功的证据在 jobs 的状态上。
        assert len(facts) >= 1


def test_queue_is_idempotent_per_content(client: TestClient) -> None:
    project_id, _root = _project(client)
    applied = _import(client, project_id, [("第一章", BODY)])
    node_ids = applied.json()["node_ids"]

    first = _ledger_sync(client, project_id, node_ids)
    assert first.json()["queued"] == 1

    second = _ledger_sync(client, project_id, node_ids)
    assert second.status_code == 202
    assert second.json()["queued"] == 0
    reasons = [item["reason"] for item in second.json()["skipped"]]
    assert any("已经提取过" in reason for reason in reasons)


def test_queue_skips_empty_and_foreign_nodes(client: TestClient) -> None:
    project_id, root_id = _project(client)
    empty = client.post(
        f"{URL}/{project_id}/nodes",
        json={
            "title": "空章",
            "summary": "空",
            "core": "空",
            "content": "",
            "parent_id": root_id,
        },
    )
    assert empty.status_code == 201, empty.text

    other_project, _other_root = _project(client, "别的项目")
    foreign = client.post(
        f"{URL}/{other_project}/nodes",
        json={
            "title": "外来章",
            "summary": "外",
            "core": "外",
            "content": BODY,
            "parent_id": _other_root,
        },
    )
    assert foreign.status_code == 201, foreign.text

    response = _ledger_sync(
        client,
        project_id,
        [empty.json()["id"], foreign.json()["id"], "not-exist"],
    )
    assert response.status_code == 202, response.text
    body = response.json()
    assert body["queued"] == 0
    reasons = {item["node_id"]: item["reason"] for item in body["skipped"]}
    assert "正文为空" in reasons[empty.json()["id"]]
    assert "不属于本项目" in reasons[foreign.json()["id"]]
    assert "不属于本项目" in reasons["not-exist"]


def test_branch_import_is_skipped(client: TestClient) -> None:
    """旁支不在当前路径上：提取上下文按当前路径构造，先切过去再同步。"""
    project_id, _root = _project(client)
    applied = _import(client, project_id, [("旁支章", BODY)], mode="branch")
    assert applied.status_code == 201, applied.text

    response = _ledger_sync(client, project_id, applied.json()["node_ids"])
    assert response.status_code == 202
    body = response.json()
    assert body["queued"] == 0
    assert any("旁支" in item["reason"] for item in body["skipped"])


def test_queue_unknown_project_returns_404(client: TestClient) -> None:
    response = client.post(
        f"{URL}/not-exist/import:text:ledger", json={"node_ids": ["x"]}
    )
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "PROJECT_NOT_FOUND"
