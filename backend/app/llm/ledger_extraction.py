"""台账提取编排（设计说明 12.12）。

职责：
- 总次数上限 3，底层 `LLMService` 固定 `max_attempts=1`；
- 第 2 次坏 JSON/字段错用修复 prompt，超时/429/5xx 原样退避；
- 第 3 次缩小范围并提高 max_tokens；
- 永久错误立即失败；
- 长正文全空且没有 `no_changes=true` 视为可疑空提取，严格 prompt 再试一次；
- 每次尝试用独立 session 写 `llm_calls`，失败不随业务事务回滚消失。
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy.orm import Session

from app.config import get_settings
from app.errors import AppError
from app.llm import build_provider
from app.llm.context import build_ledger_extraction_prompt_text
from app.llm.service import LLMService

MAX_ATTEMPTS = 3
# 设计说明：长正文（>200 字）全空且无 no_changes 视为可疑。
LONG_TEXT_THRESHOLD = 200

# 永久错误：不重试，直接失败并明确原因。
PERMANENT_ERROR_CODES = {
    "AI_DAILY_LIMIT",
    "LLM_NOT_CONFIGURED",
    "LLM_AUTH_ERROR",
    "LLM_PROVIDER_INVALID",
    "LLM_REQUEST_ERROR",  # 模型名错等 400
    "LEDGER_TEXT_REQUIRED",
}
SCHEMA_ERROR_CODES = {"LLM_INVALID_JSON", "LLM_INVALID_SCHEMA"}

FACT_SUBJECT_TYPES = {"character", "scene", "prop", "world"}
CONFIDENCE_LEVELS = {"fact", "inferred"}
EVENT_KINDS = {"foreshadow", "twist", "reveal", "payoff"}
EVENT_STATES = {"planned", "planted", "recovered"}


@dataclass
class ExtractionAttempt:
    """一次提取尝试的记录；用于错误详情与测试断言。"""

    attempt: int
    mode: str
    error_code: str | None = None
    error_message: str | None = None


@dataclass
class ExtractionOutcome:
    """提取成功后的结果；台账写入由调用方决定 strict/partial。"""

    parsed: dict[str, Any]
    attempts: int
    no_changes: bool = False
    reason: str | None = None
    accepted_empty: bool = False
    history: list[ExtractionAttempt] = field(default_factory=list)


def _text(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ""


def _invalid_entry(kind: str, item: Any) -> str | None:
    """校验单条 entry 的字段；无错误返回 None。"""
    if not isinstance(item, dict):
        return f"{kind} 条目不是 JSON 对象"
    if kind == "facts":
        if not _text(item.get("subject_name")):
            return "事实缺少 subject_name"
        if not _text(item.get("predicate")):
            return "事实缺少 predicate"
        if not _text(item.get("value")):
            return "事实缺少 value"
        subject_type = item.get("subject_type")
        if subject_type is not None and subject_type not in FACT_SUBJECT_TYPES:
            return f"事实 subject_type 非法：{subject_type}"
        confidence = item.get("confidence")
        if confidence is not None and confidence not in CONFIDENCE_LEVELS:
            return f"事实 confidence 非法：{confidence}"
    elif kind == "relations":
        a_name = _text(item.get("a_name"))
        b_name = _text(item.get("b_name"))
        if not a_name or not b_name or a_name == b_name:
            return "关系需要两个不同人物"
        if "facade" in item and not isinstance(item.get("facade"), bool):
            return "关系 facade 必须是布尔值"
        known_by = item.get("known_by")
        if known_by is not None and not isinstance(known_by, dict):
            return "关系 known_by 必须是对象"
    elif kind == "events":
        if not _text(item.get("description")):
            return "事件缺少 description"
        kind_value = item.get("kind")
        if kind_value is not None and kind_value not in EVENT_KINDS:
            return f"事件 kind 非法：{kind_value}"
        state = item.get("state")
        if state is not None and state not in EVENT_STATES:
            return f"事件 state 非法：{state}"
        keywords = item.get("keywords")
        if keywords is not None and not isinstance(keywords, list):
            return "事件 keywords 必须是数组"
        related = item.get("related")
        if related is not None and not isinstance(related, list):
            return "事件 related 必须是数组"
    return None


def validate_extraction_entries(parsed: dict[str, Any]) -> str | None:
    """严格模式：任一 entry 字段无效即返回首个错误，整批视为 schema 失败。"""
    for key in ("facts", "relations", "events"):
        value = parsed.get(key)
        if value is None:
            continue
        if not isinstance(value, list):
            return f"{key} 必须是数组"
        for item in value:
            error = _invalid_entry(key, item)
            if error:
                return error
    return None


def extraction_is_empty(parsed: dict[str, Any]) -> bool:
    """三类条目全空。非数组字段按空处理，交给后续校验/跳过。"""

    def count(key: str) -> int:
        value = parsed.get(key)
        return len(value) if isinstance(value, list) else 0

    return count("facts") == 0 and count("relations") == 0 and count("events") == 0


def _is_retryable(error: AppError) -> bool:
    return error.retryable and error.code not in PERMANENT_ERROR_CODES


def _mode_suffix(
    mode: str,
    *,
    last_error_message: str | None,
) -> str:
    """在基础 prompt 后追加当前重试档位的额外要求。"""
    if mode == "repair":
        detail = (last_error_message or "上一次输出无法解析").strip()[:300]
        return (
            "\n\n【修复要求】上一次输出无法解析或字段不合法："
            f"{detail}。请严格按上面的 JSON 结构与字段类型重新输出；"
            "不要 Markdown 代码块，不要解释。"
        )
    if mode == "empty_check":
        return (
            "\n\n【空提取复核】如果本章确实没有新的可复用变化，"
            "请把 no_changes 设为 true 并在 reason 说明；"
            "否则至少写一条有原文证据的条目。不要用空数组敷衍。"
        )
    if mode == "minimal":
        return (
            "\n\n【缩小范围】最多提取 3 条最重要、证据最明确的事实；"
            "关系与事件只在确有必要时输出；不确定的不写。"
        )
    return ""


def _log_session(session_factory: Callable[[], Session]) -> Session:
    return session_factory()


def run_ledger_extraction(
    *,
    project_id: str,
    project_title: str,
    node_title: str,
    node_summary: str,
    text: str,
    existing_summary: str,
    strict: bool,
    allow_empty: bool,
    session_factory: Callable[[], Session],
    max_attempts: int = MAX_ATTEMPTS,
    should_continue: Callable[[], bool] | None = None,
) -> ExtractionOutcome:
    """按 12.12 的重试策略执行提取；失败抛 `AppError`（带 attempts 详情）。"""
    cleaned_text = (text or "").strip()
    if not cleaned_text:
        raise AppError(
            422,
            "LEDGER_TEXT_REQUIRED",
            "节点正文为空，无法提取台账",
            False,
            details={"attempts": 0, "last_error_code": "LEDGER_TEXT_REQUIRED"},
        )

    settings = get_settings()
    provider = build_provider(settings)
    history: list[ExtractionAttempt] = []
    last_error_code: str | None = None
    last_error_message: str | None = None
    next_mode = "normal"
    empty_checks = 0
    attempt_no = 0
    try:
        while attempt_no < max_attempts:
            # 协作式取消：任务被新保存取代后，不再继续下一次模型调用。
            if should_continue is not None and not should_continue():
                raise AppError(
                    409,
                    "LEDGER_SYNC_CANCELLED",
                    "台账同步任务已取消",
                    False,
                    details={
                        "attempts": attempt_no,
                        "last_error_code": "LEDGER_SYNC_CANCELLED",
                        "last_error_message": "任务已被同一章节的新保存取代",
                    },
                )
            attempt_no += 1
            mode = next_mode
            max_tokens = min(settings.max_output_tokens, 2000)
            if attempt_no >= max_attempts:
                # 最后一次缩小范围时同时提高输出上限，减少截断。
                max_tokens = min(max(settings.max_output_tokens, 2000), 4000)
            system, user = build_ledger_extraction_prompt_text(
                project_title=project_title,
                node_title=node_title,
                node_summary=node_summary,
                existing_summary=existing_summary,
                text=cleaned_text,
            )
            user += _mode_suffix(mode, last_error_message=last_error_message)
            log_session = _log_session(session_factory)
            try:
                service = LLMService(
                    provider=provider,
                    session=log_session,
                    project_id=project_id,
                    max_output_tokens=max_tokens,
                    max_attempts=1,
                )
                parsed, _result = service.generate_json(
                    endpoint="ledger:extract",
                    system=system,
                    user=user,
                    task="ledger_extraction",
                    thinking=False,
                )
            except AppError as exc:
                history.append(
                    ExtractionAttempt(
                        attempt=attempt_no,
                        mode=mode,
                        error_code=exc.code,
                        error_message=exc.message,
                    )
                )
                last_error_code = exc.code
                last_error_message = exc.message
                if not _is_retryable(exc) or attempt_no >= max_attempts:
                    raise AppError(
                        exc.status_code,
                        exc.code,
                        exc.message,
                        exc.retryable,
                        details={
                            "attempts": attempt_no,
                            "last_error_code": exc.code,
                            "last_error_message": exc.message,
                            "retryable": _is_retryable(exc),
                        },
                    ) from exc
                if exc.code in SCHEMA_ERROR_CODES:
                    next_mode = "repair"
                else:
                    # 超时/429/5xx：原样退避。
                    next_mode = "normal"
                    time.sleep(min(0.25 * attempt_no, 0.75))
                continue
            finally:
                log_session.close()

            schema_error: str | None = None
            if not isinstance(parsed, dict):
                schema_error = "模型未返回台账 JSON 对象"
            elif strict:
                schema_error = validate_extraction_entries(parsed)
            if schema_error:
                history.append(
                    ExtractionAttempt(
                        attempt=attempt_no,
                        mode=mode,
                        error_code="LLM_INVALID_SCHEMA",
                        error_message=schema_error,
                    )
                )
                last_error_code = "LLM_INVALID_SCHEMA"
                last_error_message = schema_error
                if attempt_no >= max_attempts:
                    raise AppError(
                        502,
                        "LLM_INVALID_SCHEMA",
                        schema_error,
                        True,
                        details={
                            "attempts": attempt_no,
                            "last_error_code": "LLM_INVALID_SCHEMA",
                            "last_error_message": schema_error,
                            "retryable": True,
                        },
                    )
                next_mode = "repair"
                continue

            no_changes = parsed.get("no_changes") is True
            reason = (
                parsed.get("reason").strip()
                if isinstance(parsed.get("reason"), str)
                else None
            )
            empty = extraction_is_empty(parsed)
            long_text = len(cleaned_text) > LONG_TEXT_THRESHOLD
            if empty and not no_changes and long_text and not allow_empty:
                empty_checks += 1
                message = "本章正文较长，但提取结果为空"
                history.append(
                    ExtractionAttempt(
                        attempt=attempt_no,
                        mode=mode,
                        error_code="LEDGER_EXTRACTION_EMPTY",
                        error_message=message,
                    )
                )
                last_error_code = "LEDGER_EXTRACTION_EMPTY"
                last_error_message = message
                # 严格 prompt 再试一次；仍空才让作者确认。
                if empty_checks >= 2 or attempt_no >= max_attempts:
                    raise AppError(
                        409,
                        "LEDGER_EXTRACTION_EMPTY",
                        "本章正文较长，但提取结果为空；请确认本章是否真的没有变化",
                        True,
                        details={
                            "attempts": attempt_no,
                            "last_error_code": "LEDGER_EXTRACTION_EMPTY",
                            "last_error_message": message,
                            "can_confirm_empty": True,
                            "no_changes": False,
                        },
                    )
                next_mode = "empty_check"
                continue

            return ExtractionOutcome(
                parsed=parsed,
                attempts=attempt_no,
                no_changes=no_changes or (empty and allow_empty),
                reason=reason,
                accepted_empty=empty and allow_empty and not no_changes,
                history=history,
            )
    finally:
        close = getattr(provider, "close", None)
        if callable(close):
            close()

    # 循环正常结束只可能发生在 max_attempts=0 的异常配置；兜底为可重试失败。
    raise AppError(
        502,
        last_error_code or "LLM_INVALID_JSON",
        last_error_message or "台账提取失败",
        True,
        details={
            "attempts": max(attempt_no, 1),
            "last_error_code": last_error_code or "LLM_INVALID_JSON",
            "last_error_message": last_error_message or "台账提取失败",
            "retryable": True,
        },
    )