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

def test_daily_calls_shared_by_owner_and_site(db_session, monkeypatch):
    from app.config import get_settings
    from app.models import Project, User
    from app.services import ai_quota

    settings = get_settings()
    monkeypatch.setattr(settings, "auth_mode", "multi_user")
    monkeypatch.setattr(settings, "ai_guest_daily_calls", 1)
    monkeypatch.setattr(settings, "ai_member_daily_calls", 2)
    monkeypatch.setattr(settings, "ai_site_daily_calls", 2)
    guest, member = User(username="guest1", role="guest"), User(username="author1")
    db_session.add_all([guest, member])
    db_session.flush()
    a, b, c = [Project(title="test", user_id=u.id) for u in (guest, guest, member)]
    db_session.add_all([a, b, c])
    db_session.commit()

    def call(project):
        service = LLMService(provider=FakeProvider(), session=db_session, project_id=project.id)
        service.generate_text(endpoint="test:quota", system="s", user="u")

    call(a)
    with pytest.raises(AppError, match="该账号") as quota:
        call(b)
    assert quota.value.code == "AI_DAILY_LIMIT"
    call(c)
    with pytest.raises(AppError, match="全站"):
        call(c)
    monkeypatch.setattr(settings, "ai_site_daily_calls", 0)
    call(c)
    with pytest.raises(AppError, match="该账号"):
        call(c)
    monkeypatch.setattr(ai_quota, "utc_now_iso", lambda: "2099-01-01T00:00:00Z")
    call(b)
    monkeypatch.setattr(settings, "auth_mode", "local")
    call(b)


def test_concurrent_site_budget_cannot_overdraw(session_factory, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from app.config import get_settings
    from app.services.ai_quota import reserve_call

    monkeypatch.setattr(get_settings(), "auth_mode", "multi_user")
    monkeypatch.setattr(get_settings(), "ai_site_daily_calls", 3)

    def take(_):
        with session_factory() as db:
            try:
                reserve_call(db, None)
                return 1
            except AppError as exc:
                assert exc.code == "AI_DAILY_LIMIT"
                return 0

    with ThreadPoolExecutor(max_workers=6) as pool:
        assert sum(pool.map(take, range(12))) == 3
