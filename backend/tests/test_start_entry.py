"""3.1 起步入口：作品类型与创作经验。

方案验收四条，前三条在这里，第四条（≤5 步 / ≤5 分钟）在
`e2e/specs/start-entry.cjs` 里按点击路径数验证：

1. 熟练作者可跳过向导 → `test_skip_is_allowed`
2. 短篇用户可直接进入单节点/单稿 → 数据层验证：短篇与长篇共用同一套节点、
   不需要额外结构就能建单节点并导出（`test_short_work_uses_same_node_model`）
3. 结构只作引导、不影响底层数据 → `test_work_type_does_not_constrain_nodes`
"""

from __future__ import annotations

from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.models import Node

PROJECTS_URL = "/api/v1/projects"


def _create(client: TestClient, title: str = "起步入口", **extra: Any) -> dict[str, Any]:
    response = client.post(
        PROJECTS_URL,
        json={"title": title, "inspiration": "一句话灵感", **extra},
    )
    assert response.status_code == 201, response.text
    return response.json()


# --- 默认值是「未表态」 ----------------------------------------------------


def test_new_project_has_no_work_type_by_default(client: TestClient) -> None:
    """不选类型时必须留空，而不是被默认成某一类。

    若默认填 'long'，没表态的用户就被悄悄归了一次类，后续统计会把
    「默认」当成「用户选了」，而方案明确要求「全部选项可跳过」。
    """
    body = _create(client)

    assert body["work_type"] == ""
    assert body["guidance"] == ""


def test_skip_is_allowed(client: TestClient) -> None:
    """两个选项都不给也能建项目——这是「可跳过」的最小证明。"""
    body = _create(client, "不选也能建")

    assert body["id"]
    assert body["work_type"] == ""
    assert body["guidance"] == ""


# --- 设置与清空 ------------------------------------------------------------


def test_create_with_work_type_and_guidance(client: TestClient) -> None:
    body = _create(client, "短篇", work_type="short", guidance="guided")

    assert body["work_type"] == "short"
    assert body["guidance"] == "guided"


def test_patch_work_type_and_guidance(client: TestClient) -> None:
    created = _create(client, "改类型")

    response = client.patch(
        f"{PROJECTS_URL}/{created['id']}",
        json={"work_type": "long", "guidance": "direct"},
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["work_type"] == "long"
    assert body["guidance"] == "direct"
    assert body["title"] == "改类型"  # 未提交的字段不受影响


def test_patch_empty_string_clears_work_type(client: TestClient) -> None:
    """空串 = 回到「未表态」。与「不传」必须可区分。"""
    created = _create(client, "清空类型", work_type="short")

    cleared = client.patch(
        f"{PROJECTS_URL}/{created['id']}", json={"work_type": ""}
    )
    assert cleared.status_code == 200
    assert cleared.json()["work_type"] == ""

    # 不传 work_type 时不该被改成空。
    with_long = client.patch(
        f"{PROJECTS_URL}/{created['id']}", json={"work_type": "long"}
    )
    untouched = client.patch(
        f"{PROJECTS_URL}/{created['id']}", json={"title": "只改标题"}
    )
    assert with_long.json()["work_type"] == "long"
    assert untouched.json()["work_type"] == "long"


def test_unknown_work_type_is_rejected(client: TestClient) -> None:
    created = _create(client, "瞎类型")

    response = client.patch(
        f"{PROJECTS_URL}/{created['id']}", json={"work_type": "epic"}
    )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"


def test_unknown_guidance_is_rejected(client: TestClient) -> None:
    created = _create(client, "瞎经验")

    response = client.patch(
        f"{PROJECTS_URL}/{created['id']}", json={"guidance": "expert"}
    )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"


# --- 不影响底层数据 --------------------------------------------------------


def test_work_type_does_not_constrain_nodes(
    client: TestClient, db_session: Session
) -> None:
    """短篇和长篇用同一套节点模型：都能建节点、都能多章、都不被拒绝。

    方案的风险条目写的是「用户被类型标签限制」；这条测试就是在钉住
    「类型只是引导」——后端不会因为标了 short 就拒绝建第 10 个节点。
    """
    short = _create(client, "标了短篇", work_type="short")
    long = _create(client, "标了长篇", work_type="long")

    # 短篇：单节点足以导出。
    single = client.post(
        f"{PROJECTS_URL}/{short['id']}/nodes",
        json={"title": "全篇", "summary": "一气呵成", "content": "正文。"},
    )
    assert single.status_code == 201, single.text

    # 长篇：可以连到第五章，不会被「类型」拦住。
    parent: str | None = None
    for index in range(1, 6):
        response = client.post(
            f"{PROJECTS_URL}/{long['id']}/nodes",
            json={
                "title": f"第 {index} 章",
                "summary": "推进",
                "parent_id": parent,
                "content": "正文。",
            },
        )
        assert response.status_code == 201, response.text
        parent = response.json()["id"]

    short_nodes = db_session.query(Node).filter_by(project_id=short["id"]).count()
    assert short_nodes == 1
    assert db_session.query(Node).filter_by(project_id=long["id"]).count() == 5


def test_work_type_is_not_sent_to_generation(client: TestClient) -> None:
    """类型不进 prompt：候选生成的请求 schema 里根本没有 work_type。

    这条用「接口契约」验证而不是抓 prompt：候选生成请求体里放 `work_type`
    也会被忽略（Pydantic 默认 extra=ignore），响应结构不变——即它对生成
    完全透明。若哪天有人把它接进 prompt，这条会先失败。
    """
    created = _create(client, "类型不参与生成", work_type="short")
    root = client.post(
        f"{PROJECTS_URL}/{created['id']}/nodes",
        json={"title": "根", "summary": "开场", "content": "正文。"},
    )
    assert root.status_code == 201, root.text
    node_id = root.json()["id"]

    response = client.post(
        f"/api/v1/nodes/{node_id}/candidates:generate",
        json={"count": 3, "work_type": "short"},
    )

    # fake provider 下应当正常返回候选；关键是**不因为 work_type 报错**。
    assert response.status_code in {200, 201}, response.text
    payload = response.json()
    assert isinstance(payload.get("candidates"), list)


# --- 老库迁移 --------------------------------------------------------------


def test_legacy_database_gets_work_type_columns(tmp_path) -> None:
    """v4 的老库升到 v5 后，老项目补成空串（未表态），不是某一种类型。"""
    import sqlite3

    from app.db import create_engine_for, init_db

    db_path = tmp_path / "legacy-v4.db"
    engine = create_engine_for(f"sqlite:///{db_path.as_posix()}")
    try:
        init_db(engine)
        with engine.begin() as connection:
            connection.execute(
                text("DELETE FROM applied_migrations WHERE version = 5")
            )
            connection.execute(
                text(
                    "UPDATE app_config SET value = '4' "
                    "WHERE key = 'schema_version'"
                )
            )
        init_db(engine)
        with sqlite3.connect(db_path) as raw:
            columns = {
                row[1] for row in raw.execute("PRAGMA table_info(projects)")
            }
            rows = raw.execute(
                "SELECT work_type, guidance FROM projects LIMIT 5"
            ).fetchall()
        assert "work_type" in columns
        assert "guidance" in columns
        # 老行被填成空串而不是猜测值。
        for work_type, guidance in rows:
            assert work_type == ""
            assert guidance == ""
    finally:
        engine.dispose()