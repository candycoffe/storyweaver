"""按项目归属计数，涵盖交互请求、后台任务及重试。"""

from sqlalchemy import Integer, cast, delete, select
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import session_factory_for
from app.errors import AppError
from app.models import AppConfig, Project, User, utc_now_iso


def _take(session: Session, key: str, limit: int, scope: str) -> None:
    if limit <= 0:
        return
    count = cast(AppConfig.value, Integer)
    statement = insert(AppConfig).values(key=key, value="1").on_conflict_do_update(
        index_elements=[AppConfig.key],
        set_={"value": count + 1},
        where=count < limit,
    )
    if session.execute(statement).rowcount != 1:
        raise AppError(
            429, "AI_DAILY_LIMIT",
            f"{scope}今日模型调用额度已用完，UTC 00:00 重置。仍可手动编辑和保存正文。",
        )


def reserve_call(session: Session, project_id: str | None) -> None:
    """取得并发槽后、调用模型前扣次。个人和全站同进同退，不提交业务事务。"""
    settings = get_settings()
    if settings.auth_mode != "multi_user":
        return
    limits = {"guest": settings.ai_guest_daily_calls, "member": settings.ai_member_daily_calls}
    site = settings.ai_site_daily_calls
    if site <= 0 and max(limits.values()) <= 0:
        return

    day = utc_now_iso()[:10]
    prefix = f"ai-calls:{day}:"
    with session_factory_for(session).begin() as db:
        if max(limits.values()) > 0:
            owner = db.execute(
                select(User.id, User.role)
                .join(Project, Project.user_id == User.id)
                .where(Project.id == project_id)
            ).one_or_none()
            if owner is None:
                raise AppError(404, "PROJECT_NOT_FOUND", "找不到项目所属账号")
            _take(db, prefix + owner.id, limits.get(owner.role, 0), "该账号")
        _take(db, prefix + "site", site, "全站")
        # 计数只保留当天；范围条件使用主键索引，不扫描其他应用配置。
        db.execute(delete(AppConfig).where(
            AppConfig.key >= "ai-calls:", AppConfig.key < prefix
        ))
