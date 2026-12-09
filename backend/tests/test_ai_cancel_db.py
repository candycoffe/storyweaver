"""跨进程取消标记：落库、过期、数据库故障降级与查询节流。"""

from __future__ import annotations

import pytest

from app.models import AiCancelFlag
from app.services import ai_cancel


@pytest.fixture(autouse=True)
def _reset() -> None:
    ai_cancel.reset_for_tests()
    yield
    ai_cancel.reset_for_tests()


def test_cancel_persists_across_processes(session_factory) -> None:
    ai_cancel.configure(session_factory)
    ai_cancel.cancel("req-db")

    # 模拟另一个 worker：内存清空，重新指向同一个库。
    ai_cancel.reset_for_tests()
    ai_cancel.configure(session_factory)

    assert ai_cancel.is_cancelled("req-db") is True


def test_expired_flag_is_ignored(session_factory) -> None:
    with session_factory() as session:
        session.add(
            AiCancelFlag(
                request_id="req-old", expires_at="2000-01-01T00:00:00Z"
            )
        )
        session.commit()

    ai_cancel.configure(session_factory)
    assert ai_cancel.is_cancelled("req-old") is False


def test_db_failure_does_not_break_memory_flag(session_factory) -> None:
    def broken_factory():
        raise RuntimeError("database is down")

    ai_cancel.configure(broken_factory)
    ai_cancel.cancel("req-mem")  # 落库失败，但不能抛
    assert ai_cancel.is_cancelled("req-mem") is True


def test_db_check_is_throttled(session_factory, monkeypatch) -> None:
    """每个请求 0.5 秒内最多查一次库：provider 每个分块都会问一次。"""
    ai_cancel.configure(session_factory)
    calls = {"n": 0}
    original = ai_cancel._load_cancel

    def counting(request_id: str) -> bool:
        calls["n"] += 1
        return original(request_id)

    monkeypatch.setattr(ai_cancel, "_load_cancel", counting)
    for _ in range(20):
        assert ai_cancel.is_cancelled("req-throttle") is False
    assert calls["n"] == 1
