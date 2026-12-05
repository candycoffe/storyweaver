"""上下文快照的保留策略（方案 §4.6 / §9.2 / §9.3）。

方案要求两条独立的限制，彼此不能混为一谈：

1. **体积**：每个快照的来源摘录累计最多 64 KiB，超限标
   `excerpt_incomplete`。写入时已由 `llm.context_manifest.build_excerpts`
   确保，本模块只负责核对存量数据。
2. **时间**：快照元数据保留 90 天，超出窗口后「保留 hash-only 引用」。

第 2 条的关键在于「hash-only 引用」不是删除整条记录：`manifest_json` 里
每块都有 `content_hash`、来源、分支、有效时点和 reason code，这些是
审计骨架，删掉就再也说不清「当时按什么规则装配」。过期的只是**原文副本**。
所以这里的动作是：清空 `excerpt_json`、把 `excerpt_state` 置为
`purged`、记录 `excerpt_purged_at`，而 manifest 一行不动。

这也是「被引用的 revision 被滚动清理后，展示『原版本已过保留窗口』，
不能宣称可恢复整版正文」的实现基础：hash 还在，可以判断内容是否变过；
原文没了，就不能假装能还原。
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.llm.context_manifest import EXCERPT_LIMIT_BYTES, SNAPSHOT_RETENTION_DAYS
from app.models import AgentContextSnapshot

logger = logging.getLogger(__name__)

# 摘录状态：写入即定，只允许 full/incomplete → purged 单向迁移。
EXCERPT_FULL = "full"
EXCERPT_INCOMPLETE = "incomplete"
EXCERPT_PURGED = "purged"


def _utc_iso(moment: datetime) -> str:
    return moment.replace(microsecond=0).isoformat().replace("+00:00", "Z")


def purge_expired_excerpts(
    session: Session,
    *,
    retention_days: int | None = None,
    now: datetime | None = None,
) -> int:
    """把超过保留窗口的快照摘录降为 hash-only，返回处理条数。

    幂等：已 purged 的行不再匹配，重复调用不会重复计数，也不会改动
    `excerpt_purged_at`——保留「第一次过期的时间」比刷新它更有审计价值。
    """
    days = (
        retention_days
        if retention_days is not None
        else int(get_settings().snapshot_retention_days)
    )
    moment = now or datetime.now(timezone.utc)
    cutoff = _utc_iso(moment - timedelta(days=max(1, days)))
    rows = session.scalars(
        select(AgentContextSnapshot)
        .where(AgentContextSnapshot.created_at < cutoff)
        .where(AgentContextSnapshot.excerpt_state != EXCERPT_PURGED)
        .where(AgentContextSnapshot.excerpt_json.is_not(None))
    ).all()
    if not rows:
        return 0
    purged_at = _utc_iso(moment)
    for row in rows:
        row.excerpt_json = None
        row.excerpt_state = EXCERPT_PURGED
        row.excerpt_purged_at = purged_at
    session.commit()
    return len(rows)


def check_excerpt_budget(snapshot: AgentContextSnapshot) -> dict[str, object]:
    """核对单条快照的摘录体积是否仍在 64 KiB 内。

    写入路径已经限过，这里用于测试与存量数据自检：不修正数据，只报告。
    """
    raw = snapshot.excerpt_json
    if not raw:
        return {
            "state": snapshot.excerpt_state,
            "bytes": 0,
            "over_limit": False,
            "limit": EXCERPT_LIMIT_BYTES,
        }
    try:
        items = json.loads(raw)
    except ValueError:
        items = {}
    total = 0
    if isinstance(items, dict):
        for value in items.values():
            if isinstance(value, str):
                total += len(value.encode("utf-8"))
    return {
        "state": snapshot.excerpt_state,
        "bytes": total,
        "over_limit": total > EXCERPT_LIMIT_BYTES,
        "limit": EXCERPT_LIMIT_BYTES,
    }


def cleanup_snapshots(session: Session) -> int:
    """启动时的统一入口：只做过期摘录降级，不删快照行。

    与 `ledger_sync.cleanup_old_jobs` 的区别：那边删的是可重跑的任务记录，
    这边删了就无法审计，所以永不删除快照本体。
    """
    try:
        return purge_expired_excerpts(session)
    except Exception:  # noqa: BLE001 - 清理失败不能阻断应用启动
        logger.exception("snapshot excerpt retention failed")
        return 0