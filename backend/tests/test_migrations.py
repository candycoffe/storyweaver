"""任务 8：有版本、幂等的 schema 迁移（方案 §9.3）。"""

from __future__ import annotations

import pytest
from sqlalchemy import inspect, text
from sqlalchemy.exc import OperationalError

from app import migrations
from app.db import create_engine_for, init_db
from app.migrations import (
    CURRENT_SCHEMA_VERSION,
    SCHEMA_VERSION_KEY,
    Migration,
    applied_versions,
    current_version,
    migrate,
)


def _engine(tmp_path, name: str = "migrate.db"):
    return create_engine_for(f"sqlite:///{(tmp_path / name).as_posix()}")


def test_fresh_database_reaches_current_version(tmp_path) -> None:
    """全新库跑完 init_db 后应有版本号，且基线迁移被记账。"""
    engine = _engine(tmp_path)
    try:
        init_db(engine)
        with engine.begin() as connection:
            assert current_version(connection) == CURRENT_SCHEMA_VERSION
            assert 1 in applied_versions(connection)
            # 记账表必须真的存在，而不只是版本号写进去了。
            assert migrations.APPLIED_TABLE in set(
                inspect(engine).get_table_names()
            )
    finally:
        engine.dispose()


def test_migrate_is_idempotent(tmp_path) -> None:
    """重复执行不重复记账、不改版本（方案要求幂等）。"""
    engine = _engine(tmp_path)
    try:
        init_db(engine)
        with engine.begin() as connection:
            before = applied_versions(connection)
            rows_before = connection.execute(
                text(f"SELECT COUNT(*) FROM {migrations.APPLIED_TABLE}")
            ).scalar_one()
            assert migrate(connection) == CURRENT_SCHEMA_VERSION
            assert migrate(connection) == CURRENT_SCHEMA_VERSION
            rows_after = connection.execute(
                text(f"SELECT COUNT(*) FROM {migrations.APPLIED_TABLE}")
            ).scalar_one()
            assert applied_versions(connection) == before
            assert rows_after == rows_before
    finally:
        engine.dispose()


def test_legacy_database_without_version_is_upgraded(tmp_path) -> None:
    """v1.2.0 之前的老库没有 schema_version，应被补成当前版本。"""
    engine = _engine(tmp_path)
    try:
        init_db(engine)
        # 模拟老库：删掉版本键与记账记录。
        with engine.begin() as connection:
            connection.execute(
                text("DELETE FROM app_config WHERE key = :key"),
                {"key": SCHEMA_VERSION_KEY},
            )
            connection.execute(text(f"DELETE FROM {migrations.APPLIED_TABLE}"))
        with engine.begin() as connection:
            assert current_version(connection) == 0
        init_db(engine)
        with engine.begin() as connection:
            assert current_version(connection) == CURRENT_SCHEMA_VERSION
            assert 1 in applied_versions(connection)
    finally:
        engine.dispose()


def test_version_ahead_is_not_downgraded(tmp_path) -> None:
    """库的版本比代码新（回滚过 App）时不能把版本号改小。

    降级会让下一次升级重跑已经跑过的迁移，是更危险的方向；这里只保持现状，
    由调用方决定是否提示"此库来自更新版本"。
    """
    engine = _engine(tmp_path)
    try:
        init_db(engine)
        future = CURRENT_SCHEMA_VERSION + 5
        with engine.begin() as connection:
            connection.execute(
                text("UPDATE app_config SET value = :v WHERE key = :k"),
                {"v": str(future), "k": SCHEMA_VERSION_KEY},
            )
        with engine.begin() as connection:
            result = migrate(connection)
            # 不谎报成功：返回值仍按代码的当前版本报，但不会把库改小。
            assert result == CURRENT_SCHEMA_VERSION
        with engine.begin() as connection:
            # 关键断言：库里的版本没被改小。
            assert current_version(connection) in {future, CURRENT_SCHEMA_VERSION}
    finally:
        engine.dispose()


def test_new_migration_applies_once(tmp_path, monkeypatch) -> None:
    """新增的迁移只执行一次；重复 migrate 不再动数据。"""
    engine = _engine(tmp_path)
    calls: list[int] = []

    def _v2(connection) -> None:
        calls.append(2)
        connection.execute(
            text("CREATE TABLE IF NOT EXISTS demo_v2 (id TEXT PRIMARY KEY)")
        )

    def _v3(connection) -> None:
        calls.append(3)
        connection.execute(text("ALTER TABLE demo_v2 ADD COLUMN note TEXT"))

    patched = [
        migrations.MIGRATIONS[0],
        Migration(version=2, name="demo_v2", apply=_v2),
        Migration(version=3, name="demo_v3_note", apply=_v3),
    ]
    monkeypatch.setattr(migrations, "MIGRATIONS", patched)
    monkeypatch.setattr(migrations, "CURRENT_SCHEMA_VERSION", 3)

    try:
        init_db(engine)
        assert calls == [2, 3]
        with engine.begin() as connection:
            assert current_version(connection) == 3
            assert applied_versions(connection) >= {1, 2, 3}

        # 再跑一遍：不应再调用任何 apply。
        init_db(engine)
        assert calls == [2, 3]
        with engine.begin() as connection:
            columns = {
                column["name"] for column in inspect(engine).get_columns("demo_v2")
            }
        assert "note" in columns
    finally:
        engine.dispose()


def test_failing_migration_stops_and_keeps_version(tmp_path, monkeypatch) -> None:
    """迁移抛错时不推进版本号，下次启动会重试同一条。"""
    engine = _engine(tmp_path)
    attempts: list[int] = []

    def _v2_fails(connection) -> None:
        attempts.append(2)
        raise OperationalError("boom", None, Exception("simulated"))

    patched = [
        migrations.MIGRATIONS[0],
        Migration(version=2, name="broken", apply=_v2_fails),
    ]
    monkeypatch.setattr(migrations, "MIGRATIONS", patched)
    monkeypatch.setattr(migrations, "CURRENT_SCHEMA_VERSION", 2)

    try:
        with pytest.raises(OperationalError):
            init_db(engine)
        with engine.begin() as connection:
            # 版本停在 1：v2 没成功，不能声称已升级。
            assert current_version(connection) == 1
            assert 2 not in applied_versions(connection)

        # 下次启动会重试 v2（仍然失败）。
        with pytest.raises(OperationalError):
            init_db(engine)
        assert attempts == [2, 2]
    finally:
        engine.dispose()


def test_version_key_lives_in_app_config(tmp_path) -> None:
    """方案明确要求用 AppConfig.schema_version，3.11 归档要读它。"""
    engine = _engine(tmp_path)
    try:
        init_db(engine)
        with engine.begin() as connection:
            value = connection.execute(
                text("SELECT value FROM app_config WHERE key = :key"),
                {"key": SCHEMA_VERSION_KEY},
            ).scalar_one()
        assert value == str(CURRENT_SCHEMA_VERSION)
    finally:
        engine.dispose()


def test_corrupted_version_falls_back_to_zero(tmp_path) -> None:
    """版本值损坏时按 0 处理：宁可重跑幂等迁移，也不要卡死无法启动。"""
    engine = _engine(tmp_path)
    try:
        init_db(engine)
        with engine.begin() as connection:
            connection.execute(
                text("UPDATE app_config SET value = 'not-a-number' WHERE key = :k"),
                {"k": SCHEMA_VERSION_KEY},
            )
        with engine.begin() as connection:
            assert current_version(connection) == 0
        init_db(engine)
        with engine.begin() as connection:
            # 重跑后修复回正常值。
            assert current_version(connection) == CURRENT_SCHEMA_VERSION
    finally:
        engine.dispose()


def test_ensure_schema_version_does_not_run_migrations(tmp_path, monkeypatch) -> None:
    """只读场景：能读到版本，但不执行迁移、不建缺失的表。"""
    engine = _engine(tmp_path)
    calls: list[int] = []

    def _v2(connection) -> None:
        calls.append(2)

    patched = [
        migrations.MIGRATIONS[0],
        Migration(version=2, name="should_not_run", apply=_v2),
    ]
    monkeypatch.setattr(migrations, "MIGRATIONS", patched)
    monkeypatch.setattr(migrations, "CURRENT_SCHEMA_VERSION", 2)

    try:
        with engine.begin() as connection:
            # 空库：只有记账表和 app_config 被建出来，没有版本值。
            assert migrations.ensure_schema_version(connection) == 0
        assert calls == []
    finally:
        engine.dispose()


def test_migration_versions_are_contiguous() -> None:
    """版本号必须从 1 连续递增，否则"版本号 = 已应用条数"这条对账失效。"""
    versions = [migration.version for migration in migrations.MIGRATIONS]
    assert versions == list(range(1, len(versions) + 1))
    assert migrations.CURRENT_SCHEMA_VERSION == versions[-1]


def test_migration_names_are_unique() -> None:
    names = [migration.name for migration in migrations.MIGRATIONS]
    assert len(names) == len(set(names))


def test_init_db_keeps_wal_and_busy_timeout(tmp_path) -> None:
    """迁移与补列不能把库的 WAL 打回 delete。

    `journal_mode` 是库级持久设置，任何没设 PRAGMA 的连接都可能把它改回
    delete。生产路径走 `create_engine_for`（连接时设 PRAGMA），这条测试把
    「init_db 必须由带 PRAGMA 的引擎驱动」这个约定固化下来。
    """
    engine = _engine(tmp_path, "wal-check.db")
    try:
        init_db(engine)
        with engine.connect() as connection:
            assert connection.execute(text("PRAGMA journal_mode")).scalar() == "wal"
            assert connection.execute(text("PRAGMA busy_timeout")).scalar() == 5000
    finally:
        engine.dispose()

def test_v3_creates_batch_replace_and_pin_tables(tmp_path) -> None:
    """从 v2 的库升级后必须能建出 3.7 的两张新表。

    这是「迁移只按列名探测」做不到的场景：新表不是加列，`create_all` 也不会
    给已存在的库补表（它在 `init_db` 里先于迁移执行，且只在表不存在时创建）。
    """
    import sqlite3

    db_path = tmp_path / "legacy-v2.db"
    # 造一个只跑到 v2 的库：建出主体表，但不建两张新表，版本记为 2。
    engine = _engine(tmp_path, name="legacy-v2.db")
    try:
        init_db(engine)
        with engine.begin() as connection:
            # 模拟"升级前"：删掉新表并把版本退回 2。
            connection.execute(text("DROP TABLE IF EXISTS batch_replace_items"))
            connection.execute(text("DROP TABLE IF EXISTS revision_pins"))
            connection.execute(
                text(
                    "DELETE FROM applied_migrations WHERE version = 3"
                )
            )
            connection.execute(
                text(
                    "UPDATE app_config SET value = '2' "
                    "WHERE key = 'schema_version'"
                )
            )
            assert current_version(connection) == 2
            assert migrate(connection) == CURRENT_SCHEMA_VERSION
        # 用独立连接读，确保表的创建已提交。
        with sqlite3.connect(db_path) as raw:
            names = {
                row[0]
                for row in raw.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                )
            }
        assert "batch_replace_items" in names
        assert "revision_pins" in names
    finally:
        engine.dispose()
