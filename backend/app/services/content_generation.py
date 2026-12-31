"""正文单次生成领域服务。

这里只发起一次（或在调用方明确允许时恢复一次）生成，不运行
质量门禁的自动重写循环，也不写节点正文。旧正文路由与 Agent 工具共用
本模块，门禁编排仍由各自调用方决定。
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass

from sqlalchemy.orm import Session

from app.config import get_settings
from app.errors import AppError
from app.llm import LLMService, build_provider
from app.llm.continuation_limits import PreparedPrompt
from app.llm.sanitize import sanitize_generated_content
from app.llm.content_integrity import author_requests_chinese, require_intact
from app.llm.style_contract import style_hash
from app.models import Project
from app.schemas import GenerationMeta


@dataclass(frozen=True)
class GeneratedContent:
    text: str
    meta: GenerationMeta


def generate_once(
    *,
    project: Project,
    session: Session,
    endpoint: str,
    system: str,
    user: str,
    deadline: float | None = None,
    mode: str = "generate",
    retry_truncated: bool = True,
    author_direction: str | None = None,
    # 流式起草：每段文本立即回调；截断重试会从开头再推一遍，所以流式路径禁用。
    on_delta: Callable[[str], None] | None = None,
    should_stop: Callable[[], bool] | None = None,
    # 流式恢复必须先让调用方撤下旧预览；恢复稿缓冲到成功，不拼接旧 delta。
    on_recovery: Callable[[str], None] | None = None,
    provider_factory: Callable[[object], object] = build_provider,
    run_id: str | None = None,
    step_id: str | None = None,
    safe_error_detail: bool = False,
    before_provider_call: Callable[[], None] | None = None,
) -> GeneratedContent:
    """按显式提示词生成一次正文；返回净化后的文本与调用元信息。

    `retry_truncated=False` 供 Agent 使用：每次实际 provider 请求都必须由
    Runtime 单独计入预算，不能在工具内部隐藏第二次调用。
    """

    settings = get_settings()
    temperature = (
        settings.polish_temperature
        if mode == "polish"
        else settings.content_temperature
    )

    expect_chinese = author_requests_chinese(author_direction)
    if expect_chinese and mode == "generate":
        temperature = min(temperature, 0.8)

    def call(max_tokens: int, note: str = "", *, actual_temperature: float = temperature,
             recovering: bool = False):
        from app.llm.continuation_limits import prepare_input
        actual_user = prepare_input(settings, endpoint, system, user, note, max_tokens)
        validate = getattr(user, "validate_for_send", None) if isinstance(user, PreparedPrompt) else None
        if validate is not None:
            validate()
        provider_settings = settings
        if recovering and deadline is not None:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise AppError(504, "AI_DEADLINE_EXCEEDED",
                               "本次生成超过总时限，已中止；可稍后重试", False)
            # Do not mutate global settings. Bound the recovery transport's
            # per-operation timeout by the remaining shared request budget.
            provider_settings = settings.model_copy(update={
                "llm_timeout_seconds": min(settings.llm_timeout_seconds, remaining),
            })
        provider = provider_factory(provider_settings)
        if recovering:
            from app.llm.providers import DeepSeekProvider
            if isinstance(provider, DeepSeekProvider):
                provider.allow_parameter_fallback = False
        try:
            if before_provider_call is not None:
                before_provider_call()
            service = LLMService(
                provider=provider,
                session=session,
                project_id=project.id,
                max_output_tokens=max_tokens,
                max_attempts=1,
                deadline=deadline,
                run_id=run_id,
                step_id=step_id,
                **({"safe_error_detail":True} if safe_error_detail else {}),
            )
            if on_delta is not None:
                tail = ""
                def check_stop() -> bool:
                    # The request-wide deadline also applies mid-recovery.
                    service._check_deadline()
                    return should_stop is not None and should_stop()
                def intact_delta(piece: str) -> None:
                    nonlocal tail
                    if recovering and check_stop():
                        raise AppError(499, "AI_CANCELLED", "生成已取消", False)
                    tail = (tail + piece)[-1536:]
                    require_intact(tail, final=False)
                    if not recovering:
                        on_delta(piece)
                return service.generate_text_stream(
                    endpoint=f"{endpoint}:recovery" if recovering else endpoint,
                    system=system,
                    user=actual_user,
                    temperature=actual_temperature,
                    thinking=settings.content_thinking,
                    on_delta=intact_delta,
                    should_stop=check_stop if recovering else should_stop,
                )
            return service.generate_text(
                endpoint=f"{endpoint}:recovery" if recovering else endpoint,
                system=system,
                user=actual_user,
                temperature=actual_temperature,
                thinking=settings.content_thinking,
            )
        except AppError as exc:
            if not safe_error_detail:
                raise
            # Keep cancellation, retryability and code intact without carrying
            # arbitrary provider error text or response excerpts into the UI.
            message={"AI_CANCELLED":"生成已取消","LLM_TRUNCATED":"模型输出被截断",
                     "LLM_AUTH_ERROR":"模型鉴权失败","LLM_RATE_LIMITED":"模型请求过于频繁",
                     "AI_DEADLINE_EXCEEDED":"本次生成超过总时限，已中止；可稍后重试",
                     "LLM_CORRUPTED_OUTPUT":"模型产生异常正文，本次结果不可采用",
                     "LLM_STREAM_INVALID":"模型流式响应格式无效，本次结果不可采用"}.get(
                         exc.code,"模型调用未完成")
            raise AppError(exc.status_code,exc.code,message,exc.retryable) from None
        finally:
            close = getattr(provider, "close", None)
            if callable(close):
                close()

    def validate(result):
        require_intact(result.text or "", expect_chinese=expect_chinese)
        text = sanitize_generated_content(result.text)
        if not text:
            raise AppError(502, "LLM_EMPTY_RESPONSE", "模型返回空正文", True)
        return text

    actual_temperature = temperature
    try:
        try:
            result = call(settings.max_output_tokens)
            text = validate(result)
        except AppError as exc:
            # A provider may return valid UTF-8 containing corrupted prose.
            # Explicitly discard this result and retry once at a conservative
            # temperature. Never repeat an unknown network failure or hide an
            # extra provider call inside Agent tools.
            # Only the first chapter/selection attempt may recover. A
            # quality-gate rewrite or long-polish chunk must not add another
            # hidden recovery to the same user request.
            recoverable_endpoint = endpoint in {
                "nodes:content:generate", "nodes:content:generate:stream",
                "nodes:content:polish", "nodes:content:polish:stream",
                "nodes:content:local-edit",
            }
            if (retry_truncated and recoverable_endpoint
                    and exc.code in {"LLM_CORRUPTED_OUTPUT", "LLM_STREAM_INVALID"}
                    and (on_delta is None or on_recovery is not None)):
                if should_stop is not None and should_stop():
                    raise AppError(499, "AI_CANCELLED", "生成已取消", False)
                actual_temperature = min(temperature, 0.65)
                if on_recovery is not None:
                    on_recovery(exc.code)
                if should_stop is not None and should_stop():
                    raise AppError(499, "AI_CANCELLED", "生成已取消", False)
                try:
                    result = call(settings.max_output_tokens,
                        "\n\n【异常正文恢复】上次结果出现异常，已丢弃。"
                        "请完全遵守本轮作者的原始指令、文风和字数要求，"
                        "只输出完整正文，避免无关语言碎片、占位符或编辑过程说明；"
                        "保留作者明确要求的外语、人名和引文，不拼接上次异常稿。",
                        actual_temperature=actual_temperature, recovering=True)
                    if deadline is not None and time.monotonic() >= deadline:
                        raise AppError(504, "AI_DEADLINE_EXCEEDED",
                                       "本次生成超过总时限，已中止；可稍后重试", False)
                    text = validate(result)
                except AppError as recovery_error:
                    if recovery_error.code in {"AI_CANCELLED", "AI_DEADLINE_EXCEEDED"}:
                        raise
                    raise AppError(recovery_error.status_code, recovery_error.code,
                        "模型异常，已尝试一次恢复但仍未得到完整可靠正文；本次结果不可采用，原稿未改变。",
                        recovery_error.retryable) from None
            elif on_delta is None and retry_truncated and exc.code == "LLM_TRUNCATED":
                retry_max = min(
                    max(settings.max_output_tokens * 2, settings.max_output_tokens + 1000),
                    16000,
                )
                if retry_max <= settings.max_output_tokens:
                    raise
                result = call(
                    retry_max,
                    "\n\n【上次输出被截断】请在本次输出上限内写完整正文；"
                    "可以压缩表达，但不要省略情节或收尾。",
                )
                text = validate(result)
            else:
                raise
    except Exception:
        if isinstance(user,PreparedPrompt): user.restore()
        raise
    if isinstance(user,PreparedPrompt): user.keep()
    return GeneratedContent(
        text=text,
        meta=GenerationMeta(
            model=result.model,
            prompt_tokens=result.prompt_tokens,
            completion_tokens=result.completion_tokens,
            style_hash=style_hash(project),
            temperature=actual_temperature,
            thinking=settings.content_thinking,
        ),
    )
