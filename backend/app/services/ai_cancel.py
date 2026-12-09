"""AI 请求取消注册表。

默认是**进程内**（本地单用户）；启动时 `configure(session_factory)` 之后
额外写一份数据库标记，让多个 worker 之间也能取消：

- `cancel()`：内存立刻生效，同时落一行 `ai_cancel_flags`；
- `is_cancelled()`：先读内存；未命中时**每 0.5 秒最多查一次库**
  （provider 每个分块都调它，不能每块一次 SELECT）；
- 标记有 TTL（10 分钟），`cancel()` 时顺带清理过期行；
- 未 configure 时行为与旧版完全一致（测试与本地单进程）。

为什么不在请求里用同一个 session：取消检查发生在 provider 回调的 worker
线程里，主 session 不是线程安全的；这里用独立 session factory，和台账同步
的做法一致。
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import TYPE_CHECKING

from sqlalchemy import delete

from app.models import AiCancelFlag, utc_now_iso

if TYPE_CHECKING:  # pragma: no cover - 仅类型
    from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)

MAX_ENTRIES = 200
TTL_SECONDS = 600.0
# 跨进程取消的感知延迟上限：每个请求最多每 0.5 秒查一次库。
DB_CHECK_INTERVAL_SECONDS = 0.5

_lock = threading.Lock()
_expires: dict[str, float] = {}
_cancelled: set[str] = set()
_db_last_check: dict[str, float] = {}
_session_factory: Callable[[], "Session"] | None = None


def configure(session_factory: Callable[[], "Session"] | None) -> None:
    """启用/关闭跨进程取消标记；启动时由 lifespan 调用。"""
    global _session_factory
    _session_factory = session_factory


def _expires_at_iso() -> str:
    from datetime import datetime, timedelta, timezone

    return (
        (datetime.now(timezone.utc) + timedelta(seconds=TTL_SECONDS))
        .replace(microsecond=0)
        .isoformat()
        .replace("+00:00", "Z")
    )


def _prune_locked(now: float) -> None:
    expired = [rid for rid, expires_at in _expires.items() if expires_at <= now]
    for rid in expired:
        _expires.pop(rid, None)
        _cancelled.discard(rid)
        _db_last_check.pop(rid, None)
    overflow = len(_expires) - MAX_ENTRIES
    if overflow > 0:
        oldest = sorted(_expires.items(), key=lambda item: item[1])[:overflow]
        for rid, _ in oldest:
            _expires.pop(rid, None)
            _cancelled.discard(rid)
            _db_last_check.pop(rid, None)


def _persist_cancel(request_id: str) -> None:
    factory = _session_factory
    if factory is None:
        return
    try:
        with factory() as session:
            # 过期行顺带清掉：cancel 是低频操作，不值得单开清理线程。
            session.execute(
                delete(AiCancelFlag).where(AiCancelFlag.expires_at < utc_now_iso())
            )
            row = session.get(AiCancelFlag, request_id)
            if row is None:
                session.add(
                    AiCancelFlag(
                        request_id=request_id, expires_at=_expires_at_iso()
                    )
                )
            else:
                row.expires_at = _expires_at_iso()
            session.commit()
    except Exception:  # noqa: BLE001 - 落库失败不能让「取消」本身出错
        logger.warning("取消标记落库失败（内存标记仍生效）", exc_info=True)


def _load_cancel(request_id: str) -> bool:
    factory = _session_factory
    if factory is None:
        return False
    try:
        with factory() as session:
            row = session.get(AiCancelFlag, request_id)
            if row is None or row.expires_at <= utc_now_iso():
                return False
    except Exception:  # noqa: BLE001 - 查询失败按「未取消」处理，不影响生成
        logger.warning("读取取消标记失败", exc_info=True)
        return False

    now = time.monotonic()
    with _lock:
        _cancelled.add(request_id)
        _expires[request_id] = now + TTL_SECONDS
    return True


def register(request_id: str | None) -> None:
    """登记一次请求；已有取消标记保留（早到的取消仍然生效）。"""
    if not request_id:
        return
    now = time.monotonic()
    with _lock:
        _prune_locked(now)
        _expires[request_id] = now + TTL_SECONDS


def cancel(request_id: str | None) -> None:
    """标记请求已取消；即使尚未 register 也记录，供即将开始的管线读取。"""
    if not request_id:
        return
    now = time.monotonic()
    with _lock:
        _prune_locked(now)
        _expires[request_id] = now + TTL_SECONDS
        _cancelled.add(request_id)
        _db_last_check.pop(request_id, None)
    _persist_cancel(request_id)


def is_cancelled(request_id: str | None) -> bool:
    if not request_id:
        return False
    now = time.monotonic()
    with _lock:
        _prune_locked(now)
        if request_id in _cancelled:
            return True
        factory = _session_factory
        last = _db_last_check.get(request_id)
        if factory is None:
            return False
        if last is not None and now - last < DB_CHECK_INTERVAL_SECONDS:
            return False
        _db_last_check[request_id] = now
    return _load_cancel(request_id)


def unregister(request_id: str | None) -> None:
    if not request_id:
        return
    with _lock:
        _expires.pop(request_id, None)
        _cancelled.discard(request_id)
        _db_last_check.pop(request_id, None)


@contextmanager
def track(request_id: str | None) -> Iterator[None]:
    """包住一次 AI 管线：进入时登记，退出时清理。"""
    register(request_id)
    try:
        yield
    finally:
        unregister(request_id)


def reset_for_tests() -> None:
    global _session_factory
    with _lock:
        _expires.clear()
        _cancelled.clear()
        _db_last_check.clear()
        _session_factory = None
