"""应用配置（环境变量前缀 `STORYWEAVER_`）。"""

from functools import lru_cache
from pathlib import Path

from pydantic import SecretStr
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
    # 连接池：SSE 长连接在整个生成期间占住一个连接，池上限小于并发数时
    # 请求会在 QueuePool 上排队直到 30s 超时（压测里 20 并发就复现了）。
    # 默认 10+20，单机小站够用；按需在 .env 调大。
    db_pool_size: int = 10
    db_pool_max_overflow: int = 20

    # W2：模型 provider。默认 fake，避免测试/本地误触发真实计费。
    llm_provider: str = "fake"
    llm_model: str = "deepseek-chat"
    # 只有管理员显式配置任务→模型映射才改变默认模型；空映射完全兼容。
    llm_task_models: dict[str, str] = {}
    # 可选的美元/百万 token 未缓存输入、输出价格；不自动请求价格或改生产配置。
    llm_model_unit_prices_usd: dict[str, tuple[float, float]] = {}
    deepseek_api_key: str | None = None
    deepseek_base_url: str = "https://api.deepseek.com"
    minimax_api_key: SecretStr | None = None
    minimax_base_url: str = "https://api.minimax.cn/v1"
    llm_timeout_seconds: float = 60.0
    # 起草输出上限：3000 约 3000–5000 汉字，长章容易截断；默认提到 8000，
    # 仍被截断时由调用层自动重试一次（见 tree._generate_text）。
    max_output_tokens: int = 8000
    # 正文生成：deepseek-flash 默认 thinking=on 时 temperature 无效；
    # 显式关闭后温度才生效，输出 token 与延迟也会明显下降。
    content_temperature: float = 1.2
    # 润色只改语言、不改情节，温度比起草更收敛，减少无谓改写。
    polish_temperature: float = 0.8
    content_thinking: bool = False
    # 续写中可裁剪的台账、原文、摘要和参考材料共享此额度。
    context_budget_chars: int = 20000
    # 真实 system+user 输入的字符软上限；显式作者边界超长时保留并报告降级。
    context_total_budget_chars: int = 30000
    # 正文起草默认按需检索，legacy 可用于显式回退，shadow 用于对照。
    continuation_strategy: str = "candidate"
    # Optional, reversible continuation completeness increment; safe default off.
    continuation_checks: bool = False
    content_model_windows: dict[str,int] = {}
    # 长章节润色：超过阈值按段落分段，每段目标 2500 字，段间衔接上下文 200 字。
    polish_chunk_threshold_chars: int = 6000
    polish_chunk_chars: int = 2500
    polish_chunk_overlap_chars: int = 200
    # 台账同步：卡死看门狗、并发上限、任务保留天数。
    ledger_sync_stale_seconds: int = 300
    # 拆镜任务：单批 deadline 900s + 60s 宽限；启动恢复只重置超过它的任务。
    shot_plan_stale_seconds: int = 960
    ledger_sync_watchdog_interval_seconds: int = 60
    ledger_sync_max_concurrency: int = 2
    ledger_sync_retention_days: int = 30
    # 方案 §4.6 / §9.2：快照摘录副本保留 90 天，超期降为 hash-only。
    # 只清摘录、不删快照本体（见 services/snapshot_retention.py）。
    snapshot_retention_days: int = 90
    # 测试/特殊场景同步执行后台任务；生产默认走独立执行器。
    ledger_sync_inline: bool = False
    # C2：正文保存后是否后台刷新已有摘要（只刷新、不首建）。
    # 默认开；测试关掉，避免后台生成把「刚变 stale」的断言翻成 active。
    summary_refresh_enabled: bool = True
    # AI 调用：全局并发上限与单次请求总时限（秒）。
    ai_max_concurrency: int = 2
    # 多用户站点按 UTC 日限制实际模型调用次数；0 表示该项不限制。
    ai_guest_daily_calls: int = 0
    ai_member_daily_calls: int = 0
    ai_site_daily_calls: int = 0
    ai_request_deadline_seconds: int = 300
    # 测试可把 Agent 执行放在请求内，避免临时库线程竞态；生产默认后台。
    agent_inline: bool = False
    # 单次 provider 超时 300 秒后再留 60 秒宽限；看门狗只处理无心跳 Run。
    agent_run_stale_seconds: int = 360
    agent_watchdog_interval_seconds: int = 60
    # provider 协议原文单 Run 上限；触顶后停止并保存 partial，不静默压缩。
    # 中文通常先触发字符上限，UTF-8 字节上限用于覆盖高字节字符。
    agent_transcript_max_chars: int = 60000
    agent_transcript_max_bytes: int = 240000
    upload_dir: str = str(_BACKEND_DIR / "data" / "uploads")
    # 访问日志：每个请求一行 JSON（request id / 状态 / 耗时 / 项目）。
    # 不记 query string 与请求体；本机调试嫌吵时可设 false。
    access_log_enabled: bool = True
    # fake provider 的流式块间隔。默认 4ms（测试够用且快）；压测时调大到
    # 25ms 左右，模拟真实模型「一块一块往外吐」的节奏，否则几十毫秒就出完，
    # 并发上限与排队时间根本测不出来。
    fake_stream_chunk_delay_ms: int = 4

    # --- V2 多用户 ---
    # local：单用户本地模式（无登录，行为与 V1 完全一致，测试与
    # start-local.bat 都走这条）；multi_user：服务器模式，Cookie 会话 +
    # 项目归属隔离 + 管理页。部署时在服务器 .env 设成 multi_user。
    auth_mode: str = "local"
    # 会话有效期；每次请求命中时刷新 last_seen_at，过期行按需清理。
    session_ttl_days: int = 30
    # Cookie 是否只走 HTTPS。公网（nginx + HTTPS）设 true；本地 http://
    # 必须保持 false，否则浏览器不回传会话，登录会「成功但仍是游客」。
    auth_cookie_secure: bool = False
    # Prometheus 抓取端点 /api/v1/metrics 的静态 Bearer token。
    # 不配就返回 404（端点等于不存在），避免公网泄露内部指标。
    metrics_token: str | None = None
    # multi_user 首次启动、库里没有任何管理员时，用它创建管理员账号。
    # 服务器可以在 .env 里覆盖；默认值只用于本地验收。
    admin_username: str = "admin"
    admin_password: str = "admin123"
    site_title: str = "故事编织机"


@lru_cache
def get_settings() -> Settings:
    """读取并缓存配置。"""
    return Settings()
