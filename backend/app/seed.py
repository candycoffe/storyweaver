"""开发用初始数据：写入默认配置项（幂等，不覆盖已有值）。"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import AppConfig

# D1：W1/W2 的假数据由后端 mock provider 提供。
DEFAULT_APP_CONFIG: dict[str, str] = {
    "llm_provider": "mock",
}


def seed_defaults(session: Session) -> None:
    """补齐缺失的默认配置项；已有键保持原值。"""
    existing = set(session.scalars(select(AppConfig.key)).all())
    for key, value in DEFAULT_APP_CONFIG.items():
        if key not in existing:
            session.add(AppConfig(key=key, value=value))
    session.commit()