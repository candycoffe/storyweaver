"""账号 API：注册 / 登录 / 游客 / 登出 / 我是谁 + 站点公开信息。"""

from __future__ import annotations

import re
import secrets

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session
from sqlalchemy.exc import IntegrityError

from app.config import get_settings
from app.db import get_db
from app.errors import AppError
from app.models import AppConfig
from app.services import accounts

router = APIRouter(prefix="/auth", tags=["auth"])

_USERNAME_RE = re.compile(r"^[A-Za-z0-9_\-\u4e00-\u9fa5]{2,20}$")


class UserRead(BaseModel):
    id: str
    username: str
    display_name: str
    role: str
    status: str


class SitePublicRead(BaseModel):
    auth_mode: str
    site_title: str
    announcement: str
    registration_enabled: bool
    guest_enabled: bool


class MeRead(BaseModel):
    auth_mode: str
    user: UserRead | None
    site: SitePublicRead
    storage_instance: str | None = None


class RegisterRequest(BaseModel):
    username: str = Field(min_length=1, max_length=40)
    password: str = Field(min_length=6, max_length=128)
    display_name: str | None = Field(default=None, max_length=40)


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=40)
    password: str = Field(min_length=1, max_length=128)


def _user_read(user: accounts.CurrentUser) -> UserRead:
    return UserRead(
        id=user.id,
        username=user.username,
        display_name=user.display_name,
        role=user.role,
        status=user.status,
    )


def _site_read(session: Session) -> SitePublicRead:
    info = accounts.site_settings(session)
    return SitePublicRead(
        auth_mode="multi_user" if accounts.is_multi_user() else "local",
        site_title=str(info["site_title"]),
        announcement=str(info["announcement"]),
        registration_enabled=bool(info["registration_enabled"]),
        guest_enabled=bool(info["guest_enabled"]),
    )


def _set_session_cookie(response: Response, token: str) -> None:
    settings = get_settings()
    max_age = max(1, int(settings.session_ttl_days)) * 86400
    response.set_cookie(
        accounts.SESSION_COOKIE,
        token,
        max_age=max_age,
        httponly=True,
        samesite="lax",
        # 公网 HTTPS 置 STORYWEAVER_AUTH_COOKIE_SECURE=true；本地 http 必须
        # 保持 false，否则浏览器不回传会话，登录会「成功但仍是游客」。
        secure=settings.auth_cookie_secure,
        path="/",
    )


@router.get("/site", response_model=SitePublicRead)
def site_info(session: Session = Depends(get_db)) -> SitePublicRead:
    """登录页需要的信息：是否开放注册 / 游客、站点标题与公告。"""
    return _site_read(session)


def _storage_instance(session: Session) -> str:
    """Stable per-server database ID. No secrets, no account data; never in project archive."""
    key = "browser_storage_instance:v1"
    row = session.get(AppConfig, key)
    if row is not None:
        return row.value
    candidate = secrets.token_hex(16)
    try:
        session.add(AppConfig(key=key, value=candidate))
        session.commit()
        return candidate
    except IntegrityError:
        # Another tab/worker initialized it simultaneously.
        session.rollback()
        row = session.get(AppConfig, key)
        if row is None:
            raise
        return row.value


@router.get("/me", response_model=MeRead)
def me(
    request: Request,
    session: Session = Depends(get_db),
) -> MeRead:
    """当前身份。未登录时 user 为 null，而不是 401——登录页据此渲染。"""
    token = request.cookies.get(accounts.SESSION_COOKIE)
    current = accounts.as_current(accounts.resolve_session(session, token))
    if not accounts.is_multi_user():
        current = accounts.LOCAL_USER
    return MeRead(
        auth_mode="multi_user" if accounts.is_multi_user() else "local",
        user=_user_read(current) if current else None,
        site=_site_read(session),
        storage_instance=_storage_instance(session) if current else None,
    )


@router.post("/register", response_model=UserRead, status_code=201)
def register(
    payload: RegisterRequest,
    response: Response,
    session: Session = Depends(get_db),
) -> UserRead:
    if not accounts.is_multi_user():
        raise AppError(400, "AUTH_LOCAL_MODE", "当前是本地模式，无需注册")
    info = accounts.site_settings(session)
    if not info["registration_enabled"]:
        raise AppError(403, "AUTH_REGISTRATION_DISABLED", "站点暂未开放注册")

    username = accounts.normalize_username(payload.username)
    if not _USERNAME_RE.match(username):
        raise AppError(
            422,
            "AUTH_USERNAME_INVALID",
            "用户名 2-20 位，可用中英文、数字、下划线与短横线",
        )
    if accounts.find_user(session, username) is not None:
        raise AppError(409, "AUTH_USERNAME_TAKEN", "这个用户名已经被注册")

    user = accounts.create_user(
        session,
        username=username,
        password=payload.password,
        role="member",
        display_name=payload.display_name,
    )
    token = accounts.create_session(session, user)
    session.commit()
    _set_session_cookie(response, token)
    current = accounts.as_current(user)
    assert current is not None
    return _user_read(current)


@router.post("/login", response_model=UserRead)
def login(
    payload: LoginRequest,
    response: Response,
    session: Session = Depends(get_db),
) -> UserRead:
    if not accounts.is_multi_user():
        raise AppError(400, "AUTH_LOCAL_MODE", "当前是本地模式，无需登录")
    user = accounts.authenticate(session, payload.username, payload.password)
    if user is None:
        # 不区分「用户不存在」与「密码错误」，避免账号枚举。
        raise AppError(401, "AUTH_BAD_CREDENTIALS", "用户名或密码不正确")
    token = accounts.create_session(session, user)
    session.commit()
    _set_session_cookie(response, token)
    current = accounts.as_current(user)
    assert current is not None
    return _user_read(current)


@router.post("/guest", response_model=UserRead)
def guest(
    response: Response, session: Session = Depends(get_db)
) -> UserRead:
    """一键游客：生成一次性账号，拥有独立的项目空间。"""
    if not accounts.is_multi_user():
        raise AppError(400, "AUTH_LOCAL_MODE", "当前是本地模式，无需登录")
    info = accounts.site_settings(session)
    if not info["guest_enabled"]:
        raise AppError(403, "AUTH_GUEST_DISABLED", "站点暂未开放游客体验")

    username = f"guest-{secrets.token_hex(4)}"
    user = accounts.create_user(
        session,
        username=username,
        password="",
        role="guest",
        display_name="游客",
    )
    token = accounts.create_session(session, user)
    session.commit()
    _set_session_cookie(response, token)
    current = accounts.as_current(user)
    assert current is not None
    return _user_read(current)


@router.post("/logout", status_code=204)
def logout(
    request: Request, response: Response, session: Session = Depends(get_db)
) -> Response:
    accounts.revoke_session(session, request.cookies.get(accounts.SESSION_COOKIE))
    response.delete_cookie(accounts.SESSION_COOKIE, path="/")
    response.status_code = 204
    return response
