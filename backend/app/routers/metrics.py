"""Prometheus 文本指标（无第三方依赖）。

为什么单独一个端点而不是复用 /admin/metrics：Prometheus 抓取不带 Cookie，
用静态 Bearer token 更简单；没配 token 时端点直接 404，避免公网泄露内部数据。

刻意不写进 OpenAPI（include_in_schema=False）：它不是给前端调用的契约，
生成出来的 TS 类型里也不该出现。
"""

from __future__ import annotations

import secrets
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_db
from app.services import runtime_metrics

router = APIRouter(tags=["metrics"])


def _num(value: Any) -> str:
    """None 用 NaN：Prometheus 的 gauge 接受，图表上会断线而不是画成 0。"""
    return "NaN" if value is None else str(value)


def render(data: dict[str, Any]) -> str:
    process = data["process"]
    llm = data["llm"]
    jobs = data["ledger_jobs"]
    lines = [
        "# HELP storyweaver_requests_total HTTP requests handled by this process.",
        "# TYPE storyweaver_requests_total counter",
        f"storyweaver_requests_total {process['requests_total']}",
        "# HELP storyweaver_server_errors_total Responses with status >= 500.",
        "# TYPE storyweaver_server_errors_total counter",
        f"storyweaver_server_errors_total {process['server_errors']}",
        "# HELP storyweaver_uptime_seconds Seconds since this process started.",
        "# TYPE storyweaver_uptime_seconds gauge",
        f"storyweaver_uptime_seconds {process['uptime_seconds']}",
        "# HELP storyweaver_process_pid Worker process id (single-process metric).",
        "# TYPE storyweaver_process_pid gauge",
        f"storyweaver_process_pid {process['pid']}",
        "# HELP storyweaver_request_duration_ms Request latency quantiles (this process).",
        "# TYPE storyweaver_request_duration_ms gauge",
        'storyweaver_request_duration_ms{quantile="0.5"} '
        f"{_num(process['p50_ms'])}",
        'storyweaver_request_duration_ms{quantile="0.95"} '
        f"{_num(process['p95_ms'])}",
        "# HELP storyweaver_llm_calls_total Model calls in the rolling window.",
        "# TYPE storyweaver_llm_calls_total gauge",
        f"storyweaver_llm_calls_total {llm['calls']}",
        "# HELP storyweaver_llm_call_failures Model calls that ended in error.",
        "# TYPE storyweaver_llm_call_failures gauge",
        f"storyweaver_llm_call_failures {llm['failed']}",
        "# HELP storyweaver_llm_tokens_total Tokens consumed in the window.",
        "# TYPE storyweaver_llm_tokens_total gauge",
        f'storyweaver_llm_tokens_total{{kind="prompt"}} {llm["prompt_tokens"]}',
        f'storyweaver_llm_tokens_total{{kind="completion"}} {llm["completion_tokens"]}',
        "# HELP storyweaver_llm_latency_ms Model-call latency quantiles (24h).",
        "# TYPE storyweaver_llm_latency_ms gauge",
        'storyweaver_llm_latency_ms{quantile="0.5"} '
        f"{_num(llm['latency_p50_ms'])}",
        'storyweaver_llm_latency_ms{quantile="0.95"} '
        f"{_num(llm['latency_p95_ms'])}",
        "# HELP storyweaver_ledger_jobs Ledger sync jobs by status.",
        "# TYPE storyweaver_ledger_jobs gauge",
    ]
    for status, count in jobs.items():
        lines.append(f'storyweaver_ledger_jobs{{status="{status}"}} {count}')
    return "\n".join(lines) + "\n"


@router.get("/metrics", include_in_schema=False)
def metrics(request: Request, session: Session = Depends(get_db)) -> Response:
    """Prometheus 抓取端点；未配置 METRICS_TOKEN 时返回 404。"""
    token = get_settings().metrics_token
    if not token:
        raise HTTPException(status_code=404)

    header = request.headers.get("authorization", "")
    # compare_digest：避免按字符提前返回带来的时序侧信道。
    # 转成 bytes 再比：secrets.compare_digest 对含非 ASCII 的 str 会抛
    # TypeError（token 配成中文时每次抓取都 500），bytes 比较没有这个限制。
    actual = header.encode("utf-8", "surrogateescape")
    expected = f"Bearer {token}".encode("utf-8", "surrogateescape")
    if not secrets.compare_digest(actual, expected):
        return Response(
            status_code=401, headers={"WWW-Authenticate": "Bearer"}
        )

    body = render(runtime_metrics.collect(session))
    return Response(
        content=body,
        media_type="text/plain; version=0.0.4; charset=utf-8",
    )
