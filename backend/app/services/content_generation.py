"""正文单次生成领域服务。

这里只发起一次（或在旧路由明确允许时因截断重试一次）生成，不运行
质量门禁的自动重写循环，也不写节点正文。旧正文路由与 Agent 工具共用
本模块，门禁编排仍由各自调用方决定。
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from sqlalchemy.orm import Session

from app.config import get_settings
from app.errors import AppError
from app.llm import LLMService, build_provider
from app.llm.continuation_limits import PreparedPrompt
from app.llm.sanitize import sanitize_generated_content
from app.llm.content_integrity import require_intact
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
    # 流式起草：每段文本立即回调；截断重试会从开头再推一遍，所以流式路径禁用。
    on_delta: Callable[[str], None] | None = None,
    should_stop: Callable[[], bool] | None = None,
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

    def call(max_tokens: int, note: str = ""):
        from app.llm.continuation_limits import prepare_input
        actual_user = prepare_input(settings, endpoint, system, user, note, max_tokens)
        validate = getattr(user, "validate_for_send", None) if isinstance(user, PreparedPrompt) else None
        if validate is not None:
            validate()
        provider = provider_factory(settings)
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
                def intact_delta(piece: str) -> None:
                    nonlocal tail
                    tail = (tail + piece)[-1536:]
                    require_intact(tail)
                    on_delta(piece)
                return service.generate_text_stream(
                    endpoint=endpoint,
                    system=system,
                    user=actual_user,
                    temperature=temperature,
                    thinking=settings.content_thinking,
                    on_delta=intact_delta,
                    should_stop=should_stop,
                )
            return service.generate_text(
                endpoint=endpoint,
                system=system,
                user=actual_user,
                temperature=temperature,
                thinking=settings.content_thinking,
            )
        except AppError as exc:
            if not safe_error_detail:
                raise
            # Keep cancellation, retryability and code intact without carrying
            # arbitrary provider error text or response excerpts into the UI.
            message={"AI_CANCELLED":"生成已取消","LLM_TRUNCATED":"模型输出被截断",
                     "LLM_AUTH_ERROR":"模型鉴权失败","LLM_RATE_LIMITED":"模型请求过于频繁",
                     "LLM_CORRUPTED_OUTPUT":"模型产生异常正文，本次结果不可采用"}.get(
                         exc.code,"模型调用未完成")
            raise AppError(exc.status_code,exc.code,message,exc.retryable) from None
        finally:
            close = getattr(provider, "close", None)
            if callable(close):
                close()

    try:
        try:
            result = call(settings.max_output_tokens)
        except AppError as exc:
            # 流式路径不重试截断：已经推给前端的内容无法撤回，重试会拼出两份开头。
            if on_delta is not None or not retry_truncated or exc.code != "LLM_TRUNCATED":
                raise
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

        require_intact(result.text or "")
        text = sanitize_generated_content(result.text)
        if not text:
            raise AppError(502, "LLM_EMPTY_RESPONSE", "模型返回空正文", True)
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
            temperature=temperature,
            thinking=settings.content_thinking,
        ),
    )
