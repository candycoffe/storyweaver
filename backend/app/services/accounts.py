"""账号与会话（V2 多用户）。

设计取舍：

- **零新依赖**：密码散列用标准库 hashlib.scrypt（加盐），会话 token 用
  secrets.token_urlsafe，库里只存 SHA-256。没有 passlib / jwt / bcrypt。
- **会话可撤销**：数据库存会话行，管理员停用账号或删会话即立刻生效；
  纯 JWT 做不到「踢人」。
- **游客是真实用户行**：role=guest，有独立 id，因此项目归属、管理页统计
  与删除逻辑都不需要为游客开特例。
- **本地模式不受影响**：auth_mode=local 时当前用户是固定的 LOCAL_USER，
  不落库、不校验 Cookie，V1 的行为与全部既有测试保持不变。
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import AppConfig, Project, User, UserSession, utc_now_iso

SESSION_COOKIE = "sw_session"

# 本地模式的隐式用户：id 固定为 local，写项目时 accounts.owner_id() 返回 None。
LOCAL_USER_ID = "local"


@dataclass(frozen=True)
class CurrentUser:
    """请求上下文里的当前用户。

    不直接用 ORM User，是因为本地模式没有数据库行；两者共享同一组只读
    属性，路由层不需要判断来源。
    """

    id: str
    username: str
    display_name: str
    role: str
    status: str
    is_local: bool = False

    @property
    def is_admin(self) -> bool:
        return self.role == "admin"


LOCAL_USER = CurrentUser(
    id=LOCAL_USER_ID,
    username="local",
    display_name="本地用户",
    role="admin",
    status="active",
    is_local=True,
)


def is_multi_user() -> bool:
    return get_settings().auth_mode == "multi_user"


# --- 密码 -------------------------------------------------------------------

_SCRYPT_N = 2**14
_SCRYPT_R = 8
_SCRYPT_P = 1
_SCRYPT_DKLEN = 32


def hash_password(password: str) -> str:
    """scrypt 加盐散列，格式：scrypt$n$r$p$salt_hex$dk_hex。"""
    salt = secrets.token_bytes(16)
    derived = hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt,
        n=_SCRYPT_N,
        r=_SCRYPT_R,
        p=_SCRYPT_P,
        dklen=_SCRYPT_DKLEN,
    )
    return f"scrypt${_SCRYPT_N}${_SCRYPT_R}${_SCRYPT_P}${salt.hex()}${derived.hex()}"


def verify_password(password: str, encoded: str) -> bool:
    """校验密码；格式不认识或为空一律 False，不抛异常。"""
    if not password or not encoded:
        return False
    try:
        scheme, n_raw, r_raw, p_raw, salt_hex, dk_hex = encoded.split("$")
    except ValueError:
        return False
    if scheme != "scrypt":
        return False
    try:
        n, r, p = int(n_raw), int(r_raw), int(p_raw)
        salt = bytes.fromhex(salt_hex)
        expected = bytes.fromhex(dk_hex)
    except ValueError:
        return False
    try:
        actual = hashlib.scrypt(
            password.encode("utf-8"),
            salt=salt,
            n=n,
            r=r,
            p=p,
            dklen=len(expected),
        )
    except ValueError:
        return False
    return hmac.compare_digest(actual, expected)


def normalize_username(value: str) -> str:
    """用户名统一小写去空白；中文也允许（面试演示时更友好）。"""
    return (value or "").strip().lower()


# --- 用户 -------------------------------------------------------------------


def create_user(
    session: Session,
    *,
    username: str,
    password: str,
    role: str = "member",
    display_name: str | None = None,
) -> User:
    user = User(
        username=normalize_username(username),
        display_name=(display_name or "").strip() or None,
        password_hash=hash_password(password) if password else "",
        role=role,
        status="active",
    )
    session.add(user)
    session.flush()
    return user


def find_user(session: Session, username: str) -> User | None:
    return session.scalar(
        select(User).where(User.username == normalize_username(username))
    )


def authenticate(session: Session, username: str, password: str) -> User | None:
    user = find_user(session, username)
    if user is None:
        # 仍然跑一次散列，避免「账号不存在」与「密码错误」在耗时上可区分。
        verify_password(password, hash_password("dummy"))
        return None
    if user.status != "active":
        return None
    if not verify_password(password, user.password_hash):
        return None
    return user


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _parse_iso(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def create_session(session: Session, user: User) -> str:
    """创建会话，返回明文 token（只在这里出现一次）。"""
    token = secrets.token_urlsafe(32)
    ttl = max(1, int(get_settings().session_ttl_days))
    now = _utc_now()
    session.add(
        UserSession(
            user_id=user.id,
            token_hash=hashlib.sha256(token.encode("utf-8")).hexdigest(),
            created_at=now.replace(microsecond=0).isoformat().replace("+00:00", "Z"),
            last_seen_at=None,
            expires_at=(now + timedelta(days=ttl))
            .replace(microsecond=0)
            .isoformat()
            .replace("+00:00", "Z"),
        )
    )
    user.last_login_at = utc_now_iso()
    return token


def resolve_session(session: Session, token: str | None) -> User | None:
    """按 token 找用户；过期、停用、账号不存在都返回 None。"""
    if not token:
        return None
    token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
    row = session.scalar(
        select(UserSession).where(UserSession.token_hash == token_hash)
    )
    if row is None:
        return None
    expires = _parse_iso(row.expires_at)
    if expires is not None and expires <= _utc_now():
        session.delete(row)
        session.commit()
        return None
    user = session.get(User, row.user_id)
    if user is None or user.status != "active":
        return None
    # last_seen_at 只写不刷屏：同一分钟内不重复 UPDATE。
    now = _utc_now()
    previous = _parse_iso(row.last_seen_at)
    if previous is None or (now - previous).total_seconds() > 60:
        row.last_seen_at = now.replace(microsecond=0).isoformat().replace("+00:00", "Z")
        session.commit()
    return user


def revoke_session(session: Session, token: str | None) -> None:
    if not token:
        return
    token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
    row = session.scalar(
        select(UserSession).where(UserSession.token_hash == token_hash)
    )
    if row is not None:
        session.delete(row)
        session.commit()


def revoke_all_sessions(session: Session, user_id: str) -> int:
    rows = session.scalars(
        select(UserSession).where(UserSession.user_id == user_id)
    ).all()
    for row in rows:
        session.delete(row)
    return len(rows)


def cleanup_expired_sessions(session: Session) -> int:
    """删除过期会话；启动时跑一次即可，不需要后台任务。"""
    now = _utc_now().replace(microsecond=0).isoformat().replace("+00:00", "Z")
    rows = session.scalars(
        select(UserSession).where(UserSession.expires_at <= now)
    ).all()
    for row in rows:
        session.delete(row)
    if rows:
        session.commit()
    return len(rows)


def as_current(user: User | None) -> CurrentUser | None:
    if user is None:
        return None
    return CurrentUser(
        id=user.id,
        username=user.username,
        display_name=user.display_name or user.username,
        role=user.role,
        status=user.status,
    )


def owner_id(user: CurrentUser | None) -> str | None:
    """写项目时用的归属 id；本地模式返回 None（历史项目同样是 NULL）。"""
    if user is None or user.is_local:
        return None
    return user.id


# --- 站点设置 ---------------------------------------------------------------

SITE_REGISTRATION_KEY = "site.registration_enabled"
SITE_GUEST_KEY = "site.guest_enabled"
SITE_TITLE_KEY = "site.title"
SITE_ANNOUNCEMENT_KEY = "site.announcement"


def _get_config(session: Session, key: str) -> str | None:
    row = session.get(AppConfig, key)
    return row.value if row is not None else None


def _set_config(session: Session, key: str, value: str) -> None:
    row = session.get(AppConfig, key)
    if row is None:
        session.add(AppConfig(key=key, value=value))
    else:
        row.value = value


def site_settings(session: Session) -> dict[str, str | bool]:
    """站点开关与文案；缺省值来自 Settings，保证首次启动就有内容。"""
    settings = get_settings()
    return {
        "site_title": _get_config(session, SITE_TITLE_KEY)
        or settings.site_title,
        "announcement": _get_config(session, SITE_ANNOUNCEMENT_KEY) or "",
        "registration_enabled": (_get_config(session, SITE_REGISTRATION_KEY) or "1")
        == "1",
        "guest_enabled": (_get_config(session, SITE_GUEST_KEY) or "1") == "1",
    }


def update_site_settings(session: Session, payload: dict[str, object]) -> None:
    if "site_title" in payload and payload["site_title"] is not None:
        _set_config(session, SITE_TITLE_KEY, str(payload["site_title"]).strip())
    if "announcement" in payload and payload["announcement"] is not None:
        _set_config(
            session, SITE_ANNOUNCEMENT_KEY, str(payload["announcement"]).strip()
        )
    if "registration_enabled" in payload and payload["registration_enabled"] is not None:
        _set_config(
            session,
            SITE_REGISTRATION_KEY,
            "1" if payload["registration_enabled"] else "0",
        )
    if "guest_enabled" in payload and payload["guest_enabled"] is not None:
        _set_config(
            session, SITE_GUEST_KEY, "1" if payload["guest_enabled"] else "0"
        )


# --- 启动引导 ---------------------------------------------------------------


def bootstrap(session: Session) -> User | None:
    """multi_user 首次启动：建管理员、接管无主项目、清过期会话。

    返回管理员用户（local 模式返回 None）。幂等：已有管理员就什么都不做，
    只补站点设置的默认键。
    """
    settings = get_settings()
    # 站点设置键先落库，管理页读到的就是确定值。
    defaults = site_settings(session)
    if _get_config(session, SITE_TITLE_KEY) is None:
        _set_config(session, SITE_TITLE_KEY, str(defaults["site_title"]))
    if _get_config(session, SITE_REGISTRATION_KEY) is None:
        _set_config(session, SITE_REGISTRATION_KEY, "1")
    if _get_config(session, SITE_GUEST_KEY) is None:
        _set_config(session, SITE_GUEST_KEY, "1")
    session.commit()

    cleanup_expired_sessions(session)
    if not is_multi_user():
        return None

    admin = session.scalar(
        select(User).where(User.role == "admin").order_by(User.created_at)
    )
    if admin is None:
        username = normalize_username(settings.admin_username) or "admin"
        if find_user(session, username) is not None:
            username = f"{username}-admin"
        admin = create_user(
            session,
            username=username,
            password=settings.admin_password,
            role="admin",
            display_name="管理员",
        )
        session.commit()

    # 历史项目（含本地模式创建的）没有归属：全部划给管理员，
    # 否则多用户上线后它们在列表里「消失」。
    session.execute(
        update(Project).where(Project.user_id.is_(None)).values(user_id=admin.id)
    )
    session.commit()
    return admin


def project_counts_by_user(session: Session) -> dict[str, int]:
    rows = session.execute(
        select(Project.user_id, func.count(Project.id)).group_by(Project.user_id)
    ).all()
    return {str(user_id): int(count) for user_id, count in rows if user_id}
