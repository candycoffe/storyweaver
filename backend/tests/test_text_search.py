"""3.7 作者全文搜索与安全替换（方案 §3.7）。

验收项逐条对应：

- 中文专名、标点和多命中正确；
- 取消（不调用 replace）不写库；
- 每项有 revision / hash / ledger 状态；
- 一键撤销通过共享保存服务创建新 revision；
- 默认只搜当前路径，`all` 才跨分支。
"""

from __future__ import annotations

from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.models import BatchReplaceItem, Node, NodeRevision, RevisionPin
from app.revisions import MAX_REVISIONS, pin_revision, record_revision
from app.services.ledger_sync import content_hash

PROJECTS_URL = "/api/v1/projects"
NODES_URL = "/api/v1/nodes"


def _project(client: TestClient, title: str = "搜索替换") -> str:
    response = client.post(PROJECTS_URL, json={"title": title})
    assert response.status_code == 201, response.text
    return response.json()["id"]


def _node(
    client: TestClient,
    project_id: str,
    *,
    title: str,
    content: str,
    parent_id: str | None = None,
) -> str:
    response = client.post(
        f"{PROJECTS_URL}/{project_id}/nodes",
        json={
            "title": title,
            "summary": "摘要",
            "core": "核心",
            "parent_id": parent_id,
            "content": content,
        },
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


def _select(client: TestClient, node_id: str) -> None:
    response = client.post(f"{NODES_URL}/{node_id}/select")
    assert response.status_code == 200, response.text


def _search(client: TestClient, project_id: str, **params: Any) -> dict[str, Any]:
    response = client.get(f"{PROJECTS_URL}/{project_id}/search", params=params)
    assert response.status_code == 200, response.text
    return response.json()


# --- 搜索 -----------------------------------------------------------------


def test_search_finds_chinese_terms_with_offsets(client: TestClient) -> None:
    project_id = _project(client)
    node_id = _node(
        client,
        project_id,
        title="第一章 铜铃",
        content="雨夜，铜铃响了一声。她抬头，铜铃又响了。",
    )
    _select(client, node_id)

    result = _search(client, project_id, q="铜铃")
    # 正文 2 处 + 标题 1 处；`total` 是"所有命中"，不只是正文。
    assert result["total"] == 3
    kinds = [hit["source_kind"] for hit in result["hits"]]
    assert kinds.count("current") == 2
    assert kinds.count("title") == 1
    for hit in result["hits"]:
        if hit["source_kind"] == "current":
            # 偏移必须能直接从正文里切出同一个词。
            content = "雨夜，铜铃响了一声。她抬头，铜铃又响了。"
            assert content[hit["start"] : hit["end"]] == "铜铃"


def test_search_handles_punctuation_and_overlap(client: TestClient) -> None:
    """标点与重叠词：搜「积木帆船」时「积木」「帆船」不应重复计数。"""
    project_id = _project(client)
    node_id = _node(
        client,
        project_id,
        title="第八章",
        content="积木帆船散了。他把积木帆船重新拼好。",
    )
    _select(client, node_id)

    result = _search(client, project_id, q="积木帆船", scope="path")
    current = [hit for hit in result["hits"] if hit["source_kind"] == "current"]
    # 两处「积木帆船」，不是四处（积木+帆船各两处）。
    assert len(current) == 2
    assert all(hit["matched"] == "积木帆船" for hit in current)


def test_search_defaults_to_active_path(client: TestClient) -> None:
    """默认只搜当前路径；另一条分支的内容不应出现（方案风险应对）。"""
    project_id = _project(client)
    root = _node(client, project_id, title="第一章", content="起点，铜铃在响。")
    left = _node(client, project_id, title="第二章 甲", content="支线甲，铜铃。", parent_id=root)
    right = _node(
        client, project_id, title="第二章 乙", content="支线乙，铜铃。", parent_id=root
    )
    _select(client, root)
    _select(client, right)

    path_result = _search(client, project_id, q="铜铃", scope="path")
    node_ids = {hit["node_id"] for hit in path_result["hits"]}
    assert left not in node_ids
    assert right in node_ids

    all_result = _search(client, project_id, q="铜铃", scope="all")
    all_ids = {hit["node_id"] for hit in all_result["hits"]}
    assert left in all_ids and right in all_ids


def test_search_truncates_and_reports_total(client: TestClient) -> None:
    project_id = _project(client)
    node_id = _node(
        client, project_id, title="第一章", content="铜铃" * 30
    )
    _select(client, node_id)

    result = _search(client, project_id, q="铜铃", limit=10)
    assert len([h for h in result["hits"] if h["source_kind"] == "current"]) == 10
    assert result["total"] == 30
    assert result["truncated"] is True


def test_search_includes_history_only_when_asked(
    client: TestClient, db_session: Session
) -> None:
    project_id = _project(client)
    node_id = _node(client, project_id, title="第一章", content="现在的正文没有那个词。")
    _select(client, node_id)
    # 造一条含「铜铃」的旧版本（旧版不会被当前正文命中）。
    db_session.add(
        NodeRevision(
            node_id=node_id, title="第一章", content="旧版里有铜铃。", seq=1
        )
    )
    db_session.commit()

    without = _search(client, project_id, q="铜铃", scope="path")
    assert without["total"] == 0

    with_history = _search(
        client, project_id, q="铜铃", scope="path", include_history=True
    )
    assert with_history["total"] == 1
    assert with_history["hits"][0]["source_kind"] == "revision"
    assert with_history["hits"][0]["revision_id"] is not None


# --- 预览 -----------------------------------------------------------------


def test_preview_is_read_only(client: TestClient, db_session: Session) -> None:
    project_id = _project(client)
    node_id = _node(client, project_id, title="第一章", content="铜铃响了两次：铜铃。")
    before_hash = content_hash("铜铃响了两次：铜铃。")

    response = client.post(
        f"{PROJECTS_URL}/{project_id}/search/preview",
        json={
            "find": "铜铃",
            "replace": "风铃",
            "node_ids": [node_id],
        },
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["total_hits"] == 2
    assert body["items"][0]["hits"] == 2
    assert body["items"][0]["content_after"] == "风铃响了两次：风铃。"

    node = db_session.get(Node, node_id)
    assert node is not None
    assert content_hash(node.content) == before_hash
    # 预览不写库：没有批次，也没有新版本。
    assert db_session.query(BatchReplaceItem).count() == 0


def test_preview_rejects_noop_and_empty_scope(client: TestClient) -> None:
    project_id = _project(client)
    node_id = _node(client, project_id, title="第一章", content="铜铃")

    same = client.post(
        f"{PROJECTS_URL}/{project_id}/search/preview",
        json={"find": "铜铃", "replace": "铜铃", "node_ids": [node_id]},
    )
    assert same.status_code == 422
    assert same.json()["error"]["code"] == "REPLACE_NOOP"

    empty = client.post(
        f"{PROJECTS_URL}/{project_id}/search/preview",
        json={"find": "铜铃", "replace": "风铃", "node_ids": []},
    )
    assert empty.status_code == 422
    assert empty.json()["error"]["code"] == "REPLACE_SCOPE_EMPTY"


# --- 应用 -----------------------------------------------------------------


def _preview(client: TestClient, project_id: str, find: str, replace: str, ids: list[str]):
    response = client.post(
        f"{PROJECTS_URL}/{project_id}/search/preview",
        json={"find": find, "replace": replace, "node_ids": ids},
    )
    assert response.status_code == 200, response.text
    return response.json()


def _apply(client: TestClient, project_id: str, find: str, replace: str, items: list[dict]):
    return client.post(
        f"{PROJECTS_URL}/{project_id}/search/replace",
        json={"find": find, "replace": replace, "items": items},
    )


def test_apply_writes_revisions_and_reports_each_item(
    client: TestClient, db_session: Session
) -> None:
    project_id = _project(client)
    first = _node(client, project_id, title="第一章", content="铜铃一响。铜铃。")
    second = _node(
        client, project_id, title="第二章", content="又是铜铃。", parent_id=first
    )
    _select(client, first)
    _select(client, second)

    preview = _preview(client, project_id, "铜铃", "风铃", [first, second])
    items = [
        {
            "node_id": item["node_id"],
            "before_hash": item["before_hash"],
            "expected_hits": item["hits"],
        }
        for item in preview["items"]
    ]
    response = _apply(client, project_id, "铜铃", "风铃", items)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["stopped_at"] is None
    assert all(item["status"] == "succeeded" for item in body["items"])
    assert [item["replaced"] for item in body["items"]] == [2, 1]
    # 每项都要有 revision、ledger 任务与 hash 记录。
    for item in body["items"]:
        assert item["revision_id"]
        assert item["ledger_job_id"]

    first_node = db_session.get(Node, first)
    assert first_node is not None and first_node.content == "风铃一响。风铃。"
    record = db_session.query(BatchReplaceItem).filter_by(node_id=first).one()
    assert record.before_hash == content_hash("铜铃一响。铜铃。")
    assert record.after_hash == content_hash("风铃一响。风铃。")
    assert record.replaced_count == 2


def test_apply_stops_on_stale_hash_and_reports_partial(
    client: TestClient, db_session: Session
) -> None:
    """预览后正文被改，必须停下并给部分成功报告（方案「冲突则停止后续」）。"""
    project_id = _project(client)
    first = _node(client, project_id, title="第一章", content="铜铃。")
    second = _node(client, project_id, title="第二章", content="铜铃。", parent_id=first)
    _select(client, first)
    _select(client, second)

    preview = _preview(client, project_id, "铜铃", "风铃", [first, second])
    items = [
        {
            "node_id": item["node_id"],
            "before_hash": item["before_hash"],
            "expected_hits": item["hits"],
        }
        for item in preview["items"]
    ]
    # 预览之后第二章被手改。
    patch = client.patch(
        f"{NODES_URL}/{second}", json={"content": "第二章被手改，含铜铃。"}
    )
    assert patch.status_code == 200, patch.text

    response = _apply(client, project_id, "铜铃", "风铃", items)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["stopped_at"] == second
    statuses = {item["node_id"]: item["status"] for item in body["items"]}
    assert statuses[first] == "succeeded"
    assert statuses[second] == "failed"
    failed = next(item for item in body["items"] if item["node_id"] == second)
    assert failed["error_code"] == "REPLACE_STALE"

    first_node = db_session.get(Node, first)
    assert first_node is not None and first_node.content == "风铃。"
    second_node = db_session.get(Node, second)
    assert second_node is not None and second_node.content == "第二章被手改，含铜铃。"


def test_apply_rejects_count_change(client: TestClient) -> None:
    """预览时 1 处、现在 2 处：说明正文在预览后被改，拒绝替换。"""
    project_id = _project(client)
    node_id = _node(client, project_id, title="第一章", content="铜铃。")
    _select(client, node_id)
    preview = _preview(client, project_id, "铜铃", "风铃", [node_id])
    item = preview["items"][0]

    client.patch(f"{NODES_URL}/{node_id}", json={"content": "铜铃。又一声铜铃。"})
    response = _apply(
        client,
        project_id,
        "铜铃",
        "风铃",
        [
            {
                "node_id": node_id,
                "before_hash": item["before_hash"],
                "expected_hits": item["hits"],
            }
        ],
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["items"][0]["status"] == "failed"
    assert body["items"][0]["error_code"] == "REPLACE_STALE"


def test_apply_skips_nodes_without_match(client: TestClient) -> None:
    project_id = _project(client)
    hit = _node(client, project_id, title="第一章", content="铜铃")
    miss = _node(client, project_id, title="第二章", content="没有那个词", parent_id=hit)
    _select(client, hit)
    _select(client, miss)

    preview = _preview(client, project_id, "铜铃", "风铃", [hit, miss])
    assert len(preview["items"]) == 1

    response = _apply(
        client,
        project_id,
        "铜铃",
        "风铃",
        [
            {
                "node_id": preview["items"][0]["node_id"],
                "before_hash": preview["items"][0]["before_hash"],
                "expected_hits": preview["items"][0]["hits"],
            }
        ],
    )
    assert response.status_code == 200, response.text
    assert response.json()["items"][0]["status"] == "succeeded"


# --- 撤销 -----------------------------------------------------------------


def test_revert_creates_new_revision_and_restores_text(
    client: TestClient, db_session: Session
) -> None:
    project_id = _project(client)
    node_id = _node(client, project_id, title="第一章", content="铜铃响了。")
    _select(client, node_id)
    original_hash = content_hash("铜铃响了。")

    preview = _preview(client, project_id, "铜铃", "风铃", [node_id])
    item = preview["items"][0]
    applied = _apply(
        client,
        project_id,
        "铜铃",
        "风铃",
        [
            {
                "node_id": node_id,
                "before_hash": item["before_hash"],
                "expected_hits": item["hits"],
            }
        ],
    ).json()
    batch_id = applied["batch_id"]

    response = client.post(
        f"{PROJECTS_URL}/{project_id}/search/batches/{batch_id}:revert"
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["reverted"] is True
    assert body["items"][0]["status"] == "succeeded"
    # 撤销也是"再写一次"：产生新 revision，不删历史。
    assert body["items"][0]["revision_id"]

    node = db_session.get(Node, node_id)
    assert node is not None
    assert content_hash(node.content) == original_hash
    record = db_session.query(BatchReplaceItem).filter_by(node_id=node_id).one()
    assert record.reverted_at is not None
    assert record.revert_revision_id


def test_revert_twice_is_noop(client: TestClient) -> None:
    project_id = _project(client)
    node_id = _node(client, project_id, title="第一章", content="铜铃。")
    _select(client, node_id)
    preview = _preview(client, project_id, "铜铃", "风铃", [node_id])
    item = preview["items"][0]
    batch_id = _apply(
        client,
        project_id,
        "铜铃",
        "风铃",
        [
            {
                "node_id": node_id,
                "before_hash": item["before_hash"],
                "expected_hits": item["hits"],
            }
        ],
    ).json()["batch_id"]

    url = f"{PROJECTS_URL}/{project_id}/search/batches/{batch_id}:revert"
    assert client.post(url).status_code == 200
    second = client.post(url)
    assert second.status_code == 200, second.text
    assert second.json()["items"][0]["status"] == "skipped"


def test_revert_stops_when_text_changed_after_replace(
    client: TestClient, db_session: Session
) -> None:
    """替换后作者又手改了这章：撤销会丢掉手改，必须拒绝。"""
    project_id = _project(client)
    node_id = _node(client, project_id, title="第一章", content="铜铃。")
    _select(client, node_id)
    preview = _preview(client, project_id, "铜铃", "风铃", [node_id])
    item = preview["items"][0]
    batch_id = _apply(
        client,
        project_id,
        "铜铃",
        "风铃",
        [
            {
                "node_id": node_id,
                "before_hash": item["before_hash"],
                "expected_hits": item["hits"],
            }
        ],
    ).json()["batch_id"]

    client.patch(f"{NODES_URL}/{node_id}", json={"content": "风铃。作者又改了一句。"})

    response = client.post(
        f"{PROJECTS_URL}/{project_id}/search/batches/{batch_id}:revert"
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["items"][0]["status"] == "failed"
    assert body["items"][0]["error_code"] == "REVERT_CONFLICT"

    node = db_session.get(Node, node_id)
    assert node is not None and node.content == "风铃。作者又改了一句。"


def test_list_batches_shows_recent(client: TestClient) -> None:
    project_id = _project(client)
    node_id = _node(client, project_id, title="第一章", content="铜铃。")
    _select(client, node_id)
    preview = _preview(client, project_id, "铜铃", "风铃", [node_id])
    item = preview["items"][0]
    _apply(
        client,
        project_id,
        "铜铃",
        "风铃",
        [
            {
                "node_id": node_id,
                "before_hash": item["before_hash"],
                "expected_hits": item["hits"],
            }
        ],
    )

    response = client.get(f"{PROJECTS_URL}/{project_id}/search/batches")
    assert response.status_code == 200, response.text
    batches = response.json()
    assert len(batches) == 1
    assert batches[0]["succeeded"] == 1
    assert batches[0]["items"][0]["replaced"] == 1


# --- 版本钉住（评审 B1 的另一半） -----------------------------------------


def test_pinned_revision_survives_trimming(db_session: Session) -> None:
    """被引用的版本不能被 MAX_REVISIONS 的滚动清理删掉。"""
    project = None
    from app.models import Project

    project = Project(title="钉住")
    db_session.add(project)
    db_session.flush()
    node = Node(
        project_id=project.id,
        title="第一章",
        summary="摘要",
        content="第一版",
        writing_mode="human",
        status="selected",
        source="human",
        order_index=0,
    )
    db_session.add(node)
    db_session.flush()

    # 连写 12 版，第 1 版钉住。
    pinned_id = None
    for index in range(12):
        node.content = f"第 {index + 1} 版"
        revision = None
        # 第一次不产生 revision（正文为空起点），从第二次开始记。
        revision = record_revision(db_session, node)
        if revision is not None and pinned_id is None:
            pinned_id = revision.id
            pin_revision(
                db_session,
                revision_id=revision.id,
                node_id=node.id,
                reason="proposal",
                ref_id="proposal-1",
            )
    db_session.commit()

    assert pinned_id is not None
    remaining = {
        row.id
        for row in db_session.query(NodeRevision)
        .filter_by(node_id=node.id)
        .all()
    }
    assert pinned_id in remaining
    # 未被钉住的仍然受上限约束。
    unpinned = db_session.query(RevisionPin).count()
    assert unpinned == 1
    assert len(remaining) <= MAX_REVISIONS + 1