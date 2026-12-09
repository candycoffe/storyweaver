"""AI 调用并发槽位：多 worker 下共享同一上限。

默认（未 configure）用进程内 `BoundedSemaphore`，行为与旧版一致；
lifespan 调 `configure(SessionLocal, ai_max_concurrency)` 之后改用数据库
租约：表里固定 `size` 行，抢到某一行的进程才能调用模型。

为什么用「固定行 + UPDATE」而不是计数：
- 计数需要事务里「先数后插」，SQLite 上要 `BEGIN IMMEDIATE`，还得处理
  并发插入；
- 固定行把争用变成 `UPDATE ... WHERE holder IS NULL OR expires_at < now`
  的 rowcount，天然原子，也没有「数错」的可能。

租约带 TTL（请求期限 + 60 秒）：进程崩溃后槽位最多占用这么久，不会因为
一个孤儿进程把并发永久锁死。
"""

from __future__ import annotations

import logging
import threading
import time
import uuid
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from typing import TYPE_CHECKING, Any

from sqlalchemy import insert, or_, update

from app.config import get_settings
from app.errors import AppError
from app.models import AiSlot, utc_now_iso

if TYPE_CHECKING:  # pragma: no cover - 仅类型
    from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)

LOCAL_TOKEN = ("local", None)
_POLL_SECONDS = 0.1

_lock = threading.Lock()
_factory: Callable[[], "Session"] | None = None
_size = 0
_local_semaphore: threading.BoundedSemaphore | None = None


def _expires_at_iso() -> str:
    ttl = max(1, int(get_settings().ai_request_deadline_seconds)) + 60
    return (
        (datetime.now(timezone.utc) + timedelta(seconds=ttl))
        .replace(microsecond=0)
        .isoformat()
        .replace("+00:00", "Z")
    )


def _local() -> threading.BoundedSemaphore:
    global _local_semaphore
    with _lock:
        if _local_semaphore is None:
            _local_semaphore = threading.BoundedSemaphore(
                max(1, int(get_settings().ai_max_concurrency))
            )
        return _local_semaphore


def configure(
    session_factory: Callable[[], "Session"] | None, size: int | None = None
) -> None:
    """启用/关闭跨进程槽位；启动时由 lifespan 调用。"""
    global _factory, _size, _local_semaphore
    with _lock:
        _factory = session_factory
        _size = max(1, int(size or get_settings().ai_max_concurrency))
        _local_semaphore = None
    if session_factory is None:
        return

    with session_factory() as session:
        statement = insert(AiSlot).prefix_with("OR IGNORE")
        for slot in range(1, _size + 1):
            session.execute(statement.values(slot=slot))
        session.commit()


def acquire(timeout_seconds: float | None = None) -> Any:
    """返回释放令牌：("local", None) 或 (slot, holder)。

    未配置数据库时阻塞在进程内信号量上；配置后轮询数据库，超时抛
    `AI_BUSY`（可重试），而不是无限占着请求线程。
    """
    factory = _factory
    if factory is None:
        semaphore = _local()
        if timeout_seconds is None:
            semaphore.acquire()
            return LOCAL_TOKEN
        # 单进程也遵守排队超时：否则 request deadline 到了还卡在信号量上。
        if not semaphore.acquire(timeout=max(0.0, timeout_seconds)):
            raise AppError(
                503,
                "AI_BUSY",
                "模型调用排队超时，请稍后重试",
                True,
            )
        return LOCAL_TOKEN

    deadline = time.monotonic() + (
        timeout_seconds
        if timeout_seconds is not None
        else max(1, int(get_settings().ai_request_deadline_seconds))
    )
    holder = uuid.uuid4().hex

    while True:
        now = utc_now_iso()
        expires_at = _expires_at_iso()
        with factory() as session:
            for slot in range(1, _size + 1):
                result = session.execute(
                    update(AiSlot)
                    .where(AiSlot.slot == slot)
                    .where(
                        or_(
                            AiSlot.holder.is_(None),
                            AiSlot.expires_at < now,
                        )
                    )
                    .values(
                        holder=holder,
                        expires_at=expires_at,
                        updated_at=now,
                    )
                )
                if result.rowcount == 1:
                    session.commit()
                    return (slot, holder)
            session.rollback()

        if time.monotonic() >= deadline:
            raise AppError(
                503,
                "AI_BUSY",
                "当前生成任务较多，请稍后重试",
                True,
            )
        time.sleep(_POLL_SECONDS)


def release(token: Any) -> None:
    """释放令牌；只清自己持有的那一行（租约过期被别人接手时不误伤）。"""
    if token is None:
        return
    if token == LOCAL_TOKEN:
        _local().release()
        return
    factory = _factory
    if factory is None:
        return
    slot, holder = token
    try:
        with factory() as session:
            session.execute(
                update(AiSlot)
                .where(AiSlot.slot == slot, AiSlot.holder == holder)
                .values(holder=None, expires_at=None, updated_at=utc_now_iso())
            )
            session.commit()
    except Exception:  # noqa: BLE001 - 释放失败由 TTL 兜底，不能影响调用方
        logger.warning("释放 AI 槽位失败（等租约过期）", exc_info=True)


def reset_for_tests() -> None:
    global _factory, _size, _local_semaphore
    with _lock:
        _factory = None
        _size = 0
        _local_semaphore = None
