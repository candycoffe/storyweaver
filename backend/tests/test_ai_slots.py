"""跨进程 AI 槽位：上限、释放与租约过期。"""

from __future__ import annotations

import pytest
from sqlalchemy import func, select, update

from app.errors import AppError
from app.models import AiSlot
from app.services import ai_slots


@pytest.fixture(autouse=True)
def _reset() -> None:
    ai_slots.reset_for_tests()
    yield
    ai_slots.reset_for_tests()


def test_configure_creates_fixed_rows(session_factory) -> None:
    ai_slots.configure(session_factory, 3)
    with session_factory() as session:
        assert session.scalar(select(func.count()).select_from(AiSlot)) == 3


def test_slot_limit_and_release(session_factory) -> None:
    ai_slots.configure(session_factory, 1)
    token = ai_slots.acquire(0.5)
    assert token[0] == 1

    with pytest.raises(AppError) as excinfo:
        ai_slots.acquire(0.2)
    assert excinfo.value.code == "AI_BUSY"

    ai_slots.release(token)
    token2 = ai_slots.acquire(0.5)
    assert token2[0] == 1
    ai_slots.release(token2)


def test_expired_lease_can_be_taken_and_old_release_is_harmless(
    session_factory,
) -> None:
    ai_slots.configure(session_factory, 1)
    first = ai_slots.acquire(0.5)

    with session_factory() as session:
        session.execute(
            update(AiSlot).values(expires_at="2000-01-01T00:00:00Z")
        )
        session.commit()

    second = ai_slots.acquire(0.5)
    assert second[1] != first[1]

    # 旧 token 释放不能清掉新持有者。
    ai_slots.release(first)
    with session_factory() as session:
        row = session.get(AiSlot, 1)
        assert row is not None and row.holder == second[1]

    ai_slots.release(second)
