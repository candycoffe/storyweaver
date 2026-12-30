"""LLM 调用服务：重试、JSON 解析与 `llm_calls` 日志。"""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from typing import Any

from sqlalchemy.orm import Session

from app.config import get_settings
from app.errors import AppError
from app.llm.base import LLMProvider, LLMResult
from app.llm.model_policy import select_model, estimate_upper_cost
from app.models import LLMCall
from app.services import ai_quota, ai_slots

MAX_ATTEMPTS = 2


def parse_json_text(text: str) -> Any:
    """兼容模型偶尔输出 Markdown 代码块或前后解释的 JSON 解析。"""
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = cleaned.removeprefix("```json").removeprefix("```").strip()
        if cleaned.endswith("```"):
            cleaned = cleaned[:-3].strip()

    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start >= 0 and end > start:
        cleaned = cleaned[start : end + 1]
    return json.loads(cleaned)


class LLMService:
    """一次请求内的模型调用封装；provider 可替换，日志统一落库。"""

    def __init__(
        self,
        *,
        provider: LLMProvider,
        session: Session,
        project_id: str | None = None,
        max_output_tokens: int = 1500,
        max_attempts: int = MAX_ATTEMPTS,
        deadline: float | None = None,
        run_id: str | None = None,
        step_id: str | None = None,
        safe_error_detail: bool = False,
    ) -> None:
        self.safe_error_detail = safe_error_detail
        self.provider = provider
        self.default_model = provider.model
        self.session = session
        self.project_id = project_id
        self.max_output_tokens = max_output_tokens
        # 12.12：提取链路由外层编排总次数（3），这里必须设 1，避免 3×2。
        self.max_attempts = max(1, max_attempts)
        # time.monotonic() 绝对时间；None 表示不设总时限。
        self.deadline = deadline
        self.run_id = run_id
        self.step_id = step_id
        self.last_result: LLMResult | None = None
        self.last_latency_ms: int | None = None

    def _route_model(self, endpoint: str) -> None:
        # Provider 是单请求实例；只路由内置两类客户端，不改变第三方/custom test provider。
        from app.llm.providers import DeepSeekProvider, FakeProvider
        if isinstance(self.provider, (DeepSeekProvider, FakeProvider)):
            self.provider.model = select_model(endpoint, self.default_model, get_settings().llm_task_models)

    def _check_deadline(self) -> None:
        if self.deadline is not None and time.monotonic() >= self.deadline:
            raise AppError(
                504,
                "AI_DEADLINE_EXCEEDED",
                "本次生成超过总时限，已中止；可稍后重试",
                False,
            )

    def _acquire_slot(self) -> None:
        self._check_deadline()
        remaining = None if self.deadline is None else max(0, self.deadline - time.monotonic())
        self._slot_token = ai_slots.acquire(remaining)
        try:
            self._check_deadline()
            ai_quota.reserve_call(self.session, self.project_id)
        except Exception:
            self._release_slot()
            raise

    def _release_slot(self) -> None:
        token = getattr(self, "_slot_token", None)
        self._slot_token = None
        ai_slots.release(token)

    def _log(
        self,
        *,
        endpoint: str,
        result: LLMResult | None,
        latency_ms: int,
        status: str,
        error_message: str | None = None,
    ) -> None:
        self.session.add(
            LLMCall(
                project_id=self.project_id,
                endpoint=endpoint,
                run_id=self.run_id,
                step_id=self.step_id,
                model=result.model if result else self.provider.model,
                prompt_tokens=result.prompt_tokens if result else None,
                completion_tokens=result.completion_tokens if result else None,
                cost_estimate=estimate_upper_cost(getattr(self.provider, 'name', ''), result.model, result.prompt_tokens,
                    result.completion_tokens, get_settings().llm_model_unit_prices_usd) if result else None,
                latency_ms=latency_ms,
                status=status,
                error_message=("模型调用未完成" if self.safe_error_detail and error_message else error_message),
            )
        )
        self.session.commit()

    def generate_text(
        self,
        *,
        endpoint: str,
        system: str,
        user: str,
        temperature: float | None = None,
        thinking: bool | None = None,
    ) -> LLMResult:
        self._route_model(endpoint)
        for attempt in range(self.max_attempts):
            started = time.perf_counter()
            try:
                self._check_deadline()
                self._acquire_slot()
                try:
                    result = self.provider.generate_text(
                        system=system,
                        user=user,
                        max_tokens=self.max_output_tokens,
                        temperature=temperature,
                        thinking=thinking,
                    )
                finally:
                    self._release_slot()
            except AppError as exc:
                latency_ms = int((time.perf_counter() - started) * 1000)
                self._log(
                    endpoint=endpoint,
                    result=None,
                    latency_ms=latency_ms,
                    status="error",
                    error_message=exc.message,
                )
                # 截断不是瞬时错误：同 max_tokens 重试没有意义，
                # 交给调用层提高上限后再试一次。
                if exc.code == "LLM_TRUNCATED":
                    raise
                if exc.retryable and attempt < self.max_attempts - 1:
                    continue
                raise
            except Exception as exc:  # noqa: BLE001 - 统一转成业务错误
                latency_ms = int((time.perf_counter() - started) * 1000)
                self._log(
                    endpoint=endpoint,
                    result=None,
                    latency_ms=latency_ms,
                    status="error",
                    error_message=str(exc),
                )
                raise AppError(500, "LLM_UNEXPECTED", "模型调用失败", False) from exc

            latency_ms = int((time.perf_counter() - started) * 1000)
            self._log(
                endpoint=endpoint,
                result=result,
                latency_ms=latency_ms,
                status="success",
            )
            self.last_result = result
            self.last_latency_ms = latency_ms
            return result

        raise AssertionError("unreachable")

    def generate_text_stream(
        self,
        *,
        endpoint: str,
        system: str,
        user: str,
        on_delta: Callable[[str], None],
        temperature: float | None = None,
        thinking: bool | None = None,
        should_stop: Callable[[], bool] | None = None,
    ) -> LLMResult:
        """流式生成；第一个 delta 之前仍可重试，之后失败只能如实报错。

        为什么不能像同步调用那样无脑重试：重试会把第二份稿子从开头再推一遍，
        前端缓冲区里就变成两份开头拼在一起。所以 emit 过一段之后，
        可重试错误也不再重试，交给调用方提示作者。
        """
        self._route_model(endpoint)
        for attempt in range(self.max_attempts):
            started = time.perf_counter()
            emitted = False

            def emit(chunk: str) -> None:
                nonlocal emitted
                emitted = True
                on_delta(chunk)

            try:
                self._check_deadline()
                self._acquire_slot()
                try:
                    result = self.provider.generate_text_stream(
                        system=system,
                        user=user,
                        max_tokens=self.max_output_tokens,
                        on_delta=emit,
                        temperature=temperature,
                        thinking=thinking,
                        should_stop=should_stop,
                    )
                finally:
                    self._release_slot()
            except AppError as exc:
                latency_ms = int((time.perf_counter() - started) * 1000)
                self._log(
                    endpoint=endpoint,
                    result=None,
                    latency_ms=latency_ms,
                    status="error",
                    error_message=exc.message,
                )
                if exc.code in ("LLM_TRUNCATED", "AI_CANCELLED"):
                    raise
                if exc.retryable and not emitted and attempt < self.max_attempts - 1:
                    continue
                raise
            except Exception as exc:  # noqa: BLE001 - 统一转成业务错误
                latency_ms = int((time.perf_counter() - started) * 1000)
                self._log(
                    endpoint=endpoint,
                    result=None,
                    latency_ms=latency_ms,
                    status="error",
                    error_message=str(exc),
                )
                raise AppError(500, "LLM_UNEXPECTED", "模型调用失败", False) from exc

            latency_ms = int((time.perf_counter() - started) * 1000)
            self._log(
                endpoint=endpoint,
                result=result,
                latency_ms=latency_ms,
                status="success",
            )
            self.last_result = result
            self.last_latency_ms = latency_ms
            return result

        raise AssertionError("unreachable")

    def generate_json(
        self,
        *,
        endpoint: str,
        system: str,
        user: str,
        task: str,
        temperature: float | None = None,
        # 结构化 JSON 任务默认关闭 thinking：DeepSeek 默认思考会先吃满
        # max_tokens，导致 finish_reason=length 的截断误报。
        thinking: bool = False,
    ) -> tuple[Any, LLMResult]:
        self._route_model(endpoint)
        for attempt in range(self.max_attempts):
            started = time.perf_counter()
            try:
                self._check_deadline()
                self._acquire_slot()
                try:
                    result = self.provider.generate_json(
                        system=system,
                        user=user,
                        max_tokens=self.max_output_tokens,
                        task=task,
                        temperature=temperature,
                        thinking=thinking,
                    )
                finally:
                    self._release_slot()
            except AppError as exc:
                latency_ms = int((time.perf_counter() - started) * 1000)
                self._log(
                    endpoint=endpoint,
                    result=None,
                    latency_ms=latency_ms,
                    status="error",
                    error_message=exc.message,
                )
                if exc.retryable and attempt < self.max_attempts - 1:
                    continue
                raise
            except Exception as exc:  # noqa: BLE001 - 统一转成业务错误
                latency_ms = int((time.perf_counter() - started) * 1000)
                self._log(
                    endpoint=endpoint,
                    result=None,
                    latency_ms=latency_ms,
                    status="error",
                    error_message=str(exc),
                )
                raise AppError(500, "LLM_UNEXPECTED", "模型调用失败", False) from exc

            try:
                parsed = parse_json_text(result.text)
            except (json.JSONDecodeError, ValueError) as exc:
                latency_ms = int((time.perf_counter() - started) * 1000)
                self._log(
                    endpoint=endpoint,
                    result=result,
                    latency_ms=latency_ms,
                    status="error",
                    error_message="模型返回的 JSON 无法解析",
                )
                if attempt < self.max_attempts - 1:
                    continue
                raise AppError(
                    502, "LLM_INVALID_JSON", "模型返回的 JSON 无法解析", True
                ) from exc

            latency_ms = int((time.perf_counter() - started) * 1000)
            self._log(
                endpoint=endpoint,
                result=result,
                latency_ms=latency_ms,
                status="success",
            )
            self.last_result = result
            self.last_latency_ms = latency_ms
            return parsed, result

        raise AssertionError("unreachable")

    def generate_agent_decision(
        self,
        *,
        endpoint: str,
        system: str,
        messages: list[dict[str, Any]],
        step_id: str | None = None,
    ) -> tuple[Any, LLMResult]:
        """发起一次完整 transcript 的 Agent 决策请求。"""
        self._route_model(endpoint)
        for attempt in range(self.max_attempts):
            started = time.perf_counter()
            old_step = self.step_id
            self.step_id = step_id or old_step
            try:
                self._check_deadline()
                self._acquire_slot()
                try:
                    result = self.provider.generate_agent_decision(
                        system=system,
                        messages=messages,
                        max_tokens=self.max_output_tokens,
                        temperature=0,
                        thinking=False,
                    )
                finally:
                    self._release_slot()
            except AppError as exc:
                latency_ms = int((time.perf_counter() - started) * 1000)
                self._log(
                    endpoint=endpoint,
                    result=None,
                    latency_ms=latency_ms,
                    status="error",
                    error_message=exc.message,
                )
                if exc.retryable and attempt < self.max_attempts - 1:
                    continue
                raise
            except Exception as exc:  # noqa: BLE001
                latency_ms = int((time.perf_counter() - started) * 1000)
                self._log(
                    endpoint=endpoint,
                    result=None,
                    latency_ms=latency_ms,
                    status="error",
                    error_message=str(exc),
                )
                raise AppError(500, "LLM_UNEXPECTED", "模型调用失败", False) from exc
            finally:
                self.step_id = old_step

            latency_ms = int((time.perf_counter() - started) * 1000)
            self._log(
                endpoint=endpoint,
                result=result,
                latency_ms=latency_ms,
                status="success",
            )
            self.last_result = result
            self.last_latency_ms = latency_ms
            try:
                return parse_json_text(result.text), result
            except (json.JSONDecodeError, ValueError) as exc:
                if attempt < self.max_attempts - 1:
                    continue
                # 把原文尾部带进错误消息：非法 JSON 有两种常见成因，截断
                # （finish_reason=length）和跑偏（输出了散文/多个对象），
                # 只看「不是合法 JSON」无法区分，现场也就无法复盘。
                # 只取尾部 160 字：截断的特征恰好在末尾，且不撑爆错误字段。
                tail = (result.text or "")[-160:].replace("\n", "\\n")
                raise AppError(
                    502,
                    "LLM_INVALID_JSON",
                    f"模型决策不是合法 JSON（原文尾部：{tail!r}）",
                    True,
                ) from exc
        raise AssertionError("unreachable")
