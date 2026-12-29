"""多用户访问守卫（ASGI 中间件）。

为什么用中间件而不是在每个路由里加依赖：项目、节点、分镜、台账、Agent、
附件共 18 个 router，每个都有各自的 _get_xxx_or_404 副本。逐个加检查
既容易漏，也会让 900 多条既有测试到处需要改签名。这里只在
auth_mode=multi_user 时启用，按 URL 形状解析「这个请求访问的是哪个项目」，
一处判断归属；local 模式直接放行，V1 行为零变化。

判断顺序是「先认证、再归属」：没有会话一律 401（/auth/* 与 /admin/* 除外，
后者由 require_admin 自己把关）；有会话但项目不属于自己时返回 404 而不是
403，避免把「别人的项目存在」这件事泄露出去。
"""

from __future__ import annotations

import re

from fastapi import Request
from fastapi.responses import JSONResponse

from app.config import get_settings
from app.db import SessionLocal
from app.models import Node, Project, Shot, ShotPlanJob
from app.services import accounts, author_preferences

# 测试可替换成临时库的 session factory。
session_factory = SessionLocal

_PUBLIC_PATHS = {
    "/api/v1/health",
    "/api/v1/health/live",
    "/api/v1/health/ready",
    # Prometheus 抓取不带 Cookie，端点用静态 Bearer token 自己把关；
    # 未配置 token 时返回 404。
    "/api/v1/metrics",
    "/api/v1/config",
    "/api/v1/style-options",
    "/api/v1/openapi.json",
    "/api/v1/docs",
    "/api/v1/redoc",
}
_PUBLIC_PREFIXES = ("/api/v1/auth/", "/api/v1/admin/")

_PROJECT_RE = re.compile(r"^/api/v1/projects/([^/]+)(?:/|$)")
_NODE_RE = re.compile(r"^/api/v1/nodes/([^/]+)(?:/|$)")
_SHOT_RE = re.compile(r"^/api/v1/shots/([^/]+)(?:/|$)")
_SHOT_JOB_RE = re.compile(r"^/api/v1/shots-jobs/([^/]+)(?:/|$)")
_UPLOAD_RE = re.compile(r"^/uploads/([^/]+)/")


def _error(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(
        status_code=status,
        content={
            "error": {
                "code": code,
                "message": message,
                "retryable": False,
            }
        },
    )


def _project_id_for(session, path: str) -> str | None:
    match = _PROJECT_RE.match(path) or _UPLOAD_RE.match(path)
    if match:
        return match.group(1)
    match = _NODE_RE.match(path)
    if match:
        node = session.get(Node, match.group(1))
        return node.project_id if node is not None else None
    match = _SHOT_RE.match(path)
    if match:
        shot = session.get(Shot, match.group(1))
        return shot.project_id if shot is not None else None
    match = _SHOT_JOB_RE.match(path)
    if match:
        job = session.get(ShotPlanJob, match.group(1))
        return job.project_id if job is not None else None
    return None


def _may_access(project: Project, user: accounts.CurrentUser) -> bool:
    if user.role == "admin":
        return True
    return project.user_id is not None and project.user_id == user.id


async def auth_guard(request: Request, call_next):
    if get_settings().auth_mode != "multi_user":
        marker = author_preferences.actor.set(author_preferences.owner(accounts.LOCAL_USER))
        try:
            return await call_next(request)
        finally:
            author_preferences.actor.reset(marker)

    path = request.url.path
    if path in _PUBLIC_PATHS or path.startswith(_PUBLIC_PREFIXES):
        return await call_next(request)
    is_api = path.startswith("/api/v1/")
    is_upload = path.startswith("/uploads/")
    if not (is_api or is_upload):
        # 前端静态页与 SPA 回退：由前端路由守卫处理，不在中间件拦。
        return await call_next(request)

    token = request.cookies.get(accounts.SESSION_COOKIE)
    with session_factory() as session:
        current = accounts.as_current(accounts.resolve_session(session, token))
        if current is None:
            return _error(401, "AUTH_REQUIRED", "请先登录")
        request.state.user = current

        project_id = _project_id_for(session, path)
        if project_id is not None:
            project = session.get(Project, project_id)
            if project is None:
                return _error(404, "PROJECT_NOT_FOUND", "项目不存在")
            if not _may_access(project, current):
                return _error(404, "PROJECT_NOT_FOUND", "项目不存在")

    marker = author_preferences.actor.set(author_preferences.owner(current))
    try:
        return await call_next(request)
    finally:
        author_preferences.actor.reset(marker)
