"""故事编织机 FastAPI 入口（W1 preflight）。"""

from fastapi import APIRouter, FastAPI

app = FastAPI(
    title="故事编织机 API",
    version="0.1.0",
    openapi_url="/api/v1/openapi.json",
    docs_url="/api/v1/docs",
    redoc_url=None,
)

api = APIRouter(prefix="/api/v1")


@api.get("/health")
def health() -> dict[str, str]:
    """健康检查。"""
    return {"status": "ok"}


app.include_router(api)