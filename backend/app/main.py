"""故事编织机 FastAPI 入口。"""

import threading
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import APIRouter, Depends, FastAPI, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy.orm import Session
from starlette.exceptions import HTTPException as StarletteHTTPException

from app import auth_guard, observability
from app.agent import runtime as agent_runtime
from app.config import get_settings
from app.db import SessionLocal, get_db, init_db
from app.errors import (
    AppError,
    handle_app_error,
    handle_http_error,
    handle_validation_error,
)
from app.health import readiness
from app.routers import (
    admin,
    agent,
    agent_handoff,
    author_preferences,
    literary_review,
    auth,
    attachments,
    backup,
    beats,
    inspirations,
    storyline,
    summaries,
    text_import,
    export,
    ledger,
    metrics,
    outline,
    projects,
    search,
    settings,
    shots,
    style_options,
    tree,
)
from app.seed import seed_defaults
from app.services import (
    accounts,
    ai_cancel,
    ai_slots,
    ledger_sync,
    shot_plan_job,
    snapshot_retention,
)
from app.version import get_version


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    """启动时建表、补齐默认配置，并补跑遗留的台账同步任务。"""
    init_db()
    # 多 worker 的取消标记与 AI 槽位：单进程下行为不变。
    ai_cancel.configure(SessionLocal)
    ai_slots.configure(SessionLocal, get_settings().ai_max_concurrency)
    with SessionLocal() as session:
        seed_defaults(session)
        # V2 多用户：multi_user 首次启动建管理员、接管无主项目、清过期会话。
        accounts.bootstrap(session)
        pending_jobs = ledger_sync.recover_interrupted_jobs(session)
        ledger_sync.cleanup_old_jobs(session)
        # 方案 §4.6 / §9.2：快照摘录超过 90 天降为 hash-only。
        # 只清原文副本，保留 manifest 里的 hash 与 reason 骨架。
        snapshot_retention.cleanup_snapshots(session)
        # 12.15：拆镜任务也要补跑。中断时已落库的批次不重做，
        # 从 completed_batches 之后继续，避免生成重复镜头。
        pending_plans = shot_plan_job.recover_interrupted_jobs(session)
    agent.recover_runs_on_startup()
    if pending_jobs:
        # 模型调用可能较慢，放后台线程，避免阻塞应用启动。
        threading.Thread(
            target=ledger_sync.process_pending_jobs,
            args=(SessionLocal, pending_jobs),
            daemon=True,
            name="ledger-sync-recovery",
        ).start()
    for plan_id in pending_plans:
        threading.Thread(
            target=shot_plan_job.run_job,
            args=(plan_id, SessionLocal),
            daemon=True,
            name=f"shot-plan-recovery-{plan_id[:8]}",
        ).start()
    # 看门狗：周期把无心跳的 running 任务标 failed，避免永久卡死。
    stop_event = threading.Event()
    threading.Thread(
        target=ledger_sync.watchdog_loop,
        args=(SessionLocal, stop_event),
        daemon=True,
        name="ledger-sync-watchdog",
    ).start()
    threading.Thread(
        target=agent_runtime.watchdog_loop,
        args=(SessionLocal, stop_event),
        daemon=True,
        name="agent-watchdog",
    ).start()
    try:
        yield
    finally:
        stop_event.set()
        ledger_sync.shutdown_executor()
        shot_plan_job.shutdown_executor()


app = FastAPI(
    title="故事编织机 API",
    version=get_version(),
    openapi_url="/api/v1/openapi.json",
    docs_url="/api/v1/docs",
    redoc_url=None,
    lifespan=lifespan,
)

# V2 多用户守卫：auth_mode=local 时直接放行，不产生任何数据库开销。
app.middleware("http")(auth_guard.auth_guard)
# 请求追踪放在最外层：越权 401/404 也要有 request id 与耗时。纯 ASGI 实现
# （见 app/observability.py），只包 send，不缓冲 SSE。
app.add_middleware(observability.RequestContextMiddleware)
observability.ensure_access_logger()

app.add_exception_handler(AppError, handle_app_error)
app.add_exception_handler(RequestValidationError, handle_validation_error)
app.add_exception_handler(StarletteHTTPException, handle_http_error)

api = APIRouter(prefix="/api/v1")
api.include_router(auth.router)
api.include_router(author_preferences.router)
api.include_router(literary_review.router)
api.include_router(admin.router)
api.include_router(metrics.router)
api.include_router(projects.router)
api.include_router(style_options.router)
api.include_router(outline.router)
api.include_router(beats.router)
api.include_router(inspirations.router)
api.include_router(storyline.router)
api.include_router(summaries.router)
api.include_router(text_import.router)
api.include_router(tree.router)
api.include_router(settings.router)
api.include_router(attachments.router)
api.include_router(shots.router)
api.include_router(export.router)
api.include_router(ledger.router)
api.include_router(agent.router)
api.include_router(agent_handoff.router)
api.include_router(search.router)
api.include_router(backup.router)

_upload_dir = Path(get_settings().upload_dir)
_upload_dir.mkdir(parents=True, exist_ok=True)
app.mount("/uploads", StaticFiles(directory=_upload_dir), name="uploads")


@api.get("/health")
def health() -> dict[str, str]:
    """存活检查（兼容旧路径）：进程能响应即 200，不碰数据库。"""
    return {"status": "ok"}


@api.get("/health/live")
def health_live() -> dict[str, str]:
    """存活检查：只证明进程还能响应。"""
    return {"status": "ok"}


@api.get("/health/ready", response_model=None)
def health_ready(session: Session = Depends(get_db)) -> JSONResponse:
    """就绪检查：数据库、schema 版本、上传目录三项全过才 200。"""
    ok, payload = readiness(session)
    return JSONResponse(status_code=200 if ok else 503, content=payload)


@api.get("/config")
def config() -> dict[str, object]:
    """前端可读的模型配置（不返回 API Key）。"""
    settings = get_settings()
    return {
        "llm_provider": settings.llm_provider,
        "llm_model": settings.llm_model,
        "has_api_key": bool({
            "minimax": settings.minimax_api_key,
            "deepseek": settings.deepseek_api_key,
        }.get(settings.llm_provider.strip().lower())),
        "max_output_tokens": settings.max_output_tokens,
    }


app.include_router(api)

# 本地单端口模式：构建过前端后，FastAPI 直接托管 dist。
# 只有 dist/index.html 存在时才注册，未构建时仍可用 Vite 开发服务器。
_frontend_dist = Path(__file__).resolve().parents[2] / "frontend" / "dist"
if (_frontend_dist / "index.html").is_file():
    _frontend_root = _frontend_dist.resolve()

    @app.get("/{full_path:path}", include_in_schema=False)
    def serve_frontend(full_path: str) -> FileResponse:
        """非 API 路径回退到 SPA 的 index.html。"""
        if full_path.startswith(("api/", "uploads/")):
            raise HTTPException(status_code=404)
        target = (_frontend_dist / full_path).resolve()
        try:
            target.relative_to(_frontend_root)
        except ValueError as exc:
            raise HTTPException(status_code=404) from exc
        if target.is_file():
            return FileResponse(target)
        return FileResponse(_frontend_root / "index.html")
