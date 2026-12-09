"""就绪检查：数据库能读、schema 版本对得上、上传目录可写。

和 `/health` 的分工：

- `/health`（存活）：进程还能响应就 200，不碰任何外部依赖。用作容器/进程探活。
- `/health/ready`（就绪）：真的查一次库、读 schema 版本、试写上传目录。
  任何一项不过就 503，并逐项说明卡在哪。反代或监控打这个。

为什么走 `get_db` 依赖而不是直接拿全局 engine：测试里 `get_db` 被指向临时库，
就绪检查必须检查「应用实际在用的那个库」，否则本地/测试会把开发库的真假
状态混进来。
"""

from __future__ import annotations

from pathlib import Path
from uuid import uuid4

from sqlalchemy import text
from sqlalchemy.orm import Session

from app import migrations
from app.config import get_settings


def _check_uploads() -> tuple[bool, str | None]:
    """真写一个临时文件再删掉：目录存在但只读的情况，只有写才测得出来。"""
    directory = Path(get_settings().upload_dir)
    probe = directory / f".ready-{uuid4().hex}"
    try:
        directory.mkdir(parents=True, exist_ok=True)
        probe.write_text("ok", encoding="utf-8")
        probe.unlink(missing_ok=True)
        return True, None
    except OSError as exc:
        return False, str(exc)


def readiness(session: Session) -> tuple[bool, dict[str, object]]:
    """返回 (是否就绪, 响应体)。"""
    checks = {"db": False, "schema": False, "uploads": False}
    detail: dict[str, str] = {}
    schema_version: int | None = None

    try:
        session.execute(text("SELECT 1"))
        checks["db"] = True
    except Exception as exc:  # noqa: BLE001 - 就绪检查不能因为异常类型而漏报
        detail["db"] = str(exc)

    if checks["db"]:
        # 单独一层 try：库连上了但表没建（版本读不到）是另一种故障，
        # 混在 detail.db 里会让人以为连接失败。
        try:
            schema_version = migrations.current_version(session.connection())
            checks["schema"] = schema_version == migrations.CURRENT_SCHEMA_VERSION
            if not checks["schema"]:
                detail["schema"] = (
                    f"数据库版本 {schema_version}，"
                    f"期望 {migrations.CURRENT_SCHEMA_VERSION}"
                )
        except Exception as exc:  # noqa: BLE001
            detail["schema"] = str(exc)

    uploads_ok, uploads_error = _check_uploads()
    checks["uploads"] = uploads_ok
    if uploads_error:
        detail["uploads"] = uploads_error

    ok = all(checks.values())
    payload: dict[str, object] = {
        "status": "ready" if ok else "degraded",
        "checks": checks,
        "schema_version": schema_version,
        "expected_schema_version": migrations.CURRENT_SCHEMA_VERSION,
    }
    if detail:
        payload["detail"] = detail
    return ok, payload
