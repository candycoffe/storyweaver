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

    # W2：模型 provider。默认 fake，避免测试/本地误触发真实计费。
    llm_provider: str = "fake"
    llm_model: str = "deepseek-chat"
    deepseek_api_key: str | None = None
    deepseek_base_url: str = "https://api.deepseek.com"
    llm_timeout_seconds: float = 60.0
    # 起草输出上限：3000 约 3000–5000 汉字，长章容易截断；默认提到 8000，
    # 仍被截断时由调用层自动重试一次（见 tree._generate_text）。
    max_output_tokens: int = 8000
    # 正文生成：deepseek-flash 默认 thinking=on 时 temperature 无效；
    # 显式关闭后温度才生效，输出 token 与延迟也会明显下降。
    content_temperature: float = 1.2
    content_thinking: bool = False
    # v0.2 上下文预算（字符数）：超限先丢 P3 参考资料，再丢 P2 邻近全文；
    # P0+P1 仍超则报 CONTEXT_OVERFLOW，不静默截断。
    # 可删内容（前 3 章全文 + 参考材料）的预算；P0/P1 不计入。
    context_budget_chars: int = 20000
    # 长章节润色：超过阈值按段落分段，每段目标 2500 字，段间衔接上下文 200 字。
    polish_chunk_threshold_chars: int = 6000
    polish_chunk_chars: int = 2500
    polish_chunk_overlap_chars: int = 200
    upload_dir: str = str(_BACKEND_DIR / "data" / "uploads")


@lru_cache
def get_settings() -> Settings:
    """读取并缓存配置。"""
    return Settings()