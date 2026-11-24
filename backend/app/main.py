"""故事编织机 FastAPI 入口。"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import APIRouter, FastAPI

from app.db import SessionLocal, init_db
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

api = APIRouter(prefix="/api/v1")


@api.get("/health")
def health() -> dict[str, str]:
    """健康检查。"""
    return {"status": "ok"}


app.include_router(api)