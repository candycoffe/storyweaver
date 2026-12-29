"""API 测试共享夹具：临时 SQLite + 依赖覆盖。

测试必须在导入 app 之前把 provider 固定为 fake，避免开发者的 `.env`
里配置了真实 Key 时，测试套件误打真实 API。
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from pathlib import Path

os.environ["STORYWEAVER_LLM_PROVIDER"] = "fake"
os.environ["STORYWEAVER_LLM_MODEL"] = "fake-test"
os.environ["STORYWEAVER_DEEPSEEK_API_KEY"] = ""
os.environ["STORYWEAVER_MINIMAX_API_KEY"] = ""
# 后台任务在测试中同步执行，避免线程与临时库/测试生命周期竞态。
os.environ["STORYWEAVER_LEDGER_SYNC_INLINE"] = "true"
os.environ["STORYWEAVER_AGENT_INLINE"] = "true"
# C2 的后台摘要刷新默认开；测试里关掉——否则「正文一变就 stale」的断言
# 会被同一次保存触发的后台刷新翻成 active，测不到 stale 这个状态。
os.environ["STORYWEAVER_SUMMARY_REFRESH_ENABLED"] = "false"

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
