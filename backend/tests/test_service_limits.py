"""AI 并发/请求时限与后台执行器 inline 模式的回归测试。"""

from __future__ import annotations

import threading
import time

import pytest

from app.errors import AppError
from app.llm import service as llm_service
from app.llm.providers import FakeProvider
from app.llm.service import LLMService
from app.services import ledger_sync


def test_deadline_exceeded_does_not_call_provider(db_session) -> None:
    service = LLMService(
        provider=FakeProvider(),
        session=db_session,
        deadline=time.monotonic() - 1,
    )
    with pytest.raises(AppError) as caught:
        service.generate_text(endpoint="test:deadline", system="s", user="u")
    assert caught.value.code == "AI_DEADLINE_EXCEEDED"


def test_slot_busy_returns_clear_error(session_factory) -> None:
    from app.services import ai_slots

    ai_slots.configure(session_factory, 1)
    held = ai_slots.acquire(0.5)
    try:
        with session_factory() as session:
            service = LLMService(
                provider=FakeProvider(),
                session=session,
                deadline=time.monotonic() + 0.05,
            )
            with pytest.raises(AppError) as caught:
                service.generate_text(endpoint="test:busy", system="s", user="u")
            assert caught.value.code in {"AI_BUSY", "AI_DEADLINE_EXCEEDED"}
    finally:
        ai_slots.release(held)
        ai_slots.reset_for_tests()


def test_executor_is_inline_in_tests() -> None:
    # conftest 固定 STORYWEAVER_LEDGER_SYNC_INLINE=true
    assert ledger_sync._executor() is None