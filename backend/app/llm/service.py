"""LLM 调用服务：重试、JSON 解析与 `llm_calls` 日志。"""

from __future__ import annotations

import json
import time
from typing import Any

from sqlalchemy.orm import Session

from app.errors import AppError
from app.llm.base import LLMProvider, LLMResult
from app.models import LLMCall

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
    ) -> None:
        self.provider = provider
        self.session = session
        self.project_id = project_id
        self.max_output_tokens = max_output_tokens
        # 12.12：提取链路由外层编排总次数（3），这里必须设 1，避免 3×2。
        self.max_attempts = max(1, max_attempts)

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
                model=result.model if result else self.provider.model,
                prompt_tokens=result.prompt_tokens if result else None,
                completion_tokens=result.completion_tokens if result else None,
                cost_estimate=None,
                latency_ms=latency_ms,
                status=status,
                error_message=error_message,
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
        for attempt in range(self.max_attempts):
            started = time.perf_counter()
            try:
                result = self.provider.generate_text(
                    system=system,
                    user=user,
                    max_tokens=self.max_output_tokens,
                    temperature=temperature,
                    thinking=thinking,
                )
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
        for attempt in range(self.max_attempts):
            started = time.perf_counter()
            try:
                result = self.provider.generate_json(
                    system=system,
                    user=user,
                    max_tokens=self.max_output_tokens,
                    task=task,
                    temperature=temperature,
                    thinking=thinking,
                )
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
            return parsed, result

        raise AssertionError("unreachable")