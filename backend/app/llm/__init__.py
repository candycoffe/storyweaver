"""W2 LLM 层：provider 工厂、调用服务与 JSON 解析。"""

from __future__ import annotations

from app.config import Settings
from app.errors import AppError
from app.llm.base import LLMProvider, LLMResult
from app.llm.providers import DeepSeekProvider, FakeProvider, MiniMaxProvider
from app.llm.service import LLMService, parse_json_text


def build_provider(settings: Settings) -> LLMProvider:
    """按配置构造 provider；未知 provider 直接报配置错误。"""
    provider = settings.llm_provider.strip().lower()
    if provider == "fake":
        return FakeProvider(model=settings.llm_model)
    if provider == "minimax":
        return MiniMaxProvider(
            api_key=settings.minimax_api_key.get_secret_value() if settings.minimax_api_key else None,
            base_url=settings.minimax_base_url,
            model=settings.llm_model,
            timeout_seconds=settings.llm_timeout_seconds,
        )
    if provider == "deepseek":
        return DeepSeekProvider(
            api_key=settings.deepseek_api_key,
            base_url=settings.deepseek_base_url,
            model=settings.llm_model,
            timeout_seconds=settings.llm_timeout_seconds,
        )
    raise AppError(
        500,
        "LLM_PROVIDER_INVALID",
        f"未知的 LLM provider: {settings.llm_provider}",
        False,
    )


__all__ = [
    "DeepSeekProvider",
    "FakeProvider",
    "MiniMaxProvider",
    "LLMProvider",
    "LLMResult",
    "LLMService",
    "build_provider",
    "parse_json_text",
]
