"""有界 Agent 执行器：模型决定动作，代码执行授权与事务边界。"""

from __future__ import annotations

import hashlib
import json
import logging
import time
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.agent.base import AgentDecision
from app.agent.transcript import (
    TranscriptAppend,
    append_message,
    transcript_at_limit,
    transcript_usage,
)
from app.agent.tools import ToolContext, ToolRegistry, build_registry, writing_visibility
from app.errors import AppError
from app.llm import LLMService, build_provider
from app.llm.service import parse_json_text
from app.models import (
    AgentConversation,
    AgentDraft,
    AgentMessage,
    AgentProposal,
    AgentRun,
    AgentRunStep,
    Node,
    Project,
    utc_now_iso,
)
from app.path_service import compute_path_to_node

PROMPT_VERSION = "v2"
PROMPT_PATH = Path(__file__).resolve().parent / "prompts" / f"{PROMPT_VERSION}.md"
ALLOWED_TOOL_NAMES = (
    "get_project_snapshot",
    "search_story",
    "read_source",
    "get_story_state",
    "list_setting_items",
    "generate_content_draft",
    "check_content_draft",
    "review_content_draft",
    "revise_content_draft",
    "create_content_proposal",
)

logger = logging.getLogger(__name__)


@dataclass
class RuntimeResult:
    run: AgentRun
    steps: list[AgentRunStep] = field(default_factory=list)
    proposals: list[AgentProposal] = field(default_factory=list)


def load_prompt() -> tuple[str, str]:
    text = PROMPT_PATH.read_text(encoding="utf-8").strip()
    return text, hashlib.sha256(text.encode("utf-8")).hexdigest()


def recover_interrupted_runs(session: Session) -> list[str]:
    """把中断的 running 标 partial；心跳还新鲜的留给它的持有者。"""
    from app.config import get_settings

    stale_before = datetime.now(timezone.utc) - timedelta(
        seconds=max(1, int(get_settings().agent_run_stale_seconds))
    )
    interrupted = session.scalars(
        select(AgentRun).where(AgentRun.status == "running")
    ).all()
    for run in interrupted:
        # 只看心跳/启动时间；updated_at 可能因为别的字段更新而变新。
        stamp = _parse_iso(run.heartbeat_at or run.started_at)
        if stamp is not None and stamp > stale_before:
            # 另一个 worker 正在跑这个 Run，启动恢复不能把它标 partial。
            continue
        run.status = "partial"
        run.error_code = "AGENT_INTERRUPTED"
        run.error_message = "服务中断，已保留最后完成的步骤"
        run.finished_at = utc_now_iso()
        steps = session.scalars(
            select(AgentRunStep).where(
                AgentRunStep.run_id == run.id,
                AgentRunStep.status == "running",
            )
        ).all()
        for step in steps:
            step.status = "partial"
            step.error_code = step.error_code or "AGENT_INTERRUPTED"
            step.finished_at = utc_now_iso()
    queued = session.scalars(
        select(AgentRun).where(AgentRun.status == "queued")
    ).all()
    session.commit()
    return [run.id for run in queued]


def _parse_iso(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def fail_stale_runs(
    session: Session, timeout_seconds: int | None = None
) -> int:
    """把超过 provider 时限 + 宽限仍无心跳的 running Run 标为 partial。"""
    from app.config import get_settings

    timeout = (
        timeout_seconds
        if timeout_seconds is not None
        else int(get_settings().agent_run_stale_seconds)
    )
    cutoff = datetime.now(timezone.utc) - timedelta(seconds=max(1, timeout))
    stale: list[AgentRun] = []
    for run in session.scalars(
        select(AgentRun).where(AgentRun.status == "running")
    ).all():
        stamp = _parse_iso(run.heartbeat_at or run.started_at or run.updated_at)
        if stamp is None or stamp > cutoff:
            continue
        now = utc_now_iso()
        run.status = "partial"
        run.error_code = "AGENT_STALE"
        run.error_message = f"运行超过 {timeout} 秒无心跳，已标记为可恢复"
        run.finished_at = now
        run.updated_at = now
        steps = session.scalars(
            select(AgentRunStep).where(
                AgentRunStep.run_id == run.id,
                AgentRunStep.status == "running",
            )
        ).all()
        for step in steps:
            step.status = "partial"
            step.error_code = step.error_code or "AGENT_STALE"
            step.finished_at = now
        stale.append(run)
    if stale:
        session.commit()
    return len(stale)


def watchdog_loop(
    session_factory: Callable[[], Session],
    stop_event: Any,
    *,
    interval_seconds: int | None = None,
    timeout_seconds: int | None = None,
) -> None:
    from app.config import get_settings

    settings = get_settings()
    interval = (
        interval_seconds
        if interval_seconds is not None
        else int(settings.agent_watchdog_interval_seconds)
    )
    timeout = (
        timeout_seconds
        if timeout_seconds is not None
        else int(settings.agent_run_stale_seconds)
    )
    while not stop_event.wait(max(1, interval)):
        try:
            with session_factory() as session:
                fail_stale_runs(session, timeout)
        except Exception:  # noqa: BLE001 - 看门狗不能因单次失败退出
            logger.exception("agent watchdog tick failed")


def _sync_current_step(session: Session, run: AgentRun) -> None:
    """恢复时从持久化步骤游标继续，避免新步骤复用旧 sequence。"""
    rows = session.scalars(
        select(AgentRunStep.sequence).where(AgentRunStep.run_id == run.id)
    ).all()
    persisted_max = max([int(item) for item in rows] or [0])
    run.current_step = max(int(run.current_step or 0), persisted_max)


def _touch_run(run: AgentRun, *, started: bool = False) -> None:
    now = utc_now_iso()
    run.heartbeat_at = now
    run.updated_at = now
    if started and run.started_at is None:
        run.started_at = now


def _external_stop_reason(session: Session, run: AgentRun) -> str | None:
    """识别取消或看门狗等外部状态变更，避免旧线程继续执行副作用。"""
    session.refresh(run)
    if run.status != "running":
        return "superseded"
    if run.cancel_requested:
        return "cancelled"
    return None


def stop_for_transcript_limit(session: Session, run: AgentRun) -> None:
    """transcript 已达硬上限：保留现有协议消息并停止当前 Run。"""

    now = utc_now_iso()
    run.status = "partial"
    run.error_code = "AGENT_TRANSCRIPT_LIMIT"
    run.error_message = (
        "当前 Run 的完整协议消息已达到字符或字节上限；"
        "请开始新一轮对话继续。"
    )
    run.finished_at = now
    steps = session.scalars(
        select(AgentRunStep).where(
            AgentRunStep.run_id == run.id,
            AgentRunStep.status == "running",
        )
    ).all()
    for step in steps:
        step.status = "partial"
        step.error_code = step.error_code or "AGENT_TRANSCRIPT_LIMIT"
        step.result_summary = (
            step.result_summary
            or "协议消息达到单 Run 上限，运行已停止"
        )
        step.finished_at = now
    _touch_run(run)
    session.commit()


def _append_protocol_message(
    session: Session,
    run: AgentRun,
    role: str,
    payload: dict[str, Any],
    *,
    commit: bool = True,
) -> TranscriptAppend:
    result = append_message(
        session,
        run,
        role,
        payload,
        commit=commit,
    )
    return result


def _canonical_arguments(arguments: dict[str, Any]) -> str:
    return json.dumps(
        arguments,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )


def _tool_call_signature(tool_name: str, arguments_json: str | None) -> str:
    """同工具、同参数使用稳定 JSON 指纹；兼容旧步骤的非规范 JSON。"""
    try:
        parsed = parse_json_text(arguments_json or "{}")
        canonical = _canonical_arguments(parsed if isinstance(parsed, dict) else {})
    except (TypeError, ValueError):
        canonical = str(arguments_json or "")
    return f"{tool_name}\n{canonical}"


def _load_tool_call_counts(session: Session, run_id: str) -> Counter[str]:
    rows = session.execute(
        select(AgentRunStep.tool_name, AgentRunStep.arguments_json).where(
            AgentRunStep.run_id == run_id,
            AgentRunStep.kind == "tool_call",
        )
    ).all()
    return Counter(
        _tool_call_signature(str(tool_name or ""), arguments_json)
        for tool_name, arguments_json in rows
    )


def _serialize_steps(steps: list[AgentRunStep]) -> list[dict[str, Any]]:
    return [
        {
            "id": step.id,
            "sequence": step.sequence,
            "kind": step.kind,
            "tool_name": step.tool_name,
            "status": step.status,
            "summary": step.result_summary,
            "source_refs": parse_json_text(step.source_refs_json or "[]"),
            "error_code": step.error_code,
            "model": step.model,
            "prompt_tokens": step.prompt_tokens,
            "completion_tokens": step.completion_tokens,
            "latency_ms": step.latency_ms,
            "started_at": step.started_at,
            "finished_at": step.finished_at,
        }
        for step in steps
    ]


def _provider_for(settings: Any, override: Any | None = None):
    return override if override is not None else build_provider(settings)


def run_agent(
    session: Session,
    run_id: str,
    *,
    provider_override: Any | None = None,
    tool_registry: ToolRegistry | None = None,
) -> RuntimeResult:
    """执行到完成、等待用户、失败或预算终点；不在模型请求期间持写事务。"""
    from app.config import get_settings

    run = session.get(AgentRun, run_id)
    if run is None:
        raise AppError(404, "AGENT_RUN_NOT_FOUND", "Agent 运行不存在")
    if run.status in {"completed", "cancelled", "waiting_for_user"}:
        return _result_for_run(session, run)
    # 所有入口都通过 compare-and-set 抢占 queued，避免 HTTP worker 与显式
    # resume/测试注入同时运行。已由另一个 worker 抢占时只返回当前快照。
    claimed = session.execute(
        update(AgentRun)
        .where(AgentRun.id == run.id, AgentRun.status == "queued")
        .values(status="running")
    ).rowcount
    session.commit()
    session.refresh(run)
    if not claimed and run.status == "running":
        return _result_for_run(session, run)
    if run.status in {"partial", "failed"} and run.resume_count >= 3:
        raise AppError(409, "AGENT_RESUME_LIMIT", "该运行已达到恢复次数上限", False)

    project = session.get(Project, run.project_id)
    if project is None:
        raise AppError(404, "PROJECT_NOT_FOUND", "项目不存在")
    if run.status in {"partial", "failed"}:
        run.resume_count += 1
    if run.status != "running":
        run.status = "running"
    run.error_code = None
    run.error_message = None
    _sync_current_step(session, run)
    _touch_run(run, started=True)
    session.commit()

    settings = get_settings()
    prompt, prompt_hash = load_prompt()
    run.prompt_version = PROMPT_VERSION
    run.prompt_hash = prompt_hash
    registry = tool_registry or build_registry()
    tool_catalog = registry.describe()
    deadline = time.monotonic() + max(1, settings.ai_request_deadline_seconds)

    # 模型上下文只由完整协议消息重建；步骤表仅用于 UI。
    def visibility_for_run():
        return writing_visibility(ToolContext(session=session, project=project, run=run, path=[]))

    visibility = None
    messages = _load_messages(session, run)
    if not messages:
        initial_message = _append_protocol_message(
            session,
            run,
            "user",
            {"role": "user", "content": visibility_for_run().safe(run.user_goal)},
        )
        if initial_message.rejected or initial_message.limit_reached:
            stop_for_transcript_limit(session, run)
            return _result_for_run(session, run)
        messages = _load_messages(session, run)
    tool_call_counts = _load_tool_call_counts(session, run.id)

    try:
        while run.agent_decisions < run.max_agent_decisions:
            if transcript_at_limit(transcript_usage(session, run.id)):
                stop_for_transcript_limit(session, run)
                break
            stop_reason = _external_stop_reason(session, run)
            if stop_reason is not None:
                if stop_reason == "cancelled":
                    run.status = "cancelled"
                    run.finished_at = utc_now_iso()
                    _touch_run(run)
                    session.commit()
                break
            if time.monotonic() >= deadline:
                run.status = "partial"
                run.error_code = "AGENT_DEADLINE"
                run.error_message = "运行已达到总时限"
                run.finished_at = utc_now_iso()
                session.commit()
                break
            if run.prompt_tokens + run.completion_tokens > run.max_tokens:
                run.status = "partial"
                run.error_code = "AGENT_TOKEN_BUDGET"
                run.error_message = "Agent token 预算已耗尽"
                run.finished_at = utc_now_iso()
                _touch_run(run)
                session.commit()
                break

            decision_step = AgentRunStep(
                run_id=run.id,
                sequence=run.current_step + 1,
                kind="assistant_decision",
                status="running",
                started_at=utc_now_iso(),
            )
            session.add(decision_step)
            run.current_step = decision_step.sequence
            run.agent_decisions += 1
            if run.provider_calls >= run.max_provider_calls:
                run.status = "partial"
                run.error_code = "AGENT_PROVIDER_BUDGET"
                run.error_message = "Provider 请求次数已耗尽"
                run.finished_at = utc_now_iso()
                _touch_run(run)
                session.commit()
                break
            # 实际发出请求前先扣 provider 预算并持久化心跳；失败请求也计数。
            run.provider_calls += 1
            _touch_run(run)
            session.commit()

            provider = _provider_for(settings, provider_override)
            service = LLMService(
                provider=provider,
                session=session,
                project_id=run.project_id,
                max_output_tokens=3200,
                max_attempts=1,
                deadline=deadline,
                run_id=run.id,
                step_id=decision_step.id,
            )
            started = time.perf_counter()
            try:
                visibility = visibility_for_run()
                payload, llm_result = service.generate_agent_decision(
                    endpoint="agent:decide",
                    system=f"{prompt}\n\n【工具目录】\n{json.dumps(tool_catalog, ensure_ascii=False)}",
                    messages=visibility.safe_value(messages),
                    step_id=decision_step.id,
                )
                payload = visibility.safe_value(payload)
                decision = AgentDecision.from_payload(payload)
            except Exception as exc:
                stop_reason = _external_stop_reason(session, run)
                step_code = getattr(exc, "code", "AGENT_PROTOCOL")
                step_message = (visibility.safe(getattr(exc, "message", str(exc)))[:500]
                                if visibility is not None else "无法核验本轮写作可见性")
                decision_step.status = "error"
                decision_step.error_code = step_code
                decision_step.result_summary = step_message
                decision_step.finished_at = utc_now_iso()
                if stop_reason is not None:
                    if stop_reason == "cancelled":
                        run.status = "cancelled"
                        run.finished_at = utc_now_iso()
                    _touch_run(run)
                    session.commit()
                    break
                run.status = "failed"
                run.error_code = step_code
                run.error_message = step_message
                run.finished_at = utc_now_iso()
                _touch_run(run)
                session.commit()
                break
            finally:
                close = getattr(provider, "close", None)
                if callable(close) and provider_override is None:
                    close()

            # 模型请求期间不持有写事务；返回后先读取外部状态，再写入本次
            # 实际调用与 token，避免 refresh 覆盖尚未提交的计数。
            stop_reason = _external_stop_reason(session, run)
            run.prompt_tokens += llm_result.prompt_tokens or 0
            run.completion_tokens += llm_result.completion_tokens or 0
            decision_step.model = llm_result.model
            decision_step.prompt_tokens = llm_result.prompt_tokens
            decision_step.completion_tokens = llm_result.completion_tokens
            decision_step.latency_ms = int(
                (time.perf_counter() - started) * 1000
            )
            decision_step.status = "success"
            decision_step.result_summary = (
                decision.message[:500] if decision.message else decision.tool_name
            )
            decision_step.finished_at = utc_now_iso()
            if stop_reason is not None:
                if stop_reason == "cancelled":
                    run.status = "cancelled"
                    run.finished_at = utc_now_iso()
                _touch_run(run)
                session.commit()
                break
            if decision.plan:
                run.plan_json = json.dumps(decision.plan, ensure_ascii=False)
            if run.prompt_tokens + run.completion_tokens > run.max_tokens:
                run.status = "partial"
                run.error_code = "AGENT_TOKEN_BUDGET"
                run.error_message = "Agent token 预算已耗尽"
                run.finished_at = utc_now_iso()
                _touch_run(run)
                session.commit()
                break

            assistant_payload = {
                "role": "assistant",
                "content": json.dumps(payload, ensure_ascii=False),
            }
            _touch_run(run)
            assistant_message = _append_protocol_message(
                session, run, "assistant", assistant_payload
            )
            if assistant_message.rejected or assistant_message.limit_reached:
                stop_for_transcript_limit(session, run)
                break
            messages = _load_messages(session, run)

            if decision.kind == "ask_user":
                run.status = "waiting_for_user"
                run.waiting_reason = decision.message
                run.finished_at = utc_now_iso()
                _touch_run(run)
                session.commit()
                break
            if decision.kind == "final":
                run.status = "completed"
                run.waiting_reason = None
                # 必须保存答复正文：`final` 的语义是「直接回答用户」，不产生
                # 工具步骤也没有提案，如果只改状态，用户界面上什么都看不到。
                run.final_answer = decision.message
                run.finished_at = utc_now_iso()
                _touch_run(run)
                session.commit()
                break

            if not decision.tool_name or decision.tool_name not in ALLOWED_TOOL_NAMES:
                run.status = "failed"
                run.error_code = "AGENT_TOOL_UNAUTHORIZED"
                run.error_message = f"未授权工具：{decision.tool_name or '(未指定)'}"
                run.finished_at = utc_now_iso()
                _touch_run(run)
                session.commit()
                break
            if run.tool_calls >= run.max_tool_calls:
                run.status = "partial"
                run.error_code = "AGENT_TOOL_BUDGET"
                run.error_message = "工具调用次数已耗尽"
                run.finished_at = utc_now_iso()
                _touch_run(run)
                session.commit()
                break

            # 越权项目由 ToolContext 强制使用 run.project_id。
            path = compute_path_to_node(
                session,
                project,
                session.get(Node, run.target_node_id)
                if run.target_node_id
                else project.active_node_id
                and session.get(Node, project.active_node_id),
            ) if run.target_node_id or project.active_node_id else []
            tool_context = ToolContext(
                session=session,
                project=project,
                run=run,
                path=path,
            )
            tool_step = AgentRunStep(
                run_id=run.id,
                sequence=run.current_step + 1,
                kind="tool_call",
                tool_name=decision.tool_name,
                status="running",
                arguments_json=_canonical_arguments(decision.arguments),
                started_at=utc_now_iso(),
            )
            session.add(tool_step)
            run.current_step = tool_step.sequence
            signature = _tool_call_signature(
                decision.tool_name, tool_step.arguments_json
            )
            repeated = tool_call_counts[signature] >= 2
            tool_call_counts[signature] += 1
            if not repeated:
                run.tool_calls += 1
            _touch_run(run)
            session.commit()
            tool_context.current_step_id = tool_step.id

            stop_reason = _external_stop_reason(session, run)
            if stop_reason is not None:
                tool_step.status = "partial"
                tool_step.finished_at = utc_now_iso()
                if stop_reason == "cancelled":
                    run.status = "cancelled"
                    run.finished_at = utc_now_iso()
                _touch_run(run)
                session.commit()
                break

            if repeated:
                tool_result = {
                    "status": "terminal_error",
                    "summary": "相同工具与参数已执行两次，请调整参数或改用其他工具",
                    "data": {},
                    "source_refs": [],
                    "warnings": [],
                    "error": {
                        "code": "AGENT_REPEATED_TOOL_CALL",
                        "message": "同一 Run 中相同工具与参数最多执行 2 次",
                        "retryable": False,
                    },
                }
                tool_step.status = "error"
                tool_step.error_code = "AGENT_REPEATED_TOOL_CALL"
                tool_step.result_summary = tool_result["summary"]
            else:
                try:
                    tool_result = registry.execute(
                        decision.tool_name, decision.arguments, tool_context
                    )
                    tool_result = visibility.safe_value(tool_result)
                    tool_step.status = "success"
                    tool_step.result_summary = str(
                        tool_result.get("summary") or ""
                    )[:1000]
                    tool_step.source_refs_json = json.dumps(
                        tool_result.get("source_refs") or [],
                        ensure_ascii=False,
                    )
                except AppError as exc:
                    tool_result = {
                        "status": "terminal_error",
                        "summary": exc.message,
                        "data": {},
                        "source_refs": [],
                        "warnings": [],
                        "error": {
                            "code": exc.code,
                            "message": exc.message,
                            "retryable": exc.retryable,
                        },
                    }
                    tool_step.status = "error"
                    tool_step.error_code = exc.code
                    tool_step.result_summary = visibility.safe(exc.message)[:500]
                except Exception as exc:  # noqa: BLE001
                    tool_result = {
                        "status": "terminal_error",
                        "summary": "工具执行失败",
                        "data": {},
                        "source_refs": [],
                        "warnings": [],
                        "error": {
                            "code": "AGENT_TOOL_ERROR",
                            "message": str(exc)[:300],
                            "retryable": False,
                        },
                    }
                    tool_step.status = "error"
                    tool_step.error_code = "AGENT_TOOL_ERROR"
                    tool_step.result_summary = visibility.safe(str(exc))[:500]
            tool_result = visibility.safe_value(tool_result)
            tool_step.finished_at = utc_now_iso()
            tool_message = _append_protocol_message(
                session,
                run,
                "tool",
                {
                    "role": "tool",
                    "tool_call_id": decision.tool_name,
                    "content": json.dumps(tool_result, ensure_ascii=False),
                },
            )
            if tool_message.rejected or tool_message.limit_reached:
                stop_for_transcript_limit(session, run)
                break
            messages = _load_messages(session, run)
            _touch_run(run)
            session.commit()
        else:
            run.status = "partial"
            run.error_code = "AGENT_DECISION_BUDGET"
            run.error_message = "Agent 决策轮次已耗尽"
            run.finished_at = utc_now_iso()
            session.commit()

        # 如果模型最后只调了工具而没有 final，则保持 partial，留给用户显式继续。
        if run.status == "running":
            run.status = "partial"
            run.error_code = "AGENT_UNSETTLED"
            run.error_message = "运行在完成前结束"
            run.finished_at = utc_now_iso()
            _touch_run(run)
            session.commit()
    except Exception as exc:
        session.rollback()
        run = session.get(AgentRun, run_id)
        if run is not None:
            run.status = "failed"
            run.error_code = getattr(exc, "code", "AGENT_RUNTIME_ERROR")
            run.error_message = (visibility.safe(getattr(exc, "message", str(exc)))[:500]
                                 if visibility is not None else "无法核验本轮写作可见性")
            run.finished_at = utc_now_iso()
            _touch_run(run)
            session.commit()
    return _result_for_run(session, run)


def _load_messages(session: Session, run: AgentRun) -> list[dict[str, Any]]:
    rows = session.scalars(
        select(AgentMessage)
        .where(AgentMessage.run_id == run.id)
        .order_by(AgentMessage.sequence, AgentMessage.id)
    ).all()
    parsed: list[dict[str, Any]] = []
    for row in rows:
        try:
            value = parse_json_text(row.provider_message_json)
            if isinstance(value, dict):
                parsed.append(value)
        except ValueError:
            continue
    return parsed


def _result_for_run(session: Session, run: AgentRun) -> RuntimeResult:
    steps = list(
        session.scalars(
            select(AgentRunStep)
            .where(AgentRunStep.run_id == run.id)
            .order_by(AgentRunStep.sequence, AgentRunStep.id)
        )
    )
    proposals = list(
        session.scalars(
            select(AgentProposal)
            .where(AgentProposal.run_id == run.id)
            .order_by(AgentProposal.created_at, AgentProposal.id)
        )
    )
    return RuntimeResult(run=run, steps=steps, proposals=proposals)

