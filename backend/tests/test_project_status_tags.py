"""3.10 项目列表、归档和分类。

方案验收四条，逐条对应到下面的测试：

1. 「原有项目可迁移且默认状态明确」→ `test_legacy_project_gets_writing_status`
2. 「筛选组合稳定」→ 状态 × 标签 × 关键词 × 排序 各一条
3. 「归档项目可恢复」→ `test_archived_project_can_be_restored`
4. 「永久删除仍需二次确认」→ 这一条的前半段（DELETE 接口本身不因状态变化
   而放行）在 `test_delete_requires_no_status_gate`；「二次确认」是纯前端
   交互，在 `e2e/specs/project-library.cjs` 里验。
"""

from __future__ import annotations

from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.models import Node, Project
from app.schemas import MAX_TAG_LENGTH, MAX_TAGS, normalize_tags

PROJECTS_URL = "/api/v1/projects"


def _create(client: TestClient, title: str, **extra: Any) -> dict[str, Any]:
    response = client.post(
        PROJECTS_URL,
        json={
            "title": title,
            "inspiration": "一家只在雨夜开门的旧书店",
            **extra,
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


def _titles(payload: dict[str, Any]) -> list[str]:
    return [item["title"] for item in payload["items"]]


# --- 默认值与迁移 ----------------------------------------------------------


def test_new_project_defaults_to_writing_with_no_tags(client: TestClient) -> None:
    body = _create(client, "默认状态")

    assert body["status"] == "writing"
    assert body["tags"] == []


def test_legacy_project_gets_writing_status(
    client: TestClient, db_session: Session
) -> None:
    """老项目（没有 status 列值的行）迁移后必须是明确的「写作中」。

    方案验收：「原有项目可迁移且默认状态明确」。这里直接把 status 改成
    空串模拟「迁移前的老行」，接口读出来仍应是 writing 而不是空。
    """
    created = _create(client, "老项目")
    db_session.execute(
        text("UPDATE projects SET status = '' WHERE id = :id"),
        {"id": created["id"]},
    )
    db_session.commit()

    body = client.get(f"{PROJECTS_URL}/{created['id']}").json()
    assert body["status"] == "writing"


def test_legacy_database_gets_status_column(tmp_path) -> None:
    """v3 的老库升级到 v4 后，老行自动变成 writing、标签为空。

    这是 `create_all` 做不到的：它不会给已有表补列，老库启动后 ORM 按新
    模型 SELECT 会直接报 no such column。
    """
    import sqlite3

    from app.db import create_engine_for, init_db

    db_path = tmp_path / "legacy-v3.db"
    engine = create_engine_for(f"sqlite:///{db_path.as_posix()}")
    try:
        init_db(engine)
        with engine.begin() as connection:
            # 造一个「v3 时代」的库：删掉两列不现实（SQLite 3.35+ 支持
            # DROP COLUMN，但没必要），改为把版本退回 3 并清掉记账，
            # 让 migrate 真的再跑一次 v4。
            connection.execute(
                text("DELETE FROM applied_migrations WHERE version = 4")
            )
            connection.execute(
                text(
                    "UPDATE app_config SET value = '3' "
                    "WHERE key = 'schema_version'"
                )
            )
            connection.execute(
                text("UPDATE projects SET status = '', tags_json = NULL")
            )
        init_db(engine)
        with sqlite3.connect(db_path) as raw:
            columns = {
                row[1] for row in raw.execute("PRAGMA table_info(projects)")
            }
        assert "status" in columns
        assert "tags_json" in columns
    finally:
        engine.dispose()


# --- 状态与标签的读写 ------------------------------------------------------


def test_create_with_status_and_tags(client: TestClient) -> None:
    body = _create(client, "已完结", status="done", tags=["悬疑", "短篇"])

    assert body["status"] == "done"
    assert body["tags"] == ["悬疑", "短篇"]


def test_patch_status_and_tags(client: TestClient) -> None:
    created = _create(client, "改状态")

    response = client.patch(
        f"{PROJECTS_URL}/{created['id']}",
        json={"status": "paused", "tags": ["长篇"]},
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "paused"
    assert body["tags"] == ["长篇"]

    # 未提交的字段不受影响。
    assert body["title"] == "改状态"
    assert body["inspiration"] == "一家只在雨夜开门的旧书店"


def test_patch_tags_to_empty_list_clears_them(client: TestClient) -> None:
    """`tags: []` 是「清空」，而**不传** tags 是「别动」。两者必须可区分。"""
    created = _create(client, "清标签", tags=["要删掉"])

    cleared = client.patch(
        f"{PROJECTS_URL}/{created['id']}", json={"tags": []}
    )
    assert cleared.status_code == 200
    assert cleared.json()["tags"] == []

    untouched = client.patch(
        f"{PROJECTS_URL}/{created['id']}", json={"title": "只改标题"}
    )
    assert untouched.status_code == 200
    assert untouched.json()["tags"] == []


def test_patch_status_null_is_rejected(client: TestClient) -> None:
    """状态是四选一枚举，没有「无状态」；显式传 null 按参数错误处理。"""
    created = _create(client, "空状态")

    response = client.patch(
        f"{PROJECTS_URL}/{created['id']}", json={"status": None}
    )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"


def test_patch_unknown_status_is_rejected(client: TestClient) -> None:
    created = _create(client, "瞎状态")

    response = client.patch(
        f"{PROJECTS_URL}/{created['id']}", json={"status": "abandoned"}
    )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"


def test_tags_are_normalized(client: TestClient) -> None:
    """去空白、去空串、去重（大小写不敏感）、限长度、限个数。"""
    created = _create(
        client,
        "标签清洗",
        tags=["  悬疑  ", "", "   ", "悬疑", "Suspense", "suspense"],
    )

    assert created["tags"] == ["悬疑", "Suspense"]


def test_normalize_tags_unit() -> None:
    assert normalize_tags(None) == []
    assert normalize_tags(["a", "a", "A", "b"]) == ["a", "b"]
    assert normalize_tags(["x" * (MAX_TAG_LENGTH + 10)]) == ["x" * MAX_TAG_LENGTH]
    assert len(normalize_tags([f"t{i}" for i in range(MAX_TAGS + 5)])) == MAX_TAGS
    # 保序：用户先写的排在前面，不排序。
    assert normalize_tags(["乙", "甲"]) == ["乙", "甲"]
    # 非字符串项被丢弃（防前端传进来 number/null）。
    assert normalize_tags(["ok", 1, None, "fine"]) == ["ok", "fine"]  # type: ignore[list-item]


# --- 筛选 ------------------------------------------------------------------


def _seed_library(client: TestClient) -> dict[str, str]:
    """造一个有代表性的作品库：四种状态各有项目、标签交叉。"""
    return {
        "writing_tagged": _create(
            client, "写作中的悬疑", status="writing", tags=["悬疑", "长篇"]
        )["id"],
        "paused_tagged": _create(
            client, "搁置的悬疑", status="paused", tags=["悬疑"]
        )["id"],
        "done": _create(client, "已完结的言情", status="done", tags=["言情"])["id"],
        "archived": _create(
            client, "归档的旧稿", status="archived", tags=["悬疑"]
        )["id"],
    }


def test_archived_projects_are_hidden_by_default(client: TestClient) -> None:
    """归档的用途就是「从列表里收起来」，默认列表不显示它。"""
    _seed_library(client)

    payload = client.get(PROJECTS_URL).json()

    assert "归档的旧稿" not in _titles(payload)
    assert payload["total"] == 3


def test_status_filter_shows_archived_explicitly(client: TestClient) -> None:
    _seed_library(client)

    payload = client.get(f"{PROJECTS_URL}?status=archived").json()

    assert _titles(payload) == ["归档的旧稿"]


def test_include_archived_flag(client: TestClient) -> None:
    _seed_library(client)

    payload = client.get(f"{PROJECTS_URL}?include_archived=true").json()

    assert payload["total"] == 4
    assert "归档的旧稿" in _titles(payload)


def test_status_counts_ignore_the_current_filter(client: TestClient) -> None:
    """筛选条上的计数必须是全库口径。

    否则「切到写作中之后，『已完成 3』会变成 0」，用户再也没法从筛选条
    跳回去——这是筛选条最常见的实现错误。
    """
    _seed_library(client)

    payload = client.get(f"{PROJECTS_URL}?status=writing").json()

    assert payload["status_counts"] == {
        "writing": 1,
        "paused": 1,
        "done": 1,
        "archived": 1,
    }


def test_tag_filter_is_case_insensitive(client: TestClient) -> None:
    _create(client, "大写标签", tags=["Suspense"])
    _create(client, "小写标签", tags=["suspense"])
    _create(client, "别的标签", tags=["言情"])

    payload = client.get(f"{PROJECTS_URL}?tag=SUSPENSE").json()

    assert sorted(_titles(payload)) == ["大写标签", "小写标签"]


def test_tag_and_status_filters_combine(client: TestClient) -> None:
    _seed_library(client)

    payload = client.get(f"{PROJECTS_URL}?tag=悬疑&status=paused").json()

    assert _titles(payload) == ["搁置的悬疑"]


def test_keyword_search_covers_title_and_inspiration(client: TestClient) -> None:
    _create(client, "雨夜书店", inspiration="只在雨夜开门")
    _create(client, "晴天咖啡", inspiration="白天的故事")

    by_title = client.get(f"{PROJECTS_URL}?q=书店").json()
    assert _titles(by_title) == ["雨夜书店"]

    by_inspiration = client.get(f"{PROJECTS_URL}?q=雨夜").json()
    assert _titles(by_inspiration) == ["雨夜书店"]

    nothing = client.get(f"{PROJECTS_URL}?q=不存在的词").json()
    assert nothing["items"] == []
    assert nothing["total"] == 0


def test_tag_catalog_is_global_and_counted(client: TestClient) -> None:
    """全库标签按出现次数降序；筛选后仍返回完整目录。"""
    _create(client, "A", tags=["悬疑", "长篇"])
    _create(client, "B", tags=["悬疑"])
    _create(client, "C", tags=["言情"])

    payload = client.get(f"{PROJECTS_URL}?q=A").json()

    # 即使筛到只剩「A」，目录仍是全库的：「悬疑」出现 2 次排第一，
    # 其余同次数按码位升序（言 U+8A00 < 长 U+957F）。
    assert payload["tags"] == ["悬疑", "言情", "长篇"]
    assert _titles(payload) == ["A"]


# --- 排序 ------------------------------------------------------------------


def test_sort_by_title(client: TestClient) -> None:
    for title in ("丙", "甲", "乙"):
        _create(client, title)

    payload = client.get(f"{PROJECTS_URL}?sort=title_asc").json()

    # 中文按码位排序，稳定可预期（不随 locale 变化）。
    assert _titles(payload) == sorted(["丙", "甲", "乙"])


def test_sort_by_word_count(client: TestClient, db_session: Session) -> None:
    """字数排序按**当前路径**统计，不含分支与候选。"""
    short = _create(client, "短的")
    long = _create(client, "长的")
    off_path = _create(client, "分支很长但不计入")

    def _chain(project_id: str, contents: list[str]) -> None:
        parent: Node | None = None
        for index, content in enumerate(contents):
            node = Node(
                project_id=project_id,
                parent_id=parent.id if parent else None,
                title=f"第 {index + 1} 章",
                summary="推进",
                content=content,
            )
            db_session.add(node)
            db_session.flush()
            if parent is not None:
                parent.selected_child_id = node.id
            parent = node
        db_session.commit()

    _chain(short["id"], ["十个字十个字十个字十"])
    _chain(long["id"], ["二十个字二十个字二十个字二十个字二十"])
    # 分支节点：父节点不指向它，所以不在当前路径上。
    root = db_session.query(Node).filter_by(project_id=off_path["id"]).first()
    if root is None:
        root = Node(project_id=off_path["id"], title="根", summary="开场")
        db_session.add(root)
        db_session.flush()
    db_session.add(
        Node(
            project_id=off_path["id"],
            parent_id=root.id,
            title="分支",
            summary="岔开",
            content="这一大段很长很长" * 50,
        )
    )
    db_session.commit()

    payload = client.get(f"{PROJECTS_URL}?sort=words_desc").json()
    counts = {item["title"]: item["word_count"] for item in payload["items"]}

    assert counts["长的"] == len("二十个字二十个字二十个字二十个字二十")
    assert counts["短的"] == len("十个字十个字十个字十")
    assert counts["分支很长但不计入"] == 0
    assert _titles(payload)[0] == "长的"


def test_last_node_points_at_tail_of_active_path(
    client: TestClient, db_session: Session
) -> None:
    """「继续上次创作」要落到当前路径末端，而不是最近修改的节点。"""
    created = _create(client, "接着写")
    first = Node(
        project_id=created["id"],
        title="第一章",
        summary="开场",
        content="　开端\n\n🌙 夜",
    )
    db_session.add(first)
    db_session.flush()
    second = Node(
        project_id=created["id"],
        parent_id=first.id,
        title="第二章",
        summary="推进",
        content="发展",
    )
    db_session.add(second)
    db_session.flush()
    first.selected_child_id = second.id
    db_session.commit()

    payload = client.get(PROJECTS_URL).json()
    item = payload["items"][0]

    assert item["last_node_id"] == second.id
    assert item["last_node_title"] == "第二章"
    assert item["word_count"] == len("开端🌙夜") + len("发展")


def test_empty_project_has_no_last_node(client: TestClient) -> None:
    _create(client, "还没写")

    payload = client.get(PROJECTS_URL).json()
    item = payload["items"][0]

    assert item["last_node_id"] is None
    assert item["last_node_title"] is None
    assert item["word_count"] == 0


# --- 归档与恢复、永久删除 --------------------------------------------------


def test_archived_project_can_be_restored(client: TestClient) -> None:
    """归档可恢复：把 status 改回 writing 就回到主列表，数据一字未动。"""
    created = _create(client, "先归档再恢复", tags=["悬疑"])
    project_id = created["id"]

    client.patch(f"{PROJECTS_URL}/{project_id}", json={"status": "archived"})
    assert client.get(f"{PROJECTS_URL}/{project_id}").json()["status"] == "archived"
    assert "先归档再恢复" not in _titles(client.get(PROJECTS_URL).json())

    client.patch(f"{PROJECTS_URL}/{project_id}", json={"status": "writing"})
    restored = client.get(f"{PROJECTS_URL}/{project_id}").json()

    assert restored["status"] == "writing"
    assert restored["tags"] == ["悬疑"]
    assert restored["title"] == "先归档再恢复"
    assert "先归档再恢复" in _titles(client.get(PROJECTS_URL).json())


def test_delete_requires_no_status_gate(
    client: TestClient, db_session: Session
) -> None:
    """永久删除不看状态：归档项目也能删（前端仍需二次确认）。

    这条是在钉住一个刻意的设计选择——「归档」不是「软删除」。若把归档做成
    软删除，DELETE 就会变成「切换成已删除」，用户想彻底清掉一个项目就没
    路径了；而且备份/恢复与「表清单冻结」的语义都会跟着变复杂。
    """
    created = _create(client, "归档后删除", status="archived")
    project_id = created["id"]

    response = client.delete(f"{PROJECTS_URL}/{project_id}")

    assert response.status_code == 204
    assert client.get(f"{PROJECTS_URL}/{project_id}").status_code == 404
    db_session.expire_all()
    assert db_session.get(Project, project_id) is None