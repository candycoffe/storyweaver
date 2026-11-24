"""应用配置（环境变量前缀 `STORYWEAVER_`）。"""

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

_BACKEND_DIR = Path(__file__).resolve().parent.parent
_DEFAULT_DB_PATH = _BACKEND_DIR / "data" / "storyweaver.db"


class Settings(BaseSettings):
    """本地工作台配置；默认数据库放在 `backend/data/`。"""

    model_config = SettingsConfigDict(
        env_prefix="STORYWEAVER_",
        env_file=_BACKEND_DIR / ".env",
        extra="ignore",
    )

    database_url: str = f"sqlite:///{_DEFAULT_DB_PATH.as_posix()}"


@lru_cache
def get_settings() -> Settings:
    """读取并缓存配置。"""
    return Settings()