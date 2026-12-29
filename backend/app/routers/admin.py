"""管理员 API：账号管理、全部项目、站点设置、概览统计。

所有端点都经 require_admin；local 模式下当前用户是本地管理员，
因此管理页在本地也能打开（只是通常没有其他账号可管）。
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, Query, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_db
from app.deps import require_admin
from app.errors import AppError
from app.models import Node, Project, Shot, User
from app.services import accounts, attachments, runtime_metrics

logger = logging.getLogger(__name__)

# 管理员鉴权挂在 router 上，而不是逐个端点声明：漏一个就是「所有人可读」。
# auth_guard 对 /api/v1/admin/ 是直接放行的，所以这里是唯一的把关点。
router = APIRouter(
    prefix="/admin",
    tags=["admin"],
    dependencies=[Depends(require_admin)],
)


class OverviewRead(BaseModel):
    users_total: int
    members: int
    guests: int
    admins: int
    disabled: int
    projects_total: int
    nodes_total: int
    shots_total: int
    site_title: str


class AdminUserRead(BaseModel):
    id: str
    username: str
    display_name: str
    role: str
    status: str
    created_at: str
    last_login_at: str | None
    project_count: int


class AdminUserUpdate(BaseModel):
    display_name: str | None = Field(default=None, max_length=40)
    role: str | None = None
    status: str | None = None
    # 传了新密码就重置；不传或空串表示不改。
    password: str | None = Field(default=None, min_length=6, max_length=128)


class AdminProjectRead(BaseModel):
    id: str
    title: str
    owner_id: str | None
    owner_username: str | None
    owner_role: str | None
    status: str
    work_type: str
    updated_at: str
    created_at: str


class TransferRequest(BaseModel):
    user_id: str


class SiteSettingsRead(BaseModel):
    site_title: str
    announcement: str
    registration_enabled: bool
    guest_enabled: bool


class SiteSettingsUpdate(BaseModel):
    site_title: str | None = Field(default=None, max_length=60)
    announcement: str | None = Field(default=None, max_length=500)
    registration_enabled: bool | None = None
    guest_enabled: bool | None = None


class ProcessMetricsRead(BaseModel):
    pid: int
    started_at: str
    uptime_seconds: int
    requests_total: int
    server_errors: int
    sample_size: int
    p50_ms: int | None
    p95_ms: int | None


class LLMMetricsRead(BaseModel):
    window_hours: int
    calls: int
    succeeded: int
    failed: int
    prompt_tokens: int
    completion_tokens: int
    cost_estimate: float
    latency_p50_ms: int | None
    latency_p95_ms: int | None


class JobMetricsRead(BaseModel):
    pending: int
    running: int
    failed: int
    partial: int
    succeeded: int


class MetricsRead(BaseModel):
    """管理页「运行状态」。进程内指标与模型调用分开看。"""

    process: ProcessMetricsRead
    llm: LLMMetricsRead
    ledger_jobs: JobMetricsRead


def _count(session: Session, model: type, *where: object) -> int:
    stmt = select(func.count()).select_from(model)
    for clause in where:
        stmt = stmt.where(clause)
    return int(session.scalar(stmt) or 0)


@router.get("/overview", response_model=OverviewRead)
def overview(session: Session = Depends(get_db)) -> OverviewRead:
    info = accounts.site_settings(session)
    return OverviewRead(
        users_total=_count(session, User),
        members=_count(session, User, User.role == "member"),
        guests=_count(session, User, User.role == "guest"),
        admins=_count(session, User, User.role == "admin"),
        disabled=_count(session, User, User.status == "disabled"),
        projects_total=_count(session, Project),
        nodes_total=_count(session, Node),
        shots_total=_count(session, Shot),
        site_title=str(info["site_title"]),
    )


@router.get("/metrics", response_model=MetricsRead)
def metrics(session: Session = Depends(get_db)) -> MetricsRead:
    """运行状态：本进程请求指标 + 最近 24 小时模型调用 + 台账任务队列。

    计算在 services/runtime_metrics 里；Prometheus 端点复用同一份，避免
    「24 小时窗口 / 分位算法」两处各写一遍后漂移。
    """
    data = runtime_metrics.collect(session)
    return MetricsRead(
        process=ProcessMetricsRead(**data["process"]),
        llm=LLMMetricsRead(**data["llm"]),
        ledger_jobs=JobMetricsRead(**data["ledger_jobs"]),
    )


@router.get("/users", response_model=list[AdminUserRead])
def list_users(
    q: str | None = None,
    role: str | None = None,
    session: Session = Depends(get_db),
) -> list[AdminUserRead]:
    counts = accounts.project_counts_by_user(session)
    stmt = select(User).order_by(User.created_at.desc())
    if role in ("admin", "member", "guest"):
        stmt = stmt.where(User.role == role)
    users = session.scalars(stmt).all()
    keyword = (q or "").strip().casefold()
    items: list[AdminUserRead] = []
    for user in users:
        if keyword and keyword not in (
            f"{user.username} {user.display_name or ''}".casefold()
        ):
            continue
        items.append(
            AdminUserRead(
                id=user.id,
                username=user.username,
                display_name=user.display_name or user.username,
                role=user.role,
                status=user.status,
                created_at=user.created_at,
                last_login_at=user.last_login_at,
                project_count=counts.get(user.id, 0),
            )
        )
    return items


@router.patch("/users/{user_id}", response_model=AdminUserRead)
def update_user(
    user_id: str,
    payload: AdminUserUpdate,
    admin: accounts.CurrentUser = Depends(require_admin),
    session: Session = Depends(get_db),
) -> AdminUserRead:
    user = session.get(User, user_id)
    if user is None:
        raise AppError(404, "USER_NOT_FOUND", "账号不存在")

    if payload.role is not None:
        if payload.role not in ("admin", "member", "guest"):
            raise AppError(422, "USER_ROLE_INVALID", "角色只能是 admin / member / guest")
        if user.id == admin.id and payload.role != "admin":
            raise AppError(422, "USER_SELF_DEMOTE", "不能取消自己的管理员身份")
        user.role = payload.role
    if payload.status is not None:
        if payload.status not in ("active", "disabled"):
            raise AppError(422, "USER_STATUS_INVALID", "状态只能是 active / disabled")
        if user.id == admin.id and payload.status != "active":
            raise AppError(422, "USER_SELF_DISABLE", "不能停用自己的账号")
        user.status = payload.status
        if payload.status == "disabled":
            accounts.revoke_all_sessions(session, user.id)
    if payload.display_name is not None:
        user.display_name = payload.display_name.strip() or None
    if payload.password:
        user.password_hash = accounts.hash_password(payload.password)
        accounts.revoke_all_sessions(session, user.id)

    session.commit()
    counts = accounts.project_counts_by_user(session)
    return AdminUserRead(
        id=user.id,
        username=user.username,
        display_name=user.display_name or user.username,
        role=user.role,
        status=user.status,
        created_at=user.created_at,
        last_login_at=user.last_login_at,
        project_count=counts.get(user.id, 0),
    )


@router.delete("/users/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_user(
    user_id: str,
    admin: accounts.CurrentUser = Depends(require_admin),
    session: Session = Depends(get_db),
) -> Response:
    """删除账号：作品不删，先转交当前管理员。"""
    user = session.get(User, user_id)
    if user is None:
        raise AppError(404, "USER_NOT_FOUND", "账号不存在")
    if user.id == admin.id:
        raise AppError(422, "USER_SELF_DELETE", "不能删除自己的账号")

    session.execute(
        Project.__table__.update()
        .where(Project.user_id == user.id)
        .values(user_id=admin.id if admin.id != accounts.LOCAL_USER_ID else None)
    )
    # 会话由外键 ON DELETE CASCADE 一并清理。这里不先手动删：同一事务里
    # 删两次会触发 SQLAlchemy 的 confirm_deleted_rows 警告（期望删 1 行、
    # 实际 0 行），而结果是一样的。
    from app.services.author_preferences import purge_account
    purge_account(session, user.id)
    session.delete(user)
    session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/projects", response_model=list[AdminProjectRead])
def list_all_projects(
    q: str | None = None,
    owner_id: str | None = None,
    session: Session = Depends(get_db),
) -> list[AdminProjectRead]:
    stmt = (
        select(Project, User)
        .outerjoin(User, User.id == Project.user_id)
        .order_by(Project.updated_at.desc())
    )
    if owner_id:
        stmt = stmt.where(Project.user_id == owner_id)
    keyword = (q or "").strip().casefold()
    items: list[AdminProjectRead] = []
    for project, owner in session.execute(stmt).all():
        if keyword and keyword not in (
            f"{project.title} {owner.username if owner else ''}".casefold()
        ):
            continue
        items.append(
            AdminProjectRead(
                id=project.id,
                title=project.title,
                owner_id=project.user_id,
                owner_username=owner.username if owner else None,
                owner_role=owner.role if owner else None,
                status=project.status or "writing",
                work_type=project.work_type or "",
                updated_at=project.updated_at,
                created_at=project.created_at,
            )
        )
    return items


@router.delete("/projects/{project_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_project(
    project_id: str, session: Session = Depends(get_db)
) -> Response:
    project = session.get(Project, project_id)
    if project is None:
        raise AppError(404, "PROJECT_NOT_FOUND", "项目不存在")
    session.delete(project)
    session.commit()
    if not attachments.remove_project_dir(project_id):
        logger.info("项目 %s 的附件目录未清理（目录不存在或删除失败）", project_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/projects/{project_id}/transfer", response_model=AdminProjectRead)
def transfer_project(
    project_id: str,
    payload: TransferRequest,
    session: Session = Depends(get_db),
) -> AdminProjectRead:
    project = session.get(Project, project_id)
    if project is None:
        raise AppError(404, "PROJECT_NOT_FOUND", "项目不存在")
    owner = session.get(User, payload.user_id)
    if owner is None:
        raise AppError(404, "USER_NOT_FOUND", "目标账号不存在")
    project.user_id = owner.id
    session.commit()
    return AdminProjectRead(
        id=project.id,
        title=project.title,
        owner_id=owner.id,
        owner_username=owner.username,
        owner_role=owner.role,
        status=project.status or "writing",
        work_type=project.work_type or "",
        updated_at=project.updated_at,
        created_at=project.created_at,
    )


@router.get("/site", response_model=SiteSettingsRead)
def get_site(session: Session = Depends(get_db)) -> SiteSettingsRead:
    info = accounts.site_settings(session)
    return SiteSettingsRead(
        site_title=str(info["site_title"]),
        announcement=str(info["announcement"]),
        registration_enabled=bool(info["registration_enabled"]),
        guest_enabled=bool(info["guest_enabled"]),
    )


@router.put("/site", response_model=SiteSettingsRead)
def put_site(
    payload: SiteSettingsUpdate, session: Session = Depends(get_db)
) -> SiteSettingsRead:
    accounts.update_site_settings(session, payload.model_dump(exclude_unset=True))
    session.commit()
    return get_site(session)
