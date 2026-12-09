"""请求级身份依赖（V2 多用户）。"""

from __future__ import annotations

from fastapi import Depends, Request
from sqlalchemy.orm import Session

from app.db import get_db
from app.errors import AppError
from app.services import accounts


def get_current_user(
    request: Request, session: Session = Depends(get_db)
) -> accounts.CurrentUser:
    """当前用户。

    - auth_mode=local：固定返回本地管理员，不读 Cookie（V1 行为不变）；
    - multi_user：必须带有效会话，否则 401。
    """
    if not accounts.is_multi_user():
        return accounts.LOCAL_USER
    token = request.cookies.get(accounts.SESSION_COOKIE)
    current = accounts.as_current(accounts.resolve_session(session, token))
    if current is None:
        raise AppError(401, "AUTH_REQUIRED", "请先登录")
    return current


def optional_user(
    request: Request, session: Session = Depends(get_db)
) -> accounts.CurrentUser | None:
    """可选的当前用户；未登录返回 None 而不是 401（登录页用）。"""
    if not accounts.is_multi_user():
        return accounts.LOCAL_USER
    token = request.cookies.get(accounts.SESSION_COOKIE)
    return accounts.as_current(accounts.resolve_session(session, token))


def require_admin(
    user: accounts.CurrentUser = Depends(get_current_user),
) -> accounts.CurrentUser:
    if not user.is_admin:
        raise AppError(403, "ADMIN_REQUIRED", "需要管理员权限")
    return user
