"""Agent 交接摘要 API（方案 §4.4 第 10 步 / C3）。

三个端点，对应「预览 → 保存 → 回看」三步：

- POST ...:handoff：生成草稿（默认调一次模型；额度不足或失败改成确定性
  草稿），**不落库**；
- PUT .../handoff：保存作者改过的版本；
- GET .../handoff：读已保存的版本，并判定来源是否失效。

为什么生成不直接落库：交接会被下一轮当成起点引用，作者必须先看到、能改。
为什么来源由服务端重算：hash 是「作者改没改稿」的凭据，作者能改它就不成立了。
"""

from __future__ import annotations

import time

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.agent.schemas import (
    AgentHandoffGenerate,
    AgentHandoffRead,
    AgentHandoffSave,
)
from app.config import get_settings
from app.db import get_db
from app.errors import AppError
from app.llm import LLMService, build_provider
from app.models import AgentRun, Project, utc_now_iso
from app.schemas import GenerationMeta
from app.services import agent_handoff

router = APIRouter(tags=["agent"])


def _project(session: Session, project_id: str) -> Project:
    project = session.get(Project, project_id)
    if project is None:
        raise AppError(404, "PROJECT_NOT_FOUND", "项目不存在")
    return project


def _run(session: Session, project_id: str, run_id: str) -> AgentRun:
    run = session.get(AgentRun, run_id)
    if run is None or run.project_id != project_id:
        raise AppError(404, "AGENT_RUN_NOT_FOUND", "Agent 运行不存在")
    return run


def _read(
    payload: dict,
    *,
    project: Project,
    sources: list[dict] | None = None,
    stale: bool | None = None,
    saved: bool = False,
    meta: GenerationMeta | None = None,
) -> AgentHandoffRead:
    """统一出口：字段、Markdown 与来源状态都按同一份数据生成。"""
    merged = dict(payload)
    if sources is not None:
        merged["sources"] = sources
    data = agent_handoff.as_read(merged, stale=stale, saved=saved)
    data["markdown"] = agent_handoff.to_markdown(
        merged, project_title=project.title
    )
    data["meta"] = meta
    return AgentHandoffRead(**data)


def _model_draft(
    *,
    session: Session,
    project: Project,
    run: AgentRun,
    steps: list,
    proposals: list,
    sources: list[dict],
    fallback: dict,
) -> tuple[dict, GenerationMeta, list[str]]:
    """一次模型调用整理交接；失败由调用方回退，这里不吞异常。"""
    settings = get_settings()
    provider = build_provider(settings)
    try:
        service = LLMService(
            provider=provider,
            session=session,
            project_id=project.id,
            max_output_tokens=min(
                settings.max_output_tokens, agent_handoff.HANDOFF_TOKEN_BUDGET
            ),
            # 只给 1 次：交接失败有确定性回退，重试等于再花一次钱买同一份内容。
            max_attempts=1,
            deadline=time.monotonic() + settings.ai_request_deadline_seconds,
            # 归因到本轮 Run：llm_calls 能看出这笔钱花在哪。
            run_id=run.id,
        )
        system, user = agent_handoff.build_prompt(run, steps, proposals, sources)
        parsed, result = service.generate_json(
            endpoint="agent:handoff",
            system=system,
            user=user,
            task="agent_handoff",
        )
    finally:
        close = getattr(provider, "close", None)
        if callable(close):
            close()

    draft, warnings = agent_handoff.normalize(parsed, fallback=fallback)
    meta = GenerationMeta(
        model=result.model,
        prompt_tokens=result.prompt_tokens,
        completion_tokens=result.completion_tokens,
    )
    return draft, meta, warnings


@router.post(
    "/projects/{project_id}/agent/runs/{run_id}:handoff",
    response_model=AgentHandoffRead,
)
def generate_handoff(
    project_id: str,
    run_id: str,
    payload: AgentHandoffGenerate,
    session: Session = Depends(get_db),
) -> AgentHandoffRead:
    """生成交接草稿：默认用一次模型调用，失败或额度不足改确定性草稿。"""
    project = _project(session, project_id)
    run = _run(session, project_id, run_id)
    steps = agent_handoff.load_steps(session, run.id)
    proposals = agent_handoff.load_proposals(session, run.id)
    sources = agent_handoff.collect_sources(session, run, steps)
    fallback = agent_handoff.deterministic_draft(run, steps, proposals)

    generator = "deterministic"
    reason: str | None = agent_handoff.FALLBACK_AUTHOR
    notes: list[str] = []
    draft: dict = fallback
    meta: GenerationMeta | None = None

    if not payload.use_model:
        notes.append("按你的选择本次没有调用模型，内容来自执行记录。")
    elif agent_handoff.remaining_tokens(run) < agent_handoff.HANDOFF_TOKEN_BUDGET:
        reason = agent_handoff.FALLBACK_BUDGET
        notes.append(
            f"本轮剩余额度不足 {agent_handoff.HANDOFF_TOKEN_BUDGET} tokens，"
            "没有调用模型；内容来自执行记录。"
        )
    else:
        try:
            draft, meta, warnings = _model_draft(
                session=session,
                project=project,
                run=run,
                steps=steps,
                proposals=proposals,
                sources=sources,
                fallback=fallback,
            )
            generator = "model"
            reason = None
            notes.extend(warnings)
        except AppError as exc:
            reason = agent_handoff.FALLBACK_PROVIDER
            notes.append(
                f"模型调用失败（{exc.code}），已改用执行记录整理；稍后可以再生成一次。"
            )

    if run.status in {"queued", "running"}:
        notes.append("本轮还在执行，这份交接可能不完整；结束后可以重新生成。")

    stored = {
        "version": agent_handoff.HANDOFF_VERSION,
        "run_id": run.id,
        "goal": draft.get("goal") or run.user_goal,
        "confirmed": list(draft.get("confirmed") or []),
        "open": list(draft.get("open") or []),
        "rejected": list(draft.get("rejected") or []),
        "next_steps": list(draft.get("next_steps") or []),
        "generator": generator,
        "fallback_reason": reason,
        "notes": notes,
        "sources": sources,
        "created_at": utc_now_iso(),
        "saved_at": None,
    }
    stale, report = agent_handoff.stale_report(session, stored)
    return _read(
        stored, project=project, sources=report, stale=stale, meta=meta
    )


@router.put(
    "/projects/{project_id}/agent/runs/{run_id}/handoff",
    response_model=AgentHandoffRead,
)
def save_handoff(
    project_id: str,
    run_id: str,
    payload: AgentHandoffSave,
    session: Session = Depends(get_db),
) -> AgentHandoffRead:
    """保存作者改过的交接；来源与 hash 由服务端按当前正文重算。"""
    project = _project(session, project_id)
    run = _run(session, project_id, run_id)
    goal = payload.goal.strip()
    if not goal:
        raise AppError(
            422, "AGENT_HANDOFF_EMPTY_GOAL", "交接的目标不能为空", False
        )
    steps = agent_handoff.load_steps(session, run.id)
    # 作者可能刚改过正文：旧的 hash 不能再冒充有效，一律按当前正文重算。
    sources = agent_handoff.collect_sources(session, run, steps)
    stored = {
        "version": agent_handoff.HANDOFF_VERSION,
        "run_id": run.id,
        "goal": goal,
        "confirmed": agent_handoff.clean_items(payload.confirmed),
        "open": agent_handoff.clean_items(payload.open),
        "rejected": agent_handoff.clean_items(payload.rejected),
        "next_steps": agent_handoff.clean_items(payload.next_steps),
        "generator": payload.generator,
        "fallback_reason": payload.fallback_reason,
        "notes": agent_handoff.clean_items(payload.notes),
        "sources": sources,
        "created_at": payload.created_at or utc_now_iso(),
        "saved_at": utc_now_iso(),
    }
    run.handoff_json = agent_handoff.encode(stored)
    session.commit()
    stale, report = agent_handoff.stale_report(session, stored)
    return _read(stored, project=project, sources=report, stale=stale, saved=True)


@router.get(
    "/projects/{project_id}/agent/runs/{run_id}/handoff",
    response_model=AgentHandoffRead | None,
)
def get_handoff(
    project_id: str,
    run_id: str,
    session: Session = Depends(get_db),
) -> AgentHandoffRead | None:
    """读已保存的交接；没有就返回 null（前端据此显示「还没生成」）。"""
    project = _project(session, project_id)
    run = _run(session, project_id, run_id)
    stored = agent_handoff.decode(run)
    if stored is None:
        return None
    stale, report = agent_handoff.stale_report(session, stored)
    return _read(stored, project=project, sources=report, stale=stale, saved=True)
