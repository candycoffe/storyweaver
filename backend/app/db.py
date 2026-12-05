"""数据库引擎、会话与初始化。"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

from sqlalchemy import create_engine, event, inspect, text
from sqlalchemy.engine import Engine, make_url
from sqlalchemy.orm import Session, sessionmaker

from app.config import get_settings
from app.models import Base


def _prepare_sqlite_path(url: str) -> None:
    """确保 SQLite 文件所在目录存在。"""
    database = make_url(url).database
    if database and database != ":memory:":
        Path(database).parent.mkdir(parents=True, exist_ok=True)


def create_engine_for(url: str) -> Engine:
    """按连接串创建引擎；SQLite 连接强制开启外键约束。"""
    is_sqlite = url.startswith("sqlite")
    if is_sqlite:
        _prepare_sqlite_path(url)

    connect_args: dict[str, Any] = {"check_same_thread": False} if is_sqlite else {}
    engine = create_engine(url, connect_args=connect_args)

    if is_sqlite:

        @event.listens_for(engine, "connect")
        def _set_foreign_keys(dbapi_connection: Any, _record: Any) -> None:
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys = ON")
            cursor.close()

    return engine


engine = create_engine_for(get_settings().database_url)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def init_db(bind: Engine | None = None) -> None:
    """建表（幂等），并给旧 SQLite 库补 W2 新列。"""
    target = bind or engine
    # Before creating new tables, inspect legacy tables so new SQLAlchemy
    # ForeignKeys such as llm_calls.run_id do not require an Agent table first.
    inspector = inspect(target)
    tables = set(inspector.get_table_names())
    Base.metadata.create_all(target)

    # create_all 不会给已存在的表加列；这里做一次最小的向前迁移。
    if target.dialect.name != "sqlite":
        return
    if not tables:
        return
    with target.begin() as connection:
        if "nodes" in tables:
            columns = {column["name"] for column in inspector.get_columns("nodes")}
            if "source" not in columns:
                connection.execute(
                    text("ALTER TABLE nodes ADD COLUMN source TEXT NOT NULL DEFAULT 'human'")
                )
            if "generation_batch" not in columns:
                connection.execute(
                    text("ALTER TABLE nodes ADD COLUMN generation_batch INTEGER")
                )
            if "is_placeholder" not in columns:
                connection.execute(
                    text(
                        "ALTER TABLE nodes ADD COLUMN is_placeholder INTEGER NOT NULL DEFAULT 0"
                    )
                )
            # 12.14：节点归属的大纲条目；create_all 已先建好 outline_items 表。
            if "outline_item_id" not in columns:
                connection.execute(
                    text(
                        "ALTER TABLE nodes ADD COLUMN outline_item_id TEXT "
                        "REFERENCES outline_items(id) ON DELETE SET NULL"
                    )
                )
            connection.execute(
                text(
                    "CREATE INDEX IF NOT EXISTS ix_nodes_outline_item "
                    "ON nodes (outline_item_id)"
                )
            )
        if "projects" in tables:
            project_columns = {
                column["name"] for column in inspector.get_columns("projects")
            }
            if "generation_settings_json" not in project_columns:
                connection.execute(
                    text("ALTER TABLE projects ADD COLUMN generation_settings_json TEXT")
                )
            if "story_bible_meta_json" not in project_columns:
                connection.execute(
                    text("ALTER TABLE projects ADD COLUMN story_bible_meta_json TEXT")
                )
            # 12.15：画幅与风格尾缀，写入每镜提示词第 1、2 块。
            if "aspect_ratio" not in project_columns:
                connection.execute(
                    text(
                        "ALTER TABLE projects ADD COLUMN aspect_ratio TEXT "
                        "NOT NULL DEFAULT '9:16'"
                    )
                )
            if "shots_style_suffix" not in project_columns:
                connection.execute(
                    text("ALTER TABLE projects ADD COLUMN shots_style_suffix TEXT")
                )
        if "ledger_sync_jobs" in tables:
            job_columns = {
                column["name"]
                for column in inspector.get_columns("ledger_sync_jobs")
            }
            if "patch_hash" not in job_columns:
                connection.execute(
                    text("ALTER TABLE ledger_sync_jobs ADD COLUMN patch_hash TEXT")
                )
            if "started_at" not in job_columns:
                connection.execute(
                    text("ALTER TABLE ledger_sync_jobs ADD COLUMN started_at TEXT")
                )
            if "heartbeat_at" not in job_columns:
                connection.execute(
                    text("ALTER TABLE ledger_sync_jobs ADD COLUMN heartbeat_at TEXT")
                )
        if "setting_items" in tables:
            setting_columns = {
                column["name"]
                for column in inspector.get_columns("setting_items")
            }
            # 12.15：连戏锁词表，跨镜一致性靠锁定词原样粘贴。
            if "lock_words_json" not in setting_columns:
                connection.execute(
                    text("ALTER TABLE setting_items ADD COLUMN lock_words_json TEXT")
                )
        if "shots" in tables:
            shot_columns = {
                column["name"] for column in inspector.get_columns("shots")
            }
            # 12.15：分镜结构化字段（场次/节拍/运镜/焦段/起止状态/装配块/门禁/锁定）。
            for name, ddl in (
                ("scene_no", "INTEGER"),
                ("beat", "TEXT"),
                ("camera_motion", "TEXT"),
                ("focal_length", "TEXT"),
                ("start_state", "TEXT"),
                ("end_state", "TEXT"),
                ("prompt_blocks_json", "TEXT"),
                ("checks_json", "TEXT"),
                ("reference_bindings_json", "TEXT"),
                ("approved_at", "TEXT"),
            ):
                if name not in shot_columns:
                    connection.execute(
                        text(f"ALTER TABLE shots ADD COLUMN {name} {ddl}")
                    )
        # Agent 归因列：create_all 已建好新表；旧库的 llm_calls 仅补列。
        if "llm_calls" in tables:
            call_columns = {
                column["name"] for column in inspector.get_columns("llm_calls")
            }
            for name, ddl in (
                ("run_id", "TEXT"),
                ("step_id", "TEXT"),
            ):
                if name not in call_columns:
                    connection.execute(
                        text(f"ALTER TABLE llm_calls ADD COLUMN {name} {ddl}")
                    )
            # 兼容旧库的 Agent 表：create_all 不会给已存在的表补列。
        if "node_revisions" in tables:
            revision_columns = {
                column["name"]
                for column in inspector.get_columns("node_revisions")
            }
            # S1：版本写入序号。旧数据的 seq 保持 0，排序回退到 created_at。
            if "seq" not in revision_columns:
                connection.execute(
                    text(
                        "ALTER TABLE node_revisions ADD COLUMN seq INTEGER "
                        "NOT NULL DEFAULT 0"
                    )
                )


def get_db() -> Iterator[Session]:
    """FastAPI 依赖：请求级会话。"""
    with SessionLocal() as session:
        yield session


def session_factory_for(session: Session) -> sessionmaker:
    """用请求会话的引擎创建独立 session 工厂。

    台账提取的 `llm_calls` 与后台任务必须独立提交：既不随业务事务回滚，
    也不能把业务 session 未提交的改动提前 commit。
    """
    return sessionmaker(
        bind=session.get_bind(),
        autoflush=False,
        expire_on_commit=False,
    )
