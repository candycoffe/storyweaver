"""正文确定性检查与单次语义评审。"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy.orm import Session

from app.config import get_settings
from app.llm import LLMService, build_provider
from app.llm.style_contract import (
    audit_text,
    compile_style_contract,
    relax_contract,
    relaxed_checks,
)
from app.models import Node, Project
from app.services.review_state import ReviewState, load_review_state
from app.services.consistency_audit import Conflict, audit_draft
from app.services.ledger_patch import LedgerOverlay
from app.services.semantic_audit import run_semantic_audit


@dataclass(frozen=True)
class ContentCheck:
    audit: dict[str, Any]
    conflicts: list[Conflict]


@dataclass(frozen=True)
class ContentReview:
    review: dict[str, Any]
    model: str | None = None
    prompt_tokens: int = 0
    completion_tokens: int = 0
    latency_ms: int | None = None
    warning: str | None = None


def check_once(
    *,
    session: Session,
    project: Project,
    node: Node,
    active_path: list[Node],
    text: str,
    relaxed_rule_ids: list[str] | None = None,
    overlay: LedgerOverlay | None = None,
    include_warnings: bool = False,
) -> ContentCheck:
    """运行确定性 lint 与台账冲突检查，不调用模型、不重写正文。"""

    relaxed = relaxed_rule_ids or []
    base_contract = compile_style_contract(project)
    contract = relax_contract(base_contract, relaxed)
    suppressed = relaxed_checks(base_contract, relaxed)
    audit = audit_text(text, contract, suppressed_checks=suppressed)
    conflicts = audit_draft(
        session,
        project,
        node,
        text,
        active_path,
        overlay=overlay,
    )
    if not include_warnings:
        conflicts = [item for item in conflicts if item.severity == "error"]
    return ContentCheck(audit=audit, conflicts=conflicts)


def review_once(
    *,
    session: Session,
    project: Project,
    node: Node,
    active_path: list[Node],
    text: str,
    mode: str = "generate",
    provider_factory: Callable[[object], object] = build_provider,
    run_id: str | None = None,
    step_id: str | None = None,
    reuse_success: bool = False,
    overlay: LedgerOverlay | None = None,
    state: ReviewState | None = None,
) -> ContentReview:
    """发起至多一次语义评审 provider 请求；模型错误降级为可读报告。"""

    state = state or load_review_state(session, project, node, overlay)
    active_path = list(state.path)
    settings = get_settings()
    provider = provider_factory(settings)
    try:
        service = LLMService(
            provider=provider,
            session=session,
            project_id=project.id,
            max_output_tokens=min(settings.max_output_tokens, 1400),
            max_attempts=1,
            run_id=run_id,
            step_id=step_id,
        )
        review = run_semantic_audit(
            service=service,
            project=project,
            node=node,
            text=text,
            facts=list(state.facts),
            relations=list(state.relations),
            events=list(state.open_events),
            mode=mode,
            active_path=active_path,
            reuse_success=reuse_success,
            overlay_hash=state.overlay_hash,
        )
    finally:
        close = getattr(provider, "close", None)
        if callable(close):
            close()
    result = service.last_result
    return ContentReview(
        review=review,
        model=result.model if result is not None else None,
        prompt_tokens=result.prompt_tokens if result is not None else 0,
        completion_tokens=(
            result.completion_tokens if result is not None else 0
        ),
        latency_ms=service.last_latency_ms,
        warning=str(review.get("message") or "")
        if review.get("status") == "error"
        else None,
    )
