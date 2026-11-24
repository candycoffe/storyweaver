"""API 测试共享夹具：临时 SQLite + 依赖覆盖。"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from app.db import create_engine_for, get_db, init_db
from app.main import app


@pytest.fixture()
def session_factory(tmp_path: Path) -> Iterator[sessionmaker]:
    """每个测试独立的临时数据库，避免污染 `backend/data/`。"""
    engine = create_engine_for(f"sqlite:///{(tmp_path / 'api-test.db').as_posix()}")
    init_db(engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    yield factory
    engine.dispose()


@pytest.fixture()
def client(session_factory: sessionmaker) -> Iterator[TestClient]:
    """把 `get_db` 指向临时库；不进入 lifespan，避免建默认库。"""

    def override_get_db() -> Iterator[Session]:
        with session_factory() as session:
            yield session

    app.dependency_overrides[get_db] = override_get_db
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.pop(get_db, None)


@pytest.fixture()
def db_session(session_factory: sessionmaker) -> Iterator[Session]:
    """验证落库结果用的独立会话。"""
    with session_factory() as session:
        yield session