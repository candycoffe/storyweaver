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
    # 12.12 台账同步任务
    "ledger_sync_jobs",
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
    assert rows == DEFAULT_APP_CONFIG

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