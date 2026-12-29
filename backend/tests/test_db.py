"""第 1 轮：数据层——建表、约束、级联与初始化数据。"""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from datetime import datetime
from pathlib import Path

import pytest
from sqlalchemy import inspect, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from app.db import create_engine_for, init_db
from app.models import (
    AppConfig,
    LLMCall,
    Node,
    NodeRevision,
    Project,
    SettingItem,
    Shot,
    new_id,
    utc_now_iso,
)
from app.seed import DEFAULT_APP_CONFIG, seed_defaults

EXPECTED_TABLES = {
    "projects",
    "nodes",
    "node_revisions",
    "setting_items",
    "shots",
    "llm_calls",
    "app_config",
    # v0.2 叙事台账
    "narrative_facts",
    "character_relations",
    "narrative_events",
    "ledger_state_changes",
    # 12.12 台账同步任务
    "ledger_sync_jobs",
    # 多 worker 取消标记
    "ai_cancel_flags",
    # 多 worker AI 并发槽位
    "ai_slots",
    # 12.14 大纲
    "outline_items",
    # 3.3 节拍卡
    "beat_cards",
    # 3.2 灵感花园
    "inspiration_cards",
    # C2 章节摘要
    "node_summaries",
    # 12.15 后台分批拆镜
    "shot_plan_jobs",
    # Agent runtime
    "agent_conversations",
    "agent_messages",
    "agent_runs",
    "agent_run_steps",
    "agent_proposals",
    "agent_drafts",
    # C1：每次草稿生成的上下文快照（只追加）
    "agent_context_snapshots",
    # §9.3：有版本、幂等的迁移记账表
    "applied_migrations",
    # 3.7：批量替换批次与逐项结果
    "batch_replace_items",
    # 评审 B1：被引用的版本禁止滚动清理
    "revision_pins",
    # V2 多用户：账号与会话
    "users",
    "user_sessions",
}


@pytest.fixture()
def session(tmp_path: Path) -> Iterator[Session]:
    engine = create_engine_for(f"sqlite:///{(tmp_path / 'test.db').as_posix()}")
    init_db(engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    with factory() as db:
        yield db
    engine.dispose()


def _project(session: Session, title: str = "测试项目") -> Project:
    project = Project(title=title)
    session.add(project)
    session.commit()
    return project


def _node(session: Session, project: Project, **kwargs: object) -> Node:
    node = Node(
        project_id=project.id,
        title=str(kwargs.pop("title", "节点")),
        summary=str(kwargs.pop("summary", "一句话事件")),
        **kwargs,
    )
    session.add(node)
    session.commit()
    return node


def test_all_tables_created(session: Session) -> None:
    names = set(inspect(session.connection()).get_table_names())
    assert names == EXPECTED_TABLES


def test_sqlite_foreign_keys_enabled(session: Session) -> None:
    assert session.execute(text("PRAGMA foreign_keys")).scalar_one() == 1


def test_sqlite_wal_and_busy_timeout_enabled(session: Session) -> None:
    """方案 §4.6 / §9.3：后台任务与正文保存并发需要 WAL 与写等待。"""
    assert session.execute(text("PRAGMA journal_mode")).scalar_one() == "wal"
    assert session.execute(text("PRAGMA busy_timeout")).scalar_one() == 5000


def test_one_root_per_project(session: Session) -> None:
    project = _project(session)
    root = _node(session, project, title="根节点")

    session.add(Node(project_id=project.id, title="第二个根", summary="不允许"))
    with pytest.raises(IntegrityError):
        session.commit()
    session.rollback()

    session.add(Node(project_id=project.id, parent_id=root.id, title="子节点", summary="允许"))
    session.commit()

    roots = session.scalars(
        select(Node).where(Node.project_id == project.id, Node.parent_id.is_(None))
    ).all()
    assert [node.title for node in roots] == ["根节点"]


@pytest.mark.parametrize(
    ("field", "value"),
    [("writing_mode", "robot"), ("status", "done")],
)
def test_node_check_constraints(session: Session, field: str, value: str) -> None:
    project = _project(session)
    session.add(
        Node(project_id=project.id, title="节点", summary="事件", **{field: value})
    )
    with pytest.raises(IntegrityError):
        session.commit()
    session.rollback()


@pytest.mark.parametrize("item_type", ["character", "scene", "prop"])
def test_setting_item_accepts_valid_types(session: Session, item_type: str) -> None:
    project = _project(session)
    session.add(SettingItem(project_id=project.id, type=item_type, name="条目"))
    session.commit()


def test_setting_item_rejects_unknown_type(session: Session) -> None:
    project = _project(session)
    session.add(SettingItem(project_id=project.id, type="vehicle", name="条目"))
    with pytest.raises(IntegrityError):
        session.commit()
    session.rollback()


def test_shot_rejects_unknown_mode(session: Session) -> None:
    project = _project(session)
    session.add(Shot(project_id=project.id, order_index=1, mode="video"))
    with pytest.raises(IntegrityError):
        session.commit()
    session.rollback()


def test_defaults_applied(session: Session) -> None:
    project = _project(session)
    node = _node(session, project)
    shot = Shot(project_id=project.id, order_index=1)
    session.add(shot)
    session.commit()

    assert node.writing_mode == "ai"
    assert node.status == "candidate"
    assert node.is_ending == 0
    assert node.order_index == 0
    assert shot.mode == "prompt"
    assert node.created_at.endswith("Z")
    assert node.updated_at.endswith("Z")


def test_delete_project_cascades_and_nulls_llm_call(session: Session) -> None:
    project = _project(session)
    project_id = project.id
    node = _node(session, project)
    node_id = node.id
    session.add_all(
        [
            NodeRevision(node_id=node_id, title="旧标题", content="正文"),
            SettingItem(project_id=project_id, type="character", name="林默"),
            Shot(project_id=project_id, node_id=node_id, order_index=1),
            LLMCall(
                project_id=project_id,
                endpoint="/nodes/{id}/candidates:generate",
                model="mock",
                status="success",
            ),
        ]
    )
    session.commit()

    session.delete(project)
    session.commit()
    session.expire_all()

    assert session.get(Node, node_id) is None
    assert session.scalar(select(NodeRevision).where(NodeRevision.node_id == node_id)) is None
    assert session.scalar(select(SettingItem).where(SettingItem.project_id == project_id)) is None
    assert session.scalar(select(Shot).where(Shot.project_id == project_id)) is None
    call = session.scalars(select(LLMCall)).one()
    assert call.project_id is None


def test_delete_node_cascades_subtree_and_nulls_shot(session: Session) -> None:
    project = _project(session)
    project_id = project.id
    root = _node(session, project, title="根")
    child = _node(session, project, parent_id=root.id, title="子")
    grandchild = _node(session, project, parent_id=child.id, title="孙")
    root_id, child_id, grandchild_id = root.id, child.id, grandchild.id
    shot = Shot(project_id=project_id, node_id=child_id, order_index=1)
    session.add_all([NodeRevision(node_id=child_id, content="正文"), shot])
    session.commit()
    shot_id = shot.id

    session.delete(child)
    session.commit()
    session.expire_all()

    assert session.get(Node, root_id) is not None
    assert session.get(Node, child_id) is None
    assert session.get(Node, grandchild_id) is None
    assert session.scalar(select(NodeRevision).where(NodeRevision.node_id == child_id)) is None
    assert session.get(Shot, shot_id).node_id is None
    assert session.get(Shot, shot_id).project_id == project_id


def test_selected_child_set_null_when_child_deleted(session: Session) -> None:
    project = _project(session)
    root = _node(session, project, title="根")
    child = _node(session, project, parent_id=root.id, title="子")
    root_id, child_id = root.id, child.id

    root.selected_child_id = child_id
    session.commit()

    session.delete(child)
    session.commit()
    session.expire_all()

    assert session.get(Node, root_id).selected_child_id is None


def test_seed_defaults_is_idempotent_and_keeps_existing(session: Session) -> None:
    seed_defaults(session)
    seed_defaults(session)

    rows = {row.key: row.value for row in session.scalars(select(AppConfig)).all()}
    # schema_version 由迁移机制写入（§9.3），不属于 seed 的默认配置项；
    # 这里只看 seed 负责的键，避免两套写入路径互相污染断言。
    seeded = {key: value for key, value in rows.items() if key in DEFAULT_APP_CONFIG}
    assert seeded == DEFAULT_APP_CONFIG
    assert rows.get("schema_version") is not None

    config = session.get(AppConfig, "llm_provider")
    config.value = "deepseek"
    session.commit()

    seed_defaults(session)
    assert session.get(AppConfig, "llm_provider").value == "deepseek"


def test_new_id_is_uuid4() -> None:
    assert uuid.UUID(new_id()).version == 4


def test_utc_now_iso_format() -> None:
    value = utc_now_iso()
    assert value.endswith("Z")
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    assert parsed.tzinfo is not None


def test_init_db_adds_story_bible_meta_to_old_projects_table(
    tmp_path: Path,
) -> None:
    """旧 SQLite 库只有旧列时，init_db 必须补列且不破坏原表。"""
    engine = create_engine_for(f"sqlite:///{(tmp_path / 'old.db').as_posix()}")
    with engine.begin() as connection:
        connection.execute(
            text(
                "CREATE TABLE projects ("
                "id TEXT PRIMARY KEY, "
                "title TEXT NOT NULL, "
                "inspiration TEXT, "
                "theme TEXT, "
                "writing_style_json TEXT, "
                "visual_style_json TEXT, "
                "story_bible_json TEXT, "
                "active_node_id TEXT, "
                "created_at TEXT NOT NULL, "
                "updated_at TEXT NOT NULL)"
            )
        )

    init_db(engine)
    columns = {column["name"] for column in inspect(engine).get_columns("projects")}
    assert "story_bible_meta_json" in columns
    assert "generation_settings_json" in columns
    engine.dispose()


def test_init_db_adds_outline_item_to_old_nodes_table(tmp_path: Path) -> None:
    """12.14：旧库的 nodes 表没有 outline_item_id 时，init_db 补列、建索引，不破坏原数据。"""
    engine = create_engine_for(f"sqlite:///{(tmp_path / 'old-nodes.db').as_posix()}")
    with engine.begin() as connection:
        connection.execute(
            text(
                "CREATE TABLE projects ("
                "id TEXT PRIMARY KEY, title TEXT NOT NULL, inspiration TEXT, theme TEXT, "
                "writing_style_json TEXT, visual_style_json TEXT, story_bible_json TEXT, "
                "active_node_id TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL)"
            )
        )
        connection.execute(
            text(
                "CREATE TABLE nodes ("
                "id TEXT PRIMARY KEY, project_id TEXT NOT NULL, parent_id TEXT, "
                "selected_child_id TEXT, title TEXT NOT NULL, summary TEXT NOT NULL, "
                "core TEXT, content TEXT, writing_mode TEXT NOT NULL, status TEXT NOT NULL, "
                "created_at TEXT NOT NULL, updated_at TEXT NOT NULL)"
            )
        )
        connection.execute(
            text(
                "INSERT INTO projects (id, title, created_at, updated_at) "
                "VALUES ('p1', '旧项目', '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z')"
            )
        )
        connection.execute(
            text(
                "INSERT INTO nodes (id, project_id, title, summary, writing_mode, status, "
                "created_at, updated_at) VALUES "
                "('n1', 'p1', '旧节点', '旧摘要', 'ai', 'selected', "
                "'2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z')"
            )
        )

    init_db(engine)
    init_db(engine)  # 幂等：第二次不应报错。

    inspector = inspect(engine)
    columns = {column["name"] for column in inspector.get_columns("nodes")}
    assert "outline_item_id" in columns
    assert "outline_items" in set(inspector.get_table_names())
    index_names = {index["name"] for index in inspector.get_indexes("nodes")}
    assert "ix_nodes_outline_item" in index_names

    with engine.begin() as connection:
        row = connection.execute(
            text("SELECT title, outline_item_id FROM nodes WHERE id = 'n1'")
        ).one()
        assert tuple(row) == ("旧节点", None)

        # 外键在补列后同样生效：删除条目后节点自动变为未归属。
        connection.execute(
            text(
                "INSERT INTO outline_items (id, project_id, order_index, text, source, "
                "created_at, updated_at) VALUES "
                "('o1', 'p1', 0, '测试条目', 'human', '2026-01-01T00:00:00Z', "
                "'2026-01-01T00:00:00Z')"
            )
        )
        connection.execute(text("UPDATE nodes SET outline_item_id = 'o1' WHERE id = 'n1'"))
        connection.execute(text("DELETE FROM outline_items WHERE id = 'o1'"))
        value = connection.execute(
            text("SELECT outline_item_id FROM nodes WHERE id = 'n1'")
        ).scalar_one()
        assert value is None
    engine.dispose()


def test_init_db_adds_agent_attribution_to_legacy_llm_calls(tmp_path: Path) -> None:
    """旧库仅补 Agent 归因列；旧调用和 Agent 新表都可用的兼容契约。"""
    engine = create_engine_for(f"sqlite:///{(tmp_path / 'old-llm.db').as_posix()}")
    with engine.begin() as connection:
        connection.execute(
            text(
                "CREATE TABLE projects ("
                "id TEXT PRIMARY KEY, title TEXT NOT NULL, inspiration TEXT, theme TEXT, "
                "writing_style_json TEXT, visual_style_json TEXT, story_bible_json TEXT, "
                "active_node_id TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL)"
            )
        )
        connection.execute(
            text(
                "CREATE TABLE llm_calls ("
                "id TEXT PRIMARY KEY, project_id TEXT, endpoint TEXT NOT NULL, "
                "model TEXT NOT NULL, prompt_tokens INTEGER, completion_tokens INTEGER, "
                "cost_estimate REAL, latency_ms INTEGER, status TEXT NOT NULL, "
                "error_message TEXT, created_at TEXT NOT NULL)"
            )
        )
        connection.execute(
            text(
                "INSERT INTO llm_calls "
                "(id, endpoint, model, status, created_at) "
                "VALUES ('old-call', 'old', 'old-model', 'success', '2026-01-01T00:00:00Z')"
            )
        )

    init_db(engine)
    init_db(engine)
    inspector = inspect(engine)
    columns = {column["name"] for column in inspector.get_columns("llm_calls")}
    assert {"run_id", "step_id"}.issubset(columns)
    assert "agent_runs" in set(inspector.get_table_names())
    with engine.begin() as connection:
        row = connection.execute(
            text("SELECT id, run_id, step_id FROM llm_calls WHERE id = 'old-call'")
        ).one()
        assert tuple(row) == ("old-call", None, None)
    engine.dispose()
