"""Agent 协议 transcript 的有界追加与用量统计。"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import AgentMessage, AgentRun


@dataclass(frozen=True)
class TranscriptUsage:
    """按已持久化 provider 消息原文统计的字符与 UTF-8 字节。"""

    chars: int
    bytes: int


@dataclass(frozen=True)
class TranscriptAppend:
    """一次追加候选的结果。

    `rejected` 表示消息本身会让总量越过上限，因而没有落库；
    `limit_reached` 表示追加后已经达到上限，调用方必须停止当前 Run。
    """

    message: AgentMessage | None
    usage: TranscriptUsage
    rejected: bool = False
    limit_reached: bool = False


def transcript_usage(session: Session, run_id: str) -> TranscriptUsage:
    """从原文现算，避免单独计数器与消息表漂移。"""

    rows = session.scalars(
        select(AgentMessage.provider_message_json).where(
            AgentMessage.run_id == run_id
        )
    ).all()
    content = "".join(str(row) for row in rows)
    return TranscriptUsage(
        chars=len(content),
        bytes=len(content.encode("utf-8")),
    )


def transcript_limits() -> tuple[int, int]:
    settings = get_settings()
    return (
        max(1, int(settings.agent_transcript_max_chars)),
        max(1, int(settings.agent_transcript_max_bytes)),
    )


def transcript_at_limit(
    usage: TranscriptUsage,
    *,
    max_chars: int | None = None,
    max_bytes: int | None = None,
) -> bool:
    configured_chars, configured_bytes = transcript_limits()
    chars = configured_chars if max_chars is None else max(1, int(max_chars))
    byte_limit = (
        configured_bytes if max_bytes is None else max(1, int(max_bytes))
    )
    return usage.chars >= chars or usage.bytes >= byte_limit


def append_message(
    session: Session,
    run: AgentRun,
    role: str,
    payload: dict[str, Any],
    *,
    commit: bool = True,
    max_chars: int | None = None,
    max_bytes: int | None = None,
) -> TranscriptAppend:
    """追加一条完整 provider 消息；越界时拒绝写入且不压缩旧 transcript。"""

    configured_chars, configured_bytes = transcript_limits()
    char_limit = configured_chars if max_chars is None else max(1, int(max_chars))
    byte_limit = configured_bytes if max_bytes is None else max(1, int(max_bytes))
    before = transcript_usage(session, run.id)
    if before.chars >= char_limit or before.bytes >= byte_limit:
        return TranscriptAppend(
            message=None,
            usage=before,
            rejected=True,
            limit_reached=True,
        )

    encoded = json.dumps(payload, ensure_ascii=False)
    prospective = TranscriptUsage(
        chars=before.chars + len(encoded),
        bytes=before.bytes + len(encoded.encode("utf-8")),
    )
    if prospective.chars > char_limit or prospective.bytes > byte_limit:
        return TranscriptAppend(
            message=None,
            usage=before,
            rejected=True,
        )

    sequence = session.scalar(
        select(AgentMessage.sequence)
        .where(AgentMessage.run_id == run.id)
        .order_by(AgentMessage.sequence.desc())
        .limit(1)
    ) or 0
    message = AgentMessage(
        conversation_id=run.conversation_id,
        run_id=run.id,
        sequence=int(sequence) + 1,
        role=role,
        provider_message_json=encoded,
    )
    session.add(message)
    if commit:
        session.commit()
    return TranscriptAppend(
        message=message,
        usage=prospective,
        limit_reached=(
            prospective.chars >= char_limit
            or prospective.bytes >= byte_limit
        ),
    )
