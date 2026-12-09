"""运行指标：管理页 JSON 与 Prometheus 文本共用一份计算。

为什么单独成模块：管理页要 JSON、Prometheus 要文本，但「最近 24 小时的
调用数 / 延迟分位 / token」只能有一种算法。两处各写一遍迟早漂移。
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import observability
from app.models import LLMCall, LedgerSyncJob

WINDOW_HOURS = 24


def _since(hours: int) -> str:
    """ISO 8601 UTC，与 LLMCall.created_at 的存储格式一致（字典序可比）。"""
    return (
        (datetime.now(timezone.utc) - timedelta(hours=hours))
        .replace(microsecond=0)
        .isoformat()
        .replace("+00:00", "Z")
    )


def collect(session: Session, *, window_hours: int = WINDOW_HOURS) -> dict[str, Any]:
    """收集一次运行指标；进程内指标与数据库指标分开返回。"""
    rows = session.execute(
        select(
            LLMCall.status,
            LLMCall.latency_ms,
            LLMCall.prompt_tokens,
            LLMCall.completion_tokens,
            LLMCall.cost_estimate,
        ).where(LLMCall.created_at >= _since(window_hours))
    ).all()
    latencies = sorted(
        int(row.latency_ms) for row in rows if row.latency_ms is not None
    )
    succeeded = sum(1 for row in rows if row.status == "success")

    job_rows = session.execute(
        select(LedgerSyncJob.status, func.count()).group_by(LedgerSyncJob.status)
    ).all()
    jobs = {str(job_status): int(count) for job_status, count in job_rows}

    return {
        "process": observability.metrics.snapshot(),
        "llm": {
            "window_hours": window_hours,
            "calls": len(rows),
            "succeeded": succeeded,
            "failed": len(rows) - succeeded,
            "prompt_tokens": sum(int(row.prompt_tokens or 0) for row in rows),
            "completion_tokens": sum(int(row.completion_tokens or 0) for row in rows),
            "cost_estimate": round(
                sum(float(row.cost_estimate or 0.0) for row in rows), 4
            ),
            "latency_p50_ms": observability.percentile(latencies, 50),
            "latency_p95_ms": observability.percentile(latencies, 95),
        },
        "ledger_jobs": {
            "pending": jobs.get("pending", 0),
            "running": jobs.get("running", 0),
            "failed": jobs.get("failed", 0),
            "partial": jobs.get("partial", 0),
            "succeeded": jobs.get("succeeded", 0),
        },
    }
