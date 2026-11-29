"""AI 请求取消注册表（进程内，本地单用户）。

前端给每次生成/预览请求带一个 `request_id`；用户取消时调用
`POST /ai-cancel/{request_id}`。后端在每次模型调用前检查该标记，
命中后抛 `AI_CANCELLED`，不再发起后续调用。

单次 provider 调用内部无法中断（受 60s 超时约束）；这里解决的是
“取消后不再继续烧下一轮”的问题。条目有 TTL 与数量上限，避免泄漏。
"""

from __future__ import annotations

import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager

MAX_ENTRIES = 200
TTL_SECONDS = 600.0

_lock = threading.Lock()
_expires: dict[str, float] = {}
_cancelled: set[str] = set()


def _prune_locked(now: float) -> None:
    expired = [rid for rid, expires_at in _expires.items() if expires_at <= now]
    for rid in expired:
        _expires.pop(rid, None)
        _cancelled.discard(rid)
    overflow = len(_expires) - MAX_ENTRIES
    if overflow > 0:
        oldest = sorted(_expires.items(), key=lambda item: item[1])[:overflow]
        for rid, _ in oldest:
            _expires.pop(rid, None)
            _cancelled.discard(rid)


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


def is_cancelled(request_id: str | None) -> bool:
    if not request_id:
        return False
    now = time.monotonic()
    with _lock:
        _prune_locked(now)
        return request_id in _cancelled


def unregister(request_id: str | None) -> None:
    if not request_id:
        return
    with _lock:
        _expires.pop(request_id, None)
        _cancelled.discard(request_id)


@contextmanager
def track(request_id: str | None) -> Iterator[None]:
    """包住一次 AI 管线：进入时登记，退出时清理。"""
    register(request_id)
    try:
        yield
    finally:
        unregister(request_id)


def reset_for_tests() -> None:
    with _lock:
        _expires.clear()
        _cancelled.clear()