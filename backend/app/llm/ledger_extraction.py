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


def validate_confirmed_evidence(item: dict[str, Any], body: str) -> dict[str, Any]:
    """证据必须来自当前确认正文的实际区间；错版本坐标不自动纠正。"""
    if not isinstance(item, dict):
        raise AppError(422, "LEDGER_EVIDENCE_INVALID", "条目不是对象")
    evidence = _text(item.get("evidence"))
    start = body.find(evidence) if evidence else -1
    if start < 0:
        raise AppError(422, "LEDGER_EVIDENCE_INVALID", "原文不存在该证据",
                       details={"candidate_issue": "not_in_text"})
    end = start + len(evidence)
    if "evidence_start" in item or "evidence_end" in item:
        start, end = item.get("evidence_start"), item.get("evidence_end")
        if (type(start) is not int or type(end) is not int or
                not 0 <= start < end <= len(body) or body[start:end] != evidence):
            raise AppError(422, "LEDGER_EVIDENCE_INVALID", "证据坐标与确认稿不匹配",
                           details={"candidate_issue": "position_mismatch"})
    elif body.find(evidence, end) >= 0:
        raise AppError(422, "LEDGER_EVIDENCE_INVALID", "重复引文必须给出明确原文区间",
                       details={"candidate_issue": "ambiguous_quote"})
    # 引文可能只是句子的一部分；检查相邻完整句，避免把否定/转述/假设
    # 中的词组抽成客观当前事实。自由文本语义无法完全用确定性规则判断。
    import re
    left = max((body.rfind(mark, 0, start) for mark in "。！？；\n"), default=-1)
    # end 是排他坐标；引文自身已完整结束时，不把下一句话并入证据范围。
    if re.search(r'[。！？；\n][”’」』）》】）]*$', body[start:end]):
        right = end
    else:
        right = min((index for mark in "。！？；\n" if (index := body.find(mark, end)) >= 0), default=len(body))
    clause = body[left + 1:right]
    # Scope qualifiers to the assertion-bearing clause rather than dropping
    # actual observations merely because a separate object contains "明天".
    value = _text(item.get("value") or item.get("true_relation") or item.get("surface"))
    # A literal inscription/object claim must be supported by the quoted sentence.
    # This narrowly handles concrete text/mark assertions, not arbitrary paraphrases.
    for literal in re.finditer(r"(?:印着|印有|刻着|刻有|写着|写有|绘着|绘有|画着)([^，,：:。！？；\n]{1,36})", value):
        claimed = literal.group(1).strip().strip("“”「」『』\"")
        if claimed and claimed not in clause:
            raise AppError(422, "LEDGER_EVIDENCE_INVALID", "所声称的具体标记未出现在证据原句",
                           details={"candidate_issue": "literal_mismatch"})
    parts = re.split(r"[，,：:。！？；\n]", clause)
    target_positions = [i for i,part in enumerate(parts) if value and value in part]
    assertion = "，".join(parts[i] for i in target_positions) if target_positions else clause
    # A leading conditional/report governs its dependent clause even if the
    # claimed value occurs after a comma or quoted-speech separator. An actual
    # assertion preceding a later unrelated report is not contaminated by it.
    qualifier_scope = "，".join(parts[:max(target_positions)+1]) if target_positions else clause
    report = (r"听说|据说|传闻|有人说|有人称|听人说|听闻|自以为|自认|自称|宣称|声称|否认|传言|谣传|告诉|我觉得|我认为|我很|我是个|我是最|我最"
              r"|(?:说|道|回答|问)(?:道)?[，,:：]?\s*[“「『\"]")
    condition = r"如果|假如|倘若|万一|假设|若是|(?<![主重需])要是"
    # Reject extracting a positive value from negative evidence. An explicitly
    # stated negative restriction (e.g. 不能举重), itself the value, is actionable
    # confirmed information and must not be discarded merely for containing 不.
    negation = r"不(?:在|是|曾|会|能|再|属于|认识|拥有|见|去|到|愿|愿意)|没(?:有|去|到|来|死|见|在|拿|给|读|找到|拥有)|尚未|从未|未(?:在|死|去|到|来(?![’”」』的])|见|能|曾|完成|得到)|并未"
    contradicted = bool(re.search(negation,assertion)) and not (value and re.search(negation,value))
    future = (r"(?:明天|明日|将来|以后|未来|次日|翌日|打算|计划|拟|准备)(?!的)"
              r"[^，,。！？；:：\n]{0,12}(?:会|要|将|去|到|在|来到|死|离开|成为|回|动身)|将(?:会|要|于|在)")
    # A sentence-initial time adverb may be outside the clause containing
    # the quote. Avoid treating a modifier on an unrelated noun as a forecast.
    future_prefix = re.match(r"\s*(?:明天|明日|次日|翌日|将来|未来)[，,]", qualifier_scope)
    if (re.search(report + "|" + condition, qualifier_scope) or contradicted or
            future_prefix or re.search(r"似乎|可能|或许|大概|也许|" + future, assertion)):
        raise AppError(422, "LEDGER_EVIDENCE_UNCERTAIN", "该片段为否定、转述、计划或推测，不作当前客观状态")
    clean = dict(item)
    for key in ("source", "source_generation", "content_generation", "content_hash", "generation", "source_hash"):
        clean.pop(key, None)
    clean["evidence_start"], clean["evidence_end"] = start, end
    return clean


def validate_confirmed_extraction(
    parsed: dict[str, Any], body: str, *, strict: bool,
    uncertain_rejections: dict[str, int] | None = None,
    invalid_rejections: dict[str, int] | None = None,
    invalid_reasons: dict[str, int] | None = None,
) -> dict[str, Any]:
    """Strict validation; only the server's extracted candidates may opt into isolation.

    Passing invalid_rejections explicitly permits only four locally classified
    quote-level failures; scope, malformed batch, authoritative writes and stale
    versions are validated separately and never swallowed by this filter.
    Keep None slots for skipped counts. No candidate becomes a confirmed fact.
    """
    clean = dict(parsed)
    for key in ("facts", "relations", "events"):
        entries = parsed.get(key)
        if not isinstance(entries, list):
            continue
        result = []
        for item in entries:
            try:
                result.append(validate_confirmed_evidence(item, body))
            except AppError as exc:
                if exc.code == "LEDGER_EVIDENCE_UNCERTAIN" and uncertain_rejections is not None:
                    uncertain_rejections[key] = uncertain_rejections.get(key, 0) + 1
                elif (exc.code == "LEDGER_EVIDENCE_INVALID"
                      and invalid_rejections is not None
                      and exc.details.get("candidate_issue") in {
                          "not_in_text", "position_mismatch", "ambiguous_quote", "literal_mismatch",
                      }):
                    invalid_rejections[key] = invalid_rejections.get(key, 0) + 1
                    issue = exc.details["candidate_issue"]
                    if invalid_reasons is not None:
                        invalid_reasons[issue] = invalid_reasons.get(issue, 0) + 1
                elif strict:
                    raise
                result.append(None)
        clean[key] = result
    return clean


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
            user += (
                "\n每条 evidence 必须从【已确认正文】逐字复制一个连续的、足以支持条目内容的原文片段；"
                "逐项核对标点、姓名、物品标记，禁止改写、拼接、补词和引用标题、摘要、已有台账或其他章。"
                "如原文片段重复，扩大到唯一且完整的上下文；无法找到唯一、可信引文就不输出该候选，"
                "不要猜测 evidence_start/evidence_end 或上报来源、版本。"
                "否定、传闻、预告、假设、人物自我评价不代表当前客观状态；不要写成已发生事实。"
                "只输出证据明确的实际变化，宁可少写，也不要捏造。"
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
                parsed, result = service.generate_json(
                    endpoint="ledger:extract",
                    system=system,
                    user=user,
                    task="ledger_extraction",
                    thinking=False,
                )
                # A syntactically complete object can still be only part of
                # the intended extraction, including an apparent no_changes.
                if result.finish_reason in ("cancelled", "canceled"):
                    raise AppError(499, "AI_CANCELLED", "台账提取已取消", False)
                if result.finish_reason == "length":
                    raise AppError(502, "LLM_TRUNCATED", "台账提取结果被截断", True)
                if result.finish_reason not in (None, "stop"):
                    raise AppError(502, "LLM_INCOMPLETE", "模型未完整返回台账结果", False)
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
            elif parsed.get("no_changes") is True and any(
                parsed.get(key, []) != [] for key in ("facts", "relations", "events")
            ):
                # A contradictory batch is not a partial extraction. In
                # particular, do not apply its entries while reporting a no-op.
                schema_error = "no_changes=true 时事实、关系与事件必须为空数组"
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
                no_changes=no_changes,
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
