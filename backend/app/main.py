"""故事编织机 FastAPI 入口。"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import APIRouter, FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.config import get_settings
from app.db import SessionLocal, init_db
from app.errors import (
    AppError,
    handle_app_error,
    handle_http_error,
    handle_validation_error,
)
from app.routers import export, projects, settings, shots, tree
from app.seed import seed_defaults


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    """启动时建表并补齐默认配置。"""
    init_db()
    with SessionLocal() as session:
        seed_defaults(session)
    yield


app = FastAPI(
    title="故事编织机 API",
    version="0.1.0",
    openapi_url="/api/v1/openapi.json",
    docs_url="/api/v1/docs",
    redoc_url=None,
    lifespan=lifespan,
)

app.add_exception_handler(AppError, handle_app_error)
app.add_exception_handler(RequestValidationError, handle_validation_error)
app.add_exception_handler(StarletteHTTPException, handle_http_error)

api = APIRouter(prefix="/api/v1")
api.include_router(projects.router)
api.include_router(tree.router)
api.include_router(settings.router)
api.include_router(shots.router)
api.include_router(export.router)

_upload_dir = Path(get_settings().upload_dir)
_upload_dir.mkdir(parents=True, exist_ok=True)
app.mount("/uploads", StaticFiles(directory=_upload_dir), name="uploads")


@api.get("/health")
def health() -> dict[str, str]:
    """健康检查。"""
    return {"status": "ok"}


@api.get("/config")
def config() -> dict[str, object]:
    """前端可读的模型配置（不返回 API Key）。"""
    settings = get_settings()
    return {
        "llm_provider": settings.llm_provider,
        "llm_model": settings.llm_model,
        "has_api_key": bool(settings.deepseek_api_key),
        "max_output_tokens": settings.max_output_tokens,
    }


app.include_router(api)