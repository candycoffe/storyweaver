"""节拍卡在旧库上的建表路径（方案 §3.3 数据契约 ④）。

新表不走 schema 迁移，靠 `init_db` 里的 `Base.metadata.create_all`。这条测试
真的把表 drop 掉再跑一次 `init_db`，确认旧库打开后表会自己出现——只读代码
看不出「create_all 对已存在的库到底建没建新表」。
"""

from __future__ import annotations

from pathlib import Path

from sqlalchemy import inspect

from app.db import create_engine_for, init_db


def test_init_db_creates_beat_cards_on_legacy_database(tmp_path: Path) -> None:
    url = f"sqlite:///{(tmp_path / 'legacy.db').as_posix()}"
    engine = create_engine_for(url)
    try:
        init_db(engine)
        assert "beat_cards" in set(inspect(engine).get_table_names())

        # 模拟一个早于节拍卡的库：表不存在，schema_version 保留。
        with engine.begin() as connection:
            connection.exec_driver_sql("DROP TABLE beat_cards")
        assert "beat_cards" not in set(inspect(engine).get_table_names())

        init_db(engine)
        assert "beat_cards" in set(inspect(engine).get_table_names())
    finally:
        engine.dispose()
