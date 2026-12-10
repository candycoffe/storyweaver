"""校验一份 SQLite 备份副本：完整性、外键、schema 版本与关键表行数。

用法：python scripts/verify_backup.py /tmp/restore/data/storyweaver.db
只读打开，不会修改传入的库。
"""

from __future__ import annotations

import argparse
import json
import sqlite3
from pathlib import Path

KEY_TABLES = ("projects", "nodes", "node_revisions", "users", "llm_calls")


def main() -> None:
    parser = argparse.ArgumentParser(description="校验备份库")
    parser.add_argument("path")
    args = parser.parse_args()

    path = Path(args.path)
    if not path.is_file():
        raise SystemExit(f"文件不存在：{path}")

    connection = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        cursor = connection.cursor()
        integrity = cursor.execute("PRAGMA integrity_check").fetchone()[0]
        foreign_keys = cursor.execute("PRAGMA foreign_key_check").fetchall()
        tables = [
            row[0]
            for row in cursor.execute(
                "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
            )
        ]
        counts = {
            table: cursor.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            for table in KEY_TABLES
            if table in tables
        }
        version_row = cursor.execute(
            "SELECT value FROM app_config WHERE key='schema_version'"
        ).fetchone()
        print(
            json.dumps(
                {
                    "schema_version": version_row[0] if version_row else None,
                    "integrity": integrity,
                    "foreign_key_violations": len(foreign_keys),
                    "tables": len(tables),
                    "counts": counts,
                },
                ensure_ascii=False,
            )
        )
    finally:
        connection.close()


if __name__ == "__main__":
    main()
