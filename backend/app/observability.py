"""请求追踪与进程内指标。

三件事：

1. 每个请求一个 `X-Request-ID`：请求头里有且格式合法就沿用，否则生成；
   响应头带回，日志里带上。出错时按这个 id 能把访问日志和它触发的
   `llm_calls` 对上。
2. 一行 JSON 访问日志：方法、路径、状态、耗时、项目 id、用户。**不记**
   query string 与请求体，避免把正文、token 或搜索词写进日志。
3. 进程内计数与延迟分位，供管理页「运行状态」读取。注意这是单进程口径：
   多 worker 时每个进程各算各的，跨进程的延迟分布要看 `llm_calls`。

为什么是纯 ASGI 中间件而不是 `BaseHTTPMiddleware`：SSE 是逐块 `send` 的，
后者会把响应包进额外任务；这里只包 `send` 加一个响应头，不改 body、不缓冲，
流式响应不受影响。
"""

from __future__ import annotations

import json
import logging
import math
import os
import re
import time
import uuid
from collections import deque
from contextvars import ContextVar
from datetime import datetime, timezone
from threading import Lock

from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.config import get_settings

REQUEST_ID_HEADER = "x-request-id"
REQUEST_ID_STATE_KEY = "request_id"
_MAX_REQUEST_ID = 64

_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
_PROJECT_RE = re.compile(r"^/api/v1/projects/([0-9a-fA-F-]{36})")

logger = logging.getLogger("app.access")

# 请求上下文里的 id：业务代码可以用 current_request_id() 取到并写进自己的日志。
request_id_var: ContextVar[str | None] = ContextVar("request_id", default=None)


def current_request_id() -> str | None:
    """当前请求的 id；在请求上下文之外调用返回 None。"""
    return request_id_var.get()


def _now_iso() -> str:
    return (
        datetime.now(timezone.utc)
        .replace(microsecond=0)
        .isoformat()
        .replace("+00:00", "Z")
    )


def percentile(values: list[int], pct: int) -> int | None:
    """最近秩法取分位；样本为空返回 None。

    刻意不插值：整数毫秒的 p95 用最近秩更容易解释，也不会在只有一两个
    样本时给出「p95 = 0ms」这种看起来更好的假象。
    """
    if not values:
        return None
    if len(values) == 1:
        return values[0]
    rank = math.ceil(pct / 100 * len(values))
    return values[min(max(rank, 1), len(values)) - 1]


class ProcessMetrics:
    """进程内请求计数与延迟样本（有上限，避免内存随运行时间增长）。"""

    def __init__(self, max_samples: int = 2000) -> None:
        self.started_at = _now_iso()
        self._started_monotonic = time.monotonic()
        self._lock = Lock()
        self._durations: deque[int] = deque(maxlen=max_samples)
        self.requests_total = 0
        self.server_errors = 0

    def record(self, status_code: int, duration_ms: int) -> None:
        with self._lock:
            self.requests_total += 1
            if status_code >= 500:
                self.server_errors += 1
            self._durations.append(duration_ms)

    def snapshot(self) -> dict[str, object]:
        with self._lock:
            durations = sorted(self._durations)
            requests_total = self.requests_total
            server_errors = self.server_errors
        return {
            # 进程 id：多 worker 时用来确认请求落在哪个进程（也是单进程口径的
            # 直接证据）。每个 worker 各有一份 ProcessMetrics。
            "pid": os.getpid(),
            "started_at": self.started_at,
            "uptime_seconds": int(time.monotonic() - self._started_monotonic),
            "requests_total": requests_total,
            "server_errors": server_errors,
            "sample_size": len(durations),
            "p50_ms": percentile(durations, 50),
            "p95_ms": percentile(durations, 95),
        }


metrics = ProcessMetrics()


def ensure_access_logger() -> None:
    """给 `app.access` 挂一个只输出消息本身的 handler。

    不用 `logging.basicConfig`：那会把 root 上的第三方日志一起改掉。这里只
    管自己的 logger，并且 propagate=False，避免 uvicorn 再格式化一遍。
    """
    if logger.handlers:
        return
    handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter("%(message)s"))
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    logger.propagate = False


def _header(scope: Scope, name: str) -> str | None:
    wanted = name.lower().encode("latin-1")
    for key, value in scope.get("headers", []):
        if key == wanted:
            return value.decode("latin-1")
    return None


def _clean_request_id(value: str | None) -> str | None:
    """只接受安全字符与 64 字符以内；否则当作没提供，避免日志注入。"""
    if not value:
        return None
    value = value.strip()
    if len(value) > _MAX_REQUEST_ID or not _REQUEST_ID_RE.match(value):
        return None
    return value


def _project_id(path: str) -> str | None:
    match = _PROJECT_RE.match(path)
    return match.group(1) if match else None


def _log_request(scope: Scope, status_code: int, duration_ms: int, rid: str) -> None:
    if not get_settings().access_log_enabled:
        return
    state = scope.get("state") or {}
    user = state.get("user")
    payload = {
        "ts": _now_iso(),
        "event": "request",
        "request_id": rid,
        "method": scope.get("method"),
        "path": scope.get("path"),
        "status": status_code,
        "duration_ms": duration_ms,
        "project_id": _project_id(str(scope.get("path") or "")),
        "user": getattr(user, "username", None),
    }
    logger.info(json.dumps(payload, ensure_ascii=False, separators=(",", ":")))


class RequestContextMiddleware:
    """为每个 HTTP 请求分配 id、记录耗时，并在响应头带回。"""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        rid = _clean_request_id(_header(scope, REQUEST_ID_HEADER)) or uuid.uuid4().hex[:16]
        token = request_id_var.set(rid)
        state = scope.setdefault("state", {})
        state[REQUEST_ID_STATE_KEY] = rid

        started = time.perf_counter()
        status_code = 500

        async def send_wrapper(message: Message) -> None:
            nonlocal status_code
            if message["type"] == "http.response.start":
                status_code = int(message["status"])
                headers = MutableHeaders(scope=message)
                if REQUEST_ID_HEADER not in headers:
                    headers.append(REQUEST_ID_HEADER, rid)
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        finally:
            duration_ms = int((time.perf_counter() - started) * 1000)
            # 观测是旁路：记指标或写日志失败，不能让一个已经成功返回的
            # 请求变成异常。
            try:
                metrics.record(status_code, duration_ms)
                _log_request(scope, status_code, duration_ms, rid)
            except Exception:  # noqa: BLE001
                logger.exception("访问日志写入失败")
            request_id_var.reset(token)
