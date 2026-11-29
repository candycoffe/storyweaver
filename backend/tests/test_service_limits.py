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


def test_semaphore_busy_returns_clear_error(db_session, monkeypatch) -> None:
    semaphore = threading.BoundedSemaphore(1)
    semaphore.acquire()
    monkeypatch.setattr(llm_service, "_AI_SEMAPHORE", semaphore)
    service = LLMService(
        provider=FakeProvider(),
        session=db_session,
        deadline=time.monotonic() + 0.05,
    )
    try:
        with pytest.raises(AppError) as caught:
            service.generate_text(endpoint="test:busy", system="s", user="u")
        assert caught.value.code in {"AI_BUSY", "AI_DEADLINE_EXCEEDED"}
    finally:
        semaphore.release()


def test_executor_is_inline_in_tests() -> None:
    # conftest 固定 STORYWEAVER_LEDGER_SYNC_INLINE=true
    assert ledger_sync._executor() is None