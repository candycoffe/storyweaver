"""故事树与节点 API（设计说明 2.2 / 3.1 / 5.2）。

W1 读写闭环：树读取、节点新建/编辑/删除、选中切换路径、标记结尾，
以及由 mock provider 提供的候选生成。正文生成与历史版本属于 W2，
不在此处实现。
"""

from __future__ import annotations

import asyncio
import json
import logging
import threading
import time
from collections.abc import Callable
from typing import Any

from fastapi import APIRouter, Depends, Request, Response, status
from fastapi.responses import StreamingResponse
from pydantic import ValidationError
from sqlalchemy import exists, func, select, update
from sqlalchemy.orm import Session, aliased

from app.config import get_settings
from app.db import get_db, session_factory_for
from app.errors import AppError
from app.llm import LLMService, build_provider
from app.llm.ledger_extraction import run_ledger_extraction
from app.llm.context import (
    build_candidates_prompt,
    build_content_directions_prompt,
    build_opening_candidates_prompt,
)
from app.llm.context_manifest import ALL_SOURCES, ContextPolicy, SCOPE_TARGET_PATH
from app.llm.context_pack import (
    ContentContext,
    build_content_context,
    fit_context_user,
    render_event_block,
    render_fact_block,
    render_relation_block,
    select_ledger_evidence,
)
from app.llm.direction_patch import (
    build_direction_patch_prompt,
    parse_direction_patch_output,
)
from app.llm.generation_settings import (
    apply_generation_settings,
    render_generation_settings,
    render_author_constraints,
    resolve_generation_settings,
)
from app.llm.long_polish import (
    MIN_OUTPUT_RATIO,
    build_long_polish_prompt,
    split_long_text,
)
from app.llm.outline import render_outline_block
from app.llm.sanitize import sanitize_generated_content
from app.llm.style_contract import (
    audit_text,
    compile_style_contract,
    detect_direction_conflicts,
    relax_contract,
    relaxed_checks,
    relaxed_rule_labels,
    static_directions,
    style_hash,
)
from app.services import (
    ai_cancel,
    content_generation,
    content_review,
    content_save,
    ledger,
    ledger_sync,
    local_edit,
    outline,
)
from app.services.consistency_audit import Conflict, audit_draft, load_entities
from app.services import continuation_flow
from app.services.review_state import ReviewState, load_review_state
from app.services.direction_audit import audit_direction
from app.services.ledger_patch import (
    LedgerOverlay,
    build_overlay,
    clear_committed_patch,
    describe_patch,
    filter_extraction_for_patch,
    find_unapplied_patch_events,
    patch_hash,
    render_patch_note,
)
from app.services.quality_gate import QualityReport, build_report, run_gate
from app.services.semantic_audit import run_semantic_audit
from app.models import Node, NodeRevision, Project, SettingItem, utc_now_iso
from app.path_service import (
    collect_subtree_ids,
    compute_active_path,
    compute_path_to_node,
    delete_node,
    get_opening_placeholder,
    get_root,
    select_node,
    walk_active_path,
)
from app.revisions import list_revisions
from app.schemas import (
    CandidateDraft,
    CandidateGenerateRequest,
    CandidateListRead,
    ConflictRead,
    ContentAuditRead,
    ContentAuditRequest,
    ContentBriefRead,
    ContentBriefRequest,
    ContentGenerateRequest,
    DirectionConflictRead,
    DirectionPatchRead,
    DirectionPatchRequest,
    DirectionSuggestionRead,
    GenerationMeta,
    LedgerPatch,
    LedgerPatchDiffRead,
    LedgerSyncWarningRead,
    LocalDiagnoseIssueRead,
    LocalDiagnoseRead,
    LocalDiagnoseRequest,
    LocalEditRead,
    LocalEditRequest,
    NodeContentRead,
    NodeCreate,
    NodeEndingUpdate,
    NodeRead,
    NodeRevisionList,
    NodeSaveRead,
    NodeUpdate,
    QualityReportRead,
    RevisionRestore,
    SelectNodeResult,
    StoryTreeRead,
    StyleRuleRead,
    TextAuditRead,
    ledger_sync_job_to_read,
    node_to_read,
    revision_to_read,
)

router = APIRouter(tags=["tree"])
logger = logging.getLogger(__name__)


def _get_project_or_404(session: Session, project_id: str) -> Project:
    project = session.get(Project, project_id)
    if project is None:
        raise AppError(404, "PROJECT_NOT_FOUND", "项目不存在")
    return project


def _get_node_or_404(session: Session, node_id: str) -> Node:
    node = session.get(Node, node_id)
    if node is None:
        raise AppError(404, "NODE_NOT_FOUND", "节点不存在")
    return node


def _ensure_node_on_active_path(node: Node, active_path: list[Node]) -> None:
    """AI 生成/检查只允许当前选中路径上的节点。

    未选中的候选节点如果直接用另一条分支的路径/台账生成，会拿到错误上下文；
    这里显式阻止，前端同时把 AI 按钮置灰。
    """
    if node.id not in {item.id for item in active_path}:
        raise AppError(
            409,
            "NODE_NOT_ON_ACTIVE_PATH",
            "请先选中该节点再生成/检查正文",
        )


def _writing_path(session: Session, project: Project, node: Node) -> list[Node]:
    """已确认过的旧支线按目标取祖先；从未采用的候选仍保留旧门禁。"""
    if node.status == "candidate":
        _ensure_node_on_active_path(node, compute_active_path(session, project.id))
    return compute_path_to_node(session, project, node)


def _remove_unselected_ai_siblings(session: Session, node: Node) -> int:
    """选中一个孩子后，清除同父级下未选、无子分支的其他 AI 候选。

    人工候选、已选/旧分支、以及挂着人工子分支的 AI 候选都保留。
    """
    if node.parent_id is None:
        return 0
    child = aliased(Node)
    child_exists = exists(select(child.id).where(child.parent_id == Node.id))
    rows = session.scalars(
        select(Node).where(
            Node.parent_id == node.parent_id,
            Node.id != node.id,
            Node.status == "candidate",
            Node.source == "ai",
            ~child_exists,
        )
    ).all()
    for row in rows:
        session.delete(row)
    return len(rows)


def _generate_text(
    *,
    author_direction: str | None = None,
    project: Project,
    session: Session,
    endpoint: str,
    system: str,
    user: str,
    deadline: float | None = None,
    mode: str = "generate",
    on_delta: Callable[[str], None] | None = None,
    should_stop: Callable[[], bool] | None = None,
    on_recovery: Callable[[str], None] | None = None,
    safe_error_detail: bool = False,
) -> tuple[str, GenerationMeta]:
    """调用一次文本生成；失败时不改节点。

    `LLM_TRUNCATED` 只自动重试一次：提高 max_tokens 并在提示里说明上次截断；
    仍失败则抛出，交给门禁/调用方决定是否回退上一版草稿。
    润色使用更收敛的 `polish_temperature`，起草使用 `content_temperature`。
    """
    generated = content_generation.generate_once(
        project=project,
        session=session,
        endpoint=endpoint,
        system=system,
        user=user,
        deadline=deadline,
        mode=mode,
        on_delta=on_delta,
        should_stop=should_stop,
        on_recovery=on_recovery,
        provider_factory=build_provider,
        **({"author_direction":author_direction} if author_direction else {}),
        **({"safe_error_detail": True} if safe_error_detail else {}),
    )
    return generated.text, generated.meta


def _conflict_reads(conflicts: list[Conflict]) -> list[ConflictRead]:
    return [
        ConflictRead(
            rule_id=item.rule_id,
            label=item.label,
            severity=item.severity,
            start=item.start,
            end=item.end,
            excerpt=item.excerpt,
            ledger_entry=item.ledger_entry,
            suggestion=item.suggestion,
            entity=item.entity,
        )
        for item in conflicts
    ]


def _quality_read(report: QualityReport) -> QualityReportRead:
    return QualityReportRead(**report.as_dict())


def _patch_diff_read(diff: dict[str, Any]) -> LedgerPatchDiffRead:
    return LedgerPatchDiffRead(**diff)


def _semantic_check(
    *,
    project: Project,
    node: Node,
    session: Session,
    active_path: list[Node],
    text: str,
    mode: str,
    reuse_success: bool = False,
    state: ReviewState | None = None,
    checks_context=None,
    draft_check=None,
    checks_enabled: bool = False,
    before_provider_call=None,
) -> dict[str, Any]:
    """语义体检：模型失败降级为 error，不打断生成。"""
    optional = (dict(checks_context=checks_context,draft_check=draft_check,
                     checks_enabled=True,before_provider_call=before_provider_call)
                if checks_enabled else dict(checks_context=checks_context))
    return content_review.review_once(
        session=session,
        project=project,
        node=node,
        active_path=active_path,
        text=text,
        mode=mode,
        provider_factory=build_provider,
        reuse_success=reuse_success,
        state=state,
        **optional,
    ).review


def _content_policy(
    project: Project,
    node: Node,
    active_path: list[Node],
    payload: ContentGenerateRequest,
) -> ContextPolicy:
    """本次正文生成的上下文策略。

    默认全来源 + 只读当前路径，与「没有策略」等价，所以旧请求行为不变。
    只有作者显式传 included/excluded/author_excludes 时才收窄；非法值在这里
    就报 422，而不是装配完静默丢块。
    """
    policy = ContextPolicy(
        project_id=project.id,
        target_node_id=node.id,
        path_ids=[item.id for item in active_path],
        scope=SCOPE_TARGET_PATH,
        included_sources=(
            list(payload.included_sources)
            if payload.included_sources is not None
            else list(ALL_SOURCES)
        ),
        excluded_sources=list(payload.excluded_sources or []),
        author_excludes=list(payload.author_excludes or []),
    )
    try:
        policy.validate()
    except ValueError as exc:
        raise AppError(422, "CONTEXT_POLICY_INVALID", str(exc)) from exc
    return policy


def _run_content_pipeline(
    *,
    project: Project,
    node: Node,
    session: Session,
    active_path: list[Node],
    mode: str,
    payload: ContentGenerateRequest,
    endpoint: str,
    ledger_patch: LedgerPatch | None = None,
    # 只用于首稿：门禁可能重写，重写轮次不再往前端推 delta，否则会拼稿。
    on_delta: Callable[[str], None] | None = None,
    should_stop: Callable[[], bool] | None = None,
    on_recovery: Callable[[str], None] | None = None,
) -> tuple[
    str,
    GenerationMeta,
    dict[str, Any],
    list[Conflict],
    QualityReport,
    ContentContext,
    LedgerOverlay | None,
]:
    """ContextPack 装配 + 先冲突后 lint 的门禁循环。

    方向补丁的 overlay 同时进入 ContextPack 与冲突检测，保证生成和审核
    使用同一份临时台账基线。
    """
    checks_enabled = continuation_flow.enabled(mode)
    stamp=continuation_flow.input_snapshot(session,project.id) if checks_enabled else None
    # 同一请求里上下文装配与审核状态共享一份台账只读快照，避免重复读库/解析。
    ledger_inputs = ledger.ledger_inputs(session, project.id)
    overlay = (
        build_overlay(
            session,
            project,
            ledger_patch,
            direction=payload.direction,
            node_id=node.id,
        )
        if ledger_patch is not None
        else None
    )
    context = build_content_context(
        session=session,
        project=project,
        node=node,
        active_path=active_path,
        mode=mode,
        instruction=payload.instruction,
        direction=payload.direction,
        relaxed_rule_ids=payload.relaxed_rule_ids,
        settings=payload.settings,
        overlay=overlay,
        policy=_content_policy(project, node, active_path, payload),
        use_author_preferences=True,
        ledger_inputs=ledger_inputs,
        **({"snapshot_token":stamp} if checks_enabled else {}),
    )
    base_contract = compile_style_contract(project)
    contract = relax_contract(base_contract, payload.relaxed_rule_ids)
    suppressed = relaxed_checks(base_contract, payload.relaxed_rule_ids)
    meta_box: dict[str, GenerationMeta] = {}
    deadline = time.monotonic() + get_settings().ai_request_deadline_seconds
    pending_delta = on_delta
    inspections: dict[str, Any] = {}
    latest_text = ""
    latest_conflicts = []
    latest_semantic = {}

    def verify_not_cancelled():
        if ai_cancel.is_cancelled(payload.request_id) or (should_stop is not None and should_stop()):
            raise AppError(499, "AI_CANCELLED", "生成已取消", False)

    def verify_before_review():
        verify_not_cancelled()
        continuation_flow.validate_timeline(session,context)

    def inspect(candidate):
        if not checks_enabled:return None
        from app.services.continuation_review import inspect_draft
        if candidate not in inspections:
            inspections[candidate]=inspect_draft(context,candidate)
        return inspections[candidate]

    def generate(instruction: str = "") -> str:
        nonlocal pending_delta
        # 每轮（含首稿）都按同一可删预算重算，P0/P1 不计入。
        verify_not_cancelled()
        if checks_enabled:
            continuation_flow.validate_timeline(session,context)
            context.checks_rewrite_evidence=(continuation_flow.related_rewrite_groups(
                inspections.get(latest_text),latest_conflicts,latest_semantic) if instruction else ())
        try:
            user = fit_context_user(
                context,
                instruction,
                omit_source=(mode == "polish" and bool(instruction)),
            )
        except Exception:
            # The first fit may fail before returning PreparedPrompt; align the
            # delivered draft with its prior actual successful manifest.
            if checks_enabled and context.last_delivered:
                from copy import deepcopy
                saved=context.last_delivered
                vars(context).update(saved,last_delivered=saved,blocks=deepcopy(saved["blocks"]),
                                     attempt_budgets=list(saved["attempt_budgets"]))
            raise
        call_endpoint = endpoint
        if instruction:
            call_endpoint = f"{endpoint}:rewrite"
        # 只在流式首稿时传新增参数：非流式保持原来的调用形状，
        # 现有测试桩（monkeypatch _generate_text）不会被多余的 kwargs 打断。
        call_kwargs: dict[str, Any] = {
            "project": project,
            "session": session,
            "endpoint": call_endpoint,
            "system": context.system,
            "user": user,
            "deadline": deadline,
            "mode": mode,
        }
        from app.llm.content_integrity import author_requests_chinese
        if author_requests_chinese(payload.direction):
            call_kwargs["author_direction"] = payload.direction
        if checks_enabled:
            call_kwargs["safe_error_detail"]=True
        if pending_delta is not None:
            call_kwargs["on_delta"] = pending_delta
            call_kwargs["should_stop"] = should_stop
            if on_recovery is not None:
                call_kwargs["on_recovery"] = on_recovery
        text, meta = _generate_text(**call_kwargs)
        # 首稿已经流出去；后续门禁重写（instruction 非空）不再推 delta。
        pending_delta = None
        meta_box["meta"] = meta
        return text

    state = load_review_state(
        session, project, node, overlay, path=active_path, inputs=ledger_inputs
    )
    entities_snapshot=load_entities(session,project.id,scoped_state=state) if checks_enabled else None

    def check_conflicts(candidate):
        nonlocal latest_text, latest_conflicts, latest_semantic
        if checks_enabled:
            verify_not_cancelled()
            continuation_flow.validate_timeline(session,context)
        found=audit_draft(session,project,node,candidate,active_path,overlay=overlay,state=state,
                         **({"entities_snapshot":entities_snapshot} if checks_enabled else {}))
        if checks_enabled:
            inspect(candidate)
            latest_text=candidate
            latest_semantic={}
            # Complete deterministic checks have run; only the outward view is scoped.
            found=continuation_flow.visible_conflicts(found,context.visibility,context)
        latest_conflicts=found
        return found

    def check_semantic(candidate):
        nonlocal latest_semantic
        optional={}
        if checks_enabled:
            verify_not_cancelled()
            optional=dict(checks_context=context,draft_check=inspect(candidate),checks_enabled=True,
                          before_provider_call=verify_before_review)
        if not checks_enabled and getattr(context, "visibility", None):
            optional["checks_context"] = context
        latest_semantic=_semantic_check(project=project,node=node,session=session,
            active_path=active_path,text=candidate,mode=mode,state=state,**optional)
        return latest_semantic

    draft = generate()
    text, audit, conflicts, report = run_gate(
        draft=draft,
        generate=generate,
        check_conflicts=check_conflicts,
        check_lint=lambda candidate: audit_text(candidate, contract, suppressed_checks=suppressed),
        check_semantic=check_semantic,
        **({"safe_failure_detail":True} if checks_enabled else {}),
    )
    if checks_enabled:
        verify_not_cancelled()
        continuation_flow.validate_timeline(session,context)
        continuation_flow.finish_report(report,inspections.get(text),context)
    meta = meta_box.get("meta")
    if meta is None:
        raise AssertionError("unreachable")
    return text, meta, audit, conflicts, report, context, overlay


def _long_polish_failed(
    *,
    project: Project,
    node: Node,
    session: Session,
    active_path: list[Node],
    overlay: LedgerOverlay | None,
    contract: Any,
    suppressed: set[str],
    exc: Exception,
    chunk_index: int,
    total: int,
    model: str,
    prompt_tokens: int,
    completion_tokens: int,
) -> tuple[
    str,
    GenerationMeta,
    dict[str, Any],
    list[Conflict],
    QualityReport,
    None,
    LedgerOverlay | None,
]:
    """任一段彻底失败：整篇返回原文 + 警告，不返回半段混合稿。"""
    reason = (
        f"第 {chunk_index}/{total} 段润色失败，已返回原文，可重试："
        f"{getattr(exc, 'code', '')}: {getattr(exc, 'message', str(exc))[:160]}"
    )
    original = node.content or ""
    audit = audit_text(original, contract, suppressed_checks=suppressed)
    conflicts = audit_draft(
        session, project, node, original, active_path, overlay=overlay
    )
    report = build_report(
        audit,
        conflicts,
        conflict_rounds=0,
        lint_rounds=0,
        notes=[reason],
        degraded=True,
        degraded_reason=reason,
    )
    settings = get_settings()
    meta = GenerationMeta(
        model=model,
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        style_hash=style_hash(project),
        temperature=settings.content_temperature,
        thinking=settings.content_thinking,
    )
    return original, meta, audit, conflicts, report, None, overlay


def _run_long_polish_pipeline(
    *,
    project: Project,
    node: Node,
    session: Session,
    active_path: list[Node],
    payload: ContentGenerateRequest,
    on_progress: Callable[[int, int], None] | None = None,
) -> tuple[
    str,
    GenerationMeta,
    dict[str, Any],
    list[Conflict],
    QualityReport,
    None,
    LedgerOverlay | None,
]:
    """长章节分段润色：逐段调用模型，合并后只做确定性检查，不做模型重写循环。"""
    settings = get_settings()
    deadline = time.monotonic() + settings.ai_request_deadline_seconds
    overlay = (
        build_overlay(
            session,
            project,
            payload.ledger_patch,
            direction=payload.direction,
            node_id=node.id,
        )
        if payload.ledger_patch is not None
        else None
    )
    base_contract = compile_style_contract(project)
    contract = relax_contract(base_contract, payload.relaxed_rule_ids)
    suppressed = relaxed_checks(base_contract, payload.relaxed_rule_ids)
    labels = relaxed_rule_labels(base_contract, payload.relaxed_rule_ids)
    chunks = split_long_text(
        node.content or "",
        chunk_chars=settings.polish_chunk_chars,
        overlap_chars=settings.polish_chunk_overlap_chars,
    )
    total = len(chunks)
    if total == 0:
        raise AppError(
            422, "CONTENT_REQUIRED", "正文为空，先写一段再来润色", False
        )

    outputs: list[str] = []
    length_notes: list[str] = []
    prompt_tokens = 0
    completion_tokens = 0
    model = settings.llm_model
    # 长文走独立分段链，也必须保留作者本次的指令、方向与硬边界；不注入历史剧情。
    author_requirements = "\n".join(part for part in (
        render_author_constraints(resolve_generation_settings(project, payload.settings)),
        payload.direction or "", payload.instruction or "",
    ) if part)
    from app.services.author_preferences import for_writing
    pref_policy = _content_policy(project, node, active_path, payload)
    prefs = for_writing(session, project, node, "polish") if (
        pref_policy.source_allowed("generation_settings")
        and "author_preferences" not in pref_policy.author_excludes
    ) else []
    if prefs:
        author_requirements += "\n【已确认审美偏好（软参考，本次要求优先）】\n" + "\n".join(item.text for item in prefs)
    for chunk in chunks:
        if ai_cancel.is_cancelled(payload.request_id):
            raise AppError(499, "AI_CANCELLED", "润色已取消", False)
        if on_progress is not None:
            on_progress(chunk.index + 1, total)
        system, user = build_long_polish_prompt(
            contract=contract,
            relaxed_labels=labels,
            chunk=chunk,
            total=total,
            author_requirements=author_requirements,
        )
        try:
            text, meta = _generate_text(
                project=project,
                session=session,
                endpoint="nodes:content:polish:chunk",
                system=system,
                user=user,
                deadline=deadline,
                mode="polish",
            )
        except AppError as exc:
            if exc.code == "AI_CANCELLED":
                raise
            if not exc.retryable:
                return _long_polish_failed(
                    project=project,
                    node=node,
                    session=session,
                    active_path=active_path,
                    overlay=overlay,
                    contract=contract,
                    suppressed=suppressed,
                    exc=exc,
                    chunk_index=chunk.index + 1,
                    total=total,
                    model=model,
                    prompt_tokens=prompt_tokens,
                    completion_tokens=completion_tokens,
                )
            if ai_cancel.is_cancelled(payload.request_id):
                raise AppError(499, "AI_CANCELLED", "润色已取消", False)
            note = (
                f"\n\n【上次失败原因】{exc.code}: {exc.message[:120]}；"
                "请重新润色本段，只输出正文。"
            )
            try:
                text, meta = _generate_text(
                    project=project,
                    session=session,
                    endpoint="nodes:content:polish:chunk",
                    system=system,
                    user=user + note,
                    deadline=deadline,
                    mode="polish",
                )
            except AppError as retry_exc:
                return _long_polish_failed(
                    project=project,
                    node=node,
                    session=session,
                    active_path=active_path,
                    overlay=overlay,
                    contract=contract,
                    suppressed=suppressed,
                    exc=retry_exc,
                    chunk_index=chunk.index + 1,
                    total=total,
                    model=model,
                    prompt_tokens=prompt_tokens,
                    completion_tokens=completion_tokens,
                )
        if len(text.strip()) < len(chunk.text.strip()) * MIN_OUTPUT_RATIO:
            # 模型把长段“摘要化”：先计入这次短输出的 token，再重试一次。
            prompt_tokens += meta.prompt_tokens or 0
            completion_tokens += meta.completion_tokens or 0
            model = meta.model or model
            if ai_cancel.is_cancelled(payload.request_id):
                raise AppError(499, "AI_CANCELLED", "润色已取消", False)
            too_short_note = (
                f"\n\n【上次输出过短】本段原文 {len(chunk.text)} 字，"
                f"上次只输出 {len(text)} 字。请保持信息量与篇幅，"
                "不得压缩、合并或删除段落；输出不得低于原文的 80%。"
            )
            try:
                retry_text, retry_meta = _generate_text(
                    project=project,
                    session=session,
                    endpoint="nodes:content:polish:chunk",
                    system=system,
                    user=user + too_short_note,
                    deadline=deadline,
                    mode="polish",
                )
            except AppError as retry_exc:
                if retry_exc.code == "AI_CANCELLED":
                    raise
                outputs.append(chunk.text)
                length_notes.append(
                    f"第 {chunk.index + 1}/{total} 段润色输出过短且重试失败，"
                    "已保留原文。"
                )
                continue
            prompt_tokens += retry_meta.prompt_tokens or 0
            completion_tokens += retry_meta.completion_tokens or 0
            model = retry_meta.model or model
            if len(retry_text.strip()) < len(chunk.text.strip()) * MIN_OUTPUT_RATIO:
                outputs.append(chunk.text)
                length_notes.append(
                    f"第 {chunk.index + 1}/{total} 段润色输出过短"
                    f"（{len(retry_text)}/{len(chunk.text)} 字），已保留原文。"
                )
            else:
                outputs.append(retry_text)
            continue

        outputs.append(text)
        model = meta.model or model
        prompt_tokens += meta.prompt_tokens or 0
        completion_tokens += meta.completion_tokens or 0

    merged = "\n\n".join(part.strip() for part in outputs if part.strip())
    audit = audit_text(merged, contract, suppressed_checks=suppressed)
    conflicts = audit_draft(
        session, project, node, merged, active_path, overlay=overlay
    )
    original_chars = len((node.content or "").strip())
    merged_chars = len(merged.strip())
    if original_chars and merged_chars < original_chars * MIN_OUTPUT_RATIO:
        length_notes.append(
            f"长文润色总长度 {original_chars} → {merged_chars} 字，"
            "低于原文 80%；请检查是否被压缩。"
        )
    report = build_report(
        audit,
        conflicts,
        conflict_rounds=0,
        lint_rounds=0,
        notes=[
            f"长文分段润色：{total} 段；不做模型重写循环。",
            *length_notes,
        ],
    )
    meta = GenerationMeta(
        model=model,
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        style_hash=style_hash(project),
        temperature=settings.polish_temperature,
        thinking=settings.content_thinking,
    )
    return merged, meta, audit, conflicts, report, None, overlay


def _save_generated(
    session: Session,
    node: Node,
    text: str,
    payload: ContentGenerateRequest,
    base_hash: str,
) -> None:
    """兼容旧客户端的非预览写入，同样校验生成开始时的正文指纹。"""
    data = {"content": text}
    if payload.writing_mode is not None:
        data["writing_mode"] = payload.writing_mode
    content_save.save_content(
        session,
        content_save.ContentSaveCommand(
            node_id=node.id,
            data=data,
            ledger_patch=payload.ledger_patch,
            base_content_hash=base_hash,
        ),
    )


def _content_result(
    *,
    text: str,
    node: Node,
    meta: GenerationMeta,
    audit: dict[str, Any],
    conflicts: list[Conflict],
    report: QualityReport,
    context: ContentContext | None,
    session: Session,
    payload: ContentGenerateRequest,
    base_hash: str,
) -> NodeContentRead:
    """同步与流式路径共享写入条件，预览和降级返回原稿时不写库。"""
    if not payload.preview:
        if report.blocked:
            raise AppError(
                409,
                "CONTENT_CONFLICTS_UNRESOLVED",
                "台账冲突未清零，不能写入正文；请先手动修改并重新检查。",
            )
        if report.degraded and text != (node.content or ""):
            raise AppError(409, "CONTENT_GENERATION_DEGRADED",
                           "生成未完成，未写入正文；请重新生成或人工修订并复检。", True)
        if not report.degraded:
            _save_generated(session, node, text, payload, base_hash)
    if context and context.degraded:
        report.notes.append("部分非必要上下文因预算已筛选，作者要求保留；可展开上下文清单核对。")
    direction = payload.direction
    ledger_patch = payload.ledger_patch
    diff = (
        describe_patch(session, node.project_id, ledger_patch,node_id=node.id)
        if ledger_patch is not None
        else None
    )
    note = (
        render_patch_note(ledger_patch, direction=direction, diff=diff)
        if ledger_patch is not None
        else None
    )
    return NodeContentRead(
        content=text,
        node=node_to_read(node),
        meta=meta,
        audit=TextAuditRead.model_validate(audit),
        conflicts=_conflict_reads(conflicts),
        quality=_quality_read(report),
        context_manifest=context.manifest() if context else None,
        ledger_patch=ledger_patch,
        patch_hash=patch_hash(ledger_patch) if ledger_patch is not None else None,
        direction_note=note,
    )


MIN_CANDIDATE_SUMMARY_CHARS = 80
MIN_CANDIDATE_CORE_CHARS = 5


def _parse_candidate_drafts(
    parsed: Any, count: int
) -> tuple[list[CandidateDraft], int]:
    """清洗模型返回的候选：保留合法条目，跳过非法/重复/过短条目。

    快捷起草允许精简事件链，手动多选保留原有长度要求。
    core（状态变化）至少 5 字；不合格条目计入 skipped，不整批失败。
    """
    raw_candidates = parsed.get("candidates") if isinstance(parsed, dict) else None
    if not isinstance(raw_candidates, list):
        raise AppError(502, "LLM_INVALID_SCHEMA", "模型未返回候选列表", True)

    drafts: list[CandidateDraft] = []
    skipped = 0
    titles: set[str] = set()
    for item in raw_candidates:
        try:
            draft = CandidateDraft.model_validate(item)
        except ValidationError:
            skipped += 1
            continue
        title = draft.title.strip()
        summary = draft.summary.strip()
        core = (draft.core or "").strip()
        if (
            not title
            or len(summary) < (25 if count == 1 else MIN_CANDIDATE_SUMMARY_CHARS)
            or len(core) < MIN_CANDIDATE_CORE_CHARS
            or title in titles
        ):
            skipped += 1
            continue
        titles.add(title)
        drafts.append(
            draft.model_copy(
                update={"title": title, "summary": summary, "core": core}
            )
        )

    if not drafts:
        raise AppError(
            502,
            "LLM_INVALID_SCHEMA",
            "模型没有返回可用的候选",
            True,
        )
    if len(drafts) > count:
        skipped += len(drafts) - count
        drafts = drafts[:count]
    return drafts, skipped


@router.get("/projects/{project_id}/tree", response_model=StoryTreeRead)
def get_tree(
    project_id: str, session: Session = Depends(get_db), *, include_content: bool = True
) -> StoryTreeRead:
    """默认保留完整正文。画布与导航只取结构和指纹，打开详情再取单章。"""
    project = _get_project_or_404(session, project_id)
    rows = session.scalars(
        select(Node)
        .where(Node.project_id == project_id)
        .order_by(Node.order_index, Node.created_at, Node.id)
    ).all()
    root = next((row for row in rows if row.parent_id is None), None)
    path = walk_active_path(root, {row.id: row for row in rows}.get)
    placeholder = root if root and root.is_placeholder else None
    nodes = rows
    opening_candidates: list[Node] = []
    if placeholder is not None:
        opening_candidates = [row for row in rows if row.parent_id == placeholder.id]
        nodes = [
            row for row in rows
            if not row.is_placeholder and row.parent_id != placeholder.id
        ]

    return StoryTreeRead(
        nodes=[node_to_read(node, include_content=include_content) for node in nodes],
        active_node_id=None if placeholder is not None else project.active_node_id,
        active_path=[node.id for node in path],
        node_count=len(nodes),
        opening_placeholder_id=placeholder.id if placeholder is not None else None,
        opening_candidates=[node_to_read(node) for node in opening_candidates],
    )


@router.get("/nodes/{node_id}", response_model=NodeRead)
def get_node(node_id: str, session: Session = Depends(get_db)) -> NodeRead:
    """画布选中的单章，含正文和对应的编辑基线。"""
    return node_to_read(_get_node_or_404(session, node_id))


@router.post(
    "/projects/{project_id}/nodes",
    response_model=NodeRead,
    status_code=status.HTTP_201_CREATED,
)
def create_node(
    project_id: str,
    payload: NodeCreate,
    session: Session = Depends(get_db),
) -> NodeRead:
    """新建节点。无 `parent_id` 即根节点（每项目唯一）；有则作为子节点。

    根节点直接进入当前路径；子节点默认是 `candidate`，等待选中。
    """
    project = _get_project_or_404(session, project_id)

    if payload.parent_id is not None:
        parent = session.get(Node, payload.parent_id)
        if parent is None:
            raise AppError(404, "NODE_NOT_FOUND", "父节点不存在")
        if parent.project_id != project_id:
            raise AppError(422, "VALIDATION_ERROR", "父节点不属于当前项目")
        if payload.order_index is None:
            max_order = session.scalar(
                select(func.max(Node.order_index)).where(
                    Node.parent_id == parent.id
                )
            )
            order_index = 0 if max_order is None else int(max_order) + 1
        else:
            order_index = payload.order_index
    else:
        existing_root = get_root(session, project_id)
        if existing_root is not None:
            if existing_root.is_placeholder:
                raise AppError(
                    409,
                    "OPENING_EXISTS",
                    "已有 AI 开篇候选，请先放弃候选或选中一个",
                )
            raise AppError(409, "ROOT_EXISTS", "项目已有根节点")
        order_index = payload.order_index if payload.order_index is not None else 0

    # 12.14：归属默认值——子节点继承父节点、根节点取第一条；显式传入时必须属于本项目。
    if payload.outline_item_id is not None:
        outline_item_id = outline.validate_item(
            session, project_id, payload.outline_item_id
        ).id
    elif payload.parent_id is not None:
        outline_item_id = parent.outline_item_id
    else:
        first_items = outline.list_items(session, project_id)
        outline_item_id = first_items[0].id if first_items else None

    node = Node(
        project_id=project_id,
        parent_id=payload.parent_id,
        title=payload.title,
        summary=payload.summary,
        core=payload.core,
        content=payload.content,
        content_generation=1 if payload.content else 0,
        writing_mode=payload.writing_mode,
        status="candidate",
        source="human",
        order_index=order_index,
        position_x=payload.position_x,
        position_y=payload.position_y,
        outline_item_id=outline_item_id,
    )
    if payload.parent_id is None:
        node.status = "selected"

    session.add(node)
    # `id` 是 Python 端默认值，flush 后才有 UUID，之后才能写入活动节点。
    session.flush()
    if payload.parent_id is None:
        project.active_node_id = node.id
    session.commit()
    return node_to_read(node)


def _quick_write_guard(session: Session, project_id: str) -> None:
    """先取得 SQLite 写锁，再复查树。等待模型时不持有写锁。"""
    session.execute(
        update(Project).where(Project.id == project_id)
        .values(updated_at=Project.updated_at)
        .execution_options(synchronize_session=False)
    )


def _quick_conflict() -> AppError:
    return AppError(409, "QUICK_WRITE_CHANGED", "故事已有变化，请查看现有分支后再选择")


def _guard_auto_select(session: Session, node: Node) -> None:
    _quick_write_guard(session, node.project_id)
    session.refresh(node)
    if not node.parent_id:
        raise _quick_conflict()
    parent = session.get(Node, node.parent_id, populate_existing=True)
    project = session.get(Project, node.project_id, populate_existing=True)
    if (
        node.status != "candidate" or node.source != "ai"
        or parent is None or project is None or parent.is_ending
        or (parent.is_placeholder and project.active_node_id is not None)
        or (not parent.is_placeholder and project.active_node_id != parent.id)
        or session.scalar(select(Node.id).where(
            Node.parent_id == node.parent_id, Node.id != node.id
        ).limit(1))
    ):
        raise _quick_conflict()


@router.post("/nodes/{node_id}/candidates:generate", response_model=CandidateListRead)
def generate_candidates_for_node(
    node_id: str,
    payload: CandidateGenerateRequest,
    session: Session = Depends(get_db),
) -> CandidateListRead:
    """以该节点为父生成 3–5 个 AI 候选，并替换未选中的旧 AI 候选。

    - 先成功生成新批次，再删除旧候选，生成失败不会丢旧候选。
    - 只删除：同父、`candidate`、`source=ai`、没有子分支的节点。
    - 保留：已选中/旧分支、人工创建的候选、AI 候选下挂有人工子分支的节点。
    """
    parent = _get_node_or_404(session, node_id)
    project = _get_project_or_404(session, parent.project_id)
    if parent.is_placeholder:
        raise AppError(409, "OPENING_PARENT_INVALID", "临时开端不能生成普通分支")
    if parent.parent_id is not None:
        grandparent = session.get(Node, parent.parent_id)
        if grandparent is not None and grandparent.is_placeholder:
            raise AppError(409, "OPENING_CANDIDATE_INVALID", "请先选中一个开篇候选")
    siblings = session.scalars(select(Node).where(Node.parent_id == parent.id)).all()
    quick = payload.count == 1
    if quick and (siblings or project.active_node_id != parent.id or parent.is_ending):
        raise _quick_conflict()
    parent_version = (
        parent.updated_at, parent.content, parent.title, parent.summary, parent.core,
        parent.is_ending, parent.status,
    )
    # 父节点可能在当前活动路径之外（从候选继续分支），按它自己的祖先链取上下文。
    path_to_parent = compute_path_to_node(session, project, parent)
    valid_facts, valid_relations, open_events = ledger.collect_valid(
        session, project.id, path_to_parent, parent.id
    )
    valid_facts, valid_relations, open_events = select_ledger_evidence(
        valid_facts, valid_relations, open_events, path_to_parent, parent,
        hints=" ".join(filter(None, [parent.title, parent.summary, parent.core, payload.instruction])),
        budget=6000,
    )
    ledger_block = "\n\n".join(
        part
        for part in (
            render_fact_block(valid_facts, path_to_parent),
            render_relation_block(
                valid_relations,
                path_to_parent,
                events=open_events,
                node=parent,
            ),
            render_event_block(open_events, path_to_parent, node=parent),
        )
        if part
    )
    recent_chapters = [
        (node.title, (node.content or "").strip())
        for node in path_to_parent
        if (node.content or "").strip()
    ][-2:]
    # 12.14：大纲块 = 全部条目（已写几节点）+ 当前条 + 下一条；没有大纲时不注入。
    outline_items = outline.list_items(session, project.id)
    outline_counts: dict[str, int] = {}
    current_item = None
    if outline_items:
        outline_counts = outline.node_counts(
            outline_items, outline.item_nodes(session, project.id)
        )
        current_item = outline.resolve_current_item(
            outline_items, path_to_parent, parent
        )
    outline_block = render_outline_block(outline_items, outline_counts, current_item)
    batch = (
        int(
            session.scalar(
                select(func.max(Node.generation_batch)).where(
                    Node.project_id == parent.project_id
                )
            )
            or 0
        )
        + 1
    )

    system, user = build_candidates_prompt(
        project=project,
        parent=parent,
        active_path=path_to_parent,
        sibling_titles=[sibling.title for sibling in siblings],
        count=payload.count,
        batch=batch,
        instruction=payload.instruction,
        ledger_block=ledger_block,
        recent_chapters=recent_chapters,
        outline_block=outline_block,
    )
    user = apply_generation_settings(
        user, session, project, payload.settings,
        allowed_node_ids={item.id for item in path_to_parent},
    )

    settings = get_settings()
    provider = build_provider(settings)
    try:
        service = LLMService(
            provider=provider,
            session=session,
            project_id=parent.project_id,
            max_output_tokens=settings.max_output_tokens,
        )
        parsed, _ = service.generate_json(
            endpoint="nodes:candidates:generate",
            system=system,
            user=user,
            task="candidates",
        )
    finally:
        close = getattr(provider, "close", None)
        if callable(close):
            close()

    drafts, skipped = _parse_candidate_drafts(parsed, payload.count)

    if quick:
        _quick_write_guard(session, project.id)
        latest_parent = session.get(Node, node_id, populate_existing=True)
        session.refresh(project)
        if latest_parent is None or project.active_node_id != node_id or parent_version != (
            latest_parent.updated_at, latest_parent.content, latest_parent.title,
            latest_parent.summary, latest_parent.core, latest_parent.is_ending, latest_parent.status,
        ):
            raise _quick_conflict()
        if session.scalar(select(Node.id).where(Node.parent_id == parent.id).limit(1)):
            raise _quick_conflict()

    child = aliased(Node)
    child_exists = exists(select(child.id).where(child.parent_id == Node.id))
    replaceable = session.scalars(
        select(Node).where(
            Node.parent_id == parent.id,
            Node.status == "candidate",
            Node.source == "ai",
            ~child_exists,
        )
    ).all()
    kept_with_children = session.scalars(
        select(Node).where(
            Node.parent_id == parent.id,
            Node.status == "candidate",
            Node.source == "ai",
            child_exists,
        )
    ).all()

    replaceable_ids = {node.id for node in replaceable}
    used_titles = {
        sibling.title for sibling in siblings if sibling.id not in replaceable_ids
    }
    remaining: list[CandidateDraft] = []
    for draft in drafts:
        if draft.title.strip() in used_titles:
            skipped += 1
            continue
        remaining.append(draft)
    if not remaining:
        raise AppError(
            502,
            "LLM_INVALID_SCHEMA",
            "模型返回的候选与同级节点重复，未创建新候选",
            True,
        )
    drafts = remaining

    base_order = max((sibling.order_index for sibling in siblings), default=-1) + 1
    for node in replaceable:
        session.delete(node)

    # 12.14：按候选报数落成归属；只能停在当前条或走到下一条，回退只提示。
    outline_warnings: list[str] = []
    resolved_items: list[str | None] = []
    if outline_items and current_item is not None:
        for draft in drafts:
            item, notes = outline.resolve_candidate_item(
                outline_items,
                current_item,
                draft.outline_step,
                title=draft.title,
            )
            resolved_items.append(item.id if item is not None else None)
            outline_warnings.extend(notes)

    created = [
        Node(
            project_id=parent.project_id,
            parent_id=parent.id,
            title=draft.title.strip(),
            summary=draft.summary.strip(),
            core=draft.core,
            status="candidate",
            source="ai",
            generation_batch=batch,
            order_index=base_order + offset,
            outline_item_id=(
                resolved_items[offset] if offset < len(resolved_items) else None
            ),
        )
        for offset, draft in enumerate(drafts)
    ]
    session.add_all(created)
    session.commit()
    return CandidateListRead(
        candidates=[node_to_read(node) for node in created],
        replaced=len(replaceable),
        kept_with_children=len(kept_with_children),
        skipped=skipped,
        warnings=outline_warnings,
    )


OPENING_TITLE = "开端"
OPENING_SUMMARY = "故事从这里开始"


@router.post(
    "/projects/{project_id}/opening:candidates:generate",
    response_model=CandidateListRead,
)
def generate_opening_candidates(
    project_id: str,
    payload: CandidateGenerateRequest,
    session: Session = Depends(get_db),
) -> CandidateListRead:
    """空树 AI 开篇：生成 3–5 个候选，挂在隐藏的临时根下。

    - 已有正式根：409，提示改用「生成分支」。
    - 生成失败不会留下临时根（临时根在生成成功后才创建）。
    - 换一批只替换未选、无子分支的旧 AI 开篇候选。
    """
    project = _get_project_or_404(session, project_id)
    root = get_root(session, project_id)
    if root is not None and not root.is_placeholder:
        raise AppError(409, "TREE_EXISTS", "项目已有故事树，请用「生成分支」")
    placeholder = root
    if payload.count == 1 and placeholder is not None:
        raise _quick_conflict()
    opening_basis = (project.title, project.inspiration, project.updated_at)

    batch = (
        int(
            session.scalar(
                select(func.max(Node.generation_batch)).where(
                    Node.project_id == project_id
                )
            )
            or 0
        )
        + 1
    )
    # 12.14：开篇候选围绕大纲第一条展开；选中开篇后归属并入正式根。
    opening_items = outline.list_items(session, project_id)
    first_item = opening_items[0] if opening_items else None
    opening_block = render_outline_block(
        opening_items,
        outline.node_counts(opening_items, outline.item_nodes(session, project_id))
        if opening_items
        else {},
        first_item,
    )
    system, user = build_opening_candidates_prompt(
        project=project,
        count=payload.count,
        batch=batch,
        instruction=payload.instruction,
        outline_block=opening_block,
    )
    user = apply_generation_settings(
        user, session, project, payload.settings, allowed_node_ids=set(),
    )

    settings = get_settings()
    provider = build_provider(settings)
    try:
        service = LLMService(
            provider=provider,
            session=session,
            project_id=project_id,
            max_output_tokens=settings.max_output_tokens,
        )
        parsed, _ = service.generate_json(
            endpoint="projects:opening:candidates:generate",
            system=system,
            user=user,
            task="candidates",
        )
    finally:
        close = getattr(provider, "close", None)
        if callable(close):
            close()

    drafts, skipped = _parse_candidate_drafts(parsed, payload.count)

    if payload.count == 1:
        _quick_write_guard(session, project_id)
        session.refresh(project)
        if get_root(session, project_id) is not None or opening_basis != (
            project.title, project.inspiration, project.updated_at,
        ):
            raise _quick_conflict()

    if placeholder is None:
        placeholder = Node(
            project_id=project_id,
            parent_id=None,
            title=OPENING_TITLE,
            summary=OPENING_SUMMARY,
            status="selected",
            source="system",
            is_placeholder=1,
            order_index=0,
        )
        project.active_node_id = None
        session.add(placeholder)
        session.flush()

    child = aliased(Node)
    child_exists = exists(select(child.id).where(child.parent_id == Node.id))
    replaceable = session.scalars(
        select(Node).where(
            Node.parent_id == placeholder.id,
            Node.status == "candidate",
            Node.source == "ai",
            ~child_exists,
        )
    ).all()
    kept_with_children = session.scalars(
        select(Node).where(
            Node.parent_id == placeholder.id,
            Node.status == "candidate",
            Node.source == "ai",
            child_exists,
        )
    ).all()

    kept_titles = {node.title for node in kept_with_children}
    remaining = [draft for draft in drafts if draft.title.strip() not in kept_titles]
    skipped += len(drafts) - len(remaining)
    if not remaining:
        raise AppError(
            502,
            "LLM_INVALID_SCHEMA",
            "模型返回的候选与已有开篇候选重复，未创建新候选",
            True,
        )
    drafts = remaining

    base_order = (
        max(
            (
                node.order_index
                for node in session.scalars(
                    select(Node).where(Node.parent_id == placeholder.id)
                ).all()
            ),
            default=-1,
        )
        + 1
    )
    for node in replaceable:
        session.delete(node)

    created = [
        Node(
            project_id=project_id,
            parent_id=placeholder.id,
            title=draft.title.strip(),
            summary=draft.summary.strip(),
            core=draft.core,
            status="candidate",
            source="ai",
            generation_batch=batch,
            order_index=base_order + offset,
            outline_item_id=first_item.id if first_item is not None else None,
        )
        for offset, draft in enumerate(drafts)
    ]
    session.add_all(created)
    session.commit()

    return CandidateListRead(
        candidates=[node_to_read(node) for node in created],
        replaced=len(replaceable),
        kept_with_children=len(kept_with_children),
        skipped=skipped,
    )


@router.post("/nodes/{node_id}/opening:select", response_model=SelectNodeResult)
def select_opening_candidate(
    node_id: str, session: Session = Depends(get_db), only_candidate: bool = False
) -> SelectNodeResult:
    """把选中开篇的内容并入临时根，使其成为正式根，并删除其余候选。

    不直接把候选改成根：唯一根索引要求同一项目最多一个根，而临时根在
    同一事务里仍然存在。把内容并入临时根既满足约束，也不丢用户编辑。
    """
    node = _get_node_or_404(session, node_id)
    if only_candidate:
        _guard_auto_select(session, node)
    if node.parent_id is None:
        raise AppError(422, "NOT_OPENING_CANDIDATE", "该节点不是开篇候选")
    placeholder = session.get(Node, node.parent_id)
    if placeholder is None or not placeholder.is_placeholder:
        raise AppError(422, "NOT_OPENING_CANDIDATE", "该节点不是开篇候选")

    project = _get_project_or_404(session, node.project_id)
    siblings = session.scalars(
        select(Node).where(Node.parent_id == placeholder.id)
    ).all()
    remaining = [item for item in siblings if item.id != node.id]

    from app.services.content_save import ContentSaveCommand, save_content, schedule_background
    adopted = save_content(session, ContentSaveCommand(
        node_id=placeholder.id,
        data={"title": node.title, "summary": node.summary, "core": node.core,
              "content": node.content},
        commit=False,
    ))
    placeholder = adopted.node
    placeholder.writing_mode = node.writing_mode
    placeholder.is_placeholder = 0
    placeholder.status = "selected"
    placeholder.source = "ai"
    placeholder.selected_child_id = None
    placeholder.order_index = 0
    # 12.14：开篇候选的大纲归属随内容一起并入正式根。
    placeholder.outline_item_id = node.outline_item_id

    for item in siblings:
        session.delete(item)

    project.active_node_id = placeholder.id
    session.commit()
    schedule_background(session, adopted)

    return SelectNodeResult(
        active_node_id=placeholder.id,
        active_path=[placeholder.id],
        switched_from=[],
        removed_candidates=len(remaining),
    )


@router.delete(
    "/projects/{project_id}/opening",
    status_code=status.HTTP_204_NO_CONTENT,
)
def discard_opening(
    project_id: str, session: Session = Depends(get_db)
) -> Response:
    """放弃开篇候选：删除临时开端及其所有候选。"""
    _get_project_or_404(session, project_id)
    placeholder = get_opening_placeholder(session, project_id)
    if placeholder is None:
        raise AppError(404, "NO_OPENING", "没有可放弃的开篇候选")
    delete_node(session, placeholder)
    session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/nodes/{node_id}/content:brief", response_model=ContentBriefRead)
def content_brief(
    node_id: str,
    payload: ContentBriefRequest,
    session: Session = Depends(get_db),
) -> ContentBriefRead:
    """生成前方向建议 + 冲突检查；不写节点、不写版本。"""
    node = _get_node_or_404(session, node_id)
    project = _get_project_or_404(session, node.project_id)
    contract = compile_style_contract(project)
    has_content = bool((node.content or "").strip())
    active_path = _writing_path(session, project, node)
    meta: GenerationMeta | None = None
    ledger_conflicts = (
        audit_direction(
            session,
            project,
            node,
            payload.direction or "",
            active_path,
        )
        if (payload.direction or "").strip()
        else []
    )

    if payload.use_ai and has_content:
        # 矩阵 6a/6b：起草读事实/路径/台账，润色只读正文 + 确定性体检。
        if payload.mode == "polish":
            system, user = build_content_directions_prompt(
                project=project, node=node, mode="polish", active_path=active_path
            )
        else:
            valid_facts, valid_relations, open_events = ledger.collect_valid(
                session, project.id, active_path, node.id, phase="before"
            )
            # 方向建议与起草使用相同的证据筛选。后续章节只留给独立的影响检查。
            prior_ids = {item.id for item in active_path[:active_path.index(node)]}
            valid_facts, valid_relations, open_events = select_ledger_evidence(
                valid_facts, valid_relations, open_events, active_path, node,
                hints=" ".join(filter(None, [node.title, node.summary, node.core, payload.direction])),
            )
            ledger_block = "\n\n".join(
                part
                for part in (
                    render_fact_block(valid_facts, active_path),
                    render_relation_block(
                        valid_relations,
                        active_path,
                        events=open_events,
                        node=node,
                    ),
                    render_event_block(open_events, active_path, node=node),
                )
                if part
            )
            system, user = build_content_directions_prompt(
                project=project,
                node=node,
                mode="generate",
                active_path=active_path,
                ledger_block=ledger_block,
                settings_block=render_generation_settings(
                    session, project, allowed_node_ids=prior_ids,
                ),
            )
        if ai_cancel.is_cancelled(payload.request_id):
            raise AppError(499, "AI_CANCELLED", "方向建议已取消", False)
        with ai_cancel.track(payload.request_id):
            settings = get_settings()
            provider = build_provider(settings)
            try:
                service = LLMService(
                    provider=provider,
                    session=session,
                    project_id=node.project_id,
                    max_output_tokens=min(settings.max_output_tokens, 1600),
                )
                parsed, result = service.generate_json(
                    endpoint="nodes:content:brief",
                    system=system,
                    user=user,
                    task="content_directions",
                )
            finally:
                close = getattr(provider, "close", None)
                if callable(close):
                    close()

        raw = parsed.get("directions") if isinstance(parsed, dict) else None
        if not isinstance(raw, list) or not raw:
            raise AppError(502, "LLM_INVALID_SCHEMA", "模型未返回写作方向", True)
        directions = [
            DirectionSuggestionRead(
                text=item["text"].strip(),
                reason=item.get("reason")
                if isinstance(item.get("reason"), str)
                else None,
                source="ai",
            )
            for item in raw[:5]
            if isinstance(item, dict)
            and isinstance(item.get("text"), str)
            and item["text"].strip()
        ]
        if not directions:
            raise AppError(
                502, "LLM_INVALID_SCHEMA", "模型未返回可用的写作方向", True
            )
        meta = GenerationMeta(
            model=result.model,
            prompt_tokens=result.prompt_tokens,
            completion_tokens=result.completion_tokens,
            style_hash=style_hash(project),
        )
    else:
        directions = [
            DirectionSuggestionRead(
                text=item["text"], reason=item.get("reason"), source="static"
            )
            for item in static_directions(contract)
        ]

    conflicts = [
        DirectionConflictRead(**item)
        for item in detect_direction_conflicts(contract, payload.direction)
    ]
    path_nodes = {item.id: item for item in active_path}
    unsynced_jobs = ledger_sync.latest_jobs_by_node(
        session,
        project.id,
        node_ids=set(path_nodes),
        statuses=ledger_sync.UNSYNCED_STATUSES,
    )
    unsynced_chapters = [
        LedgerSyncWarningRead(
            node_id=job.node_id,
            node_title=path_nodes[job.node_id].title,
            chapter_index=index + 1,
            status=job.status,
            attempts=int(job.attempts or 0),
            last_error_code=job.last_error_code,
            last_error_message=job.last_error_message,
        )
        for index, node_item in enumerate(active_path)
        for job in unsynced_jobs
        if job.node_id == node_item.id
    ]
    return ContentBriefRead(
        directions=directions,
        conflicts=conflicts,
        contract_rules=[
            StyleRuleRead(
                id=rule.id,
                label=rule.label,
                original=rule.original,
                positive=rule.positive,
                check=rule.check,
            )
            for rule in contract.rules
        ],
        has_content=has_content,
        meta=meta,
        ledger_conflicts=_conflict_reads(ledger_conflicts),
        unsynced_chapters=unsynced_chapters,
    )


@router.post(
    "/nodes/{node_id}/content:direction:patch",
    response_model=DirectionPatchRead,
)
def create_content_direction_patch(
    node_id: str,
    payload: DirectionPatchRequest,
    session: Session = Depends(get_db),
) -> DirectionPatchRead:
    """方向与台账冲突后，把用户理由翻译成一次性 LedgerPatch。

    模型失败/超时/字段非法都返回 `needs_fix`，不阻塞改方向或去台账页；
    只有补丁能解释全部方向冲突时才返回 `ok`。
    """
    node = _get_node_or_404(session, node_id)
    project = _get_project_or_404(session, node.project_id)
    active_path = _writing_path(session, project, node)
    conflicts = audit_direction(
        session, project, node, payload.direction, active_path
    )
    if not conflicts:
        return DirectionPatchRead(
            status="needs_fix",
            reason="这个方向与叙事台账没有冲突，不需要补丁；可直接生成。",
        )

    valid_facts, valid_relations, open_events = ledger.collect_valid(
        session, project.id, active_path, node.id, phase="before"
    )
    setting_items = session.scalars(
        select(SettingItem).where(SettingItem.project_id == project.id)
    ).all()
    system, user = build_direction_patch_prompt(
        project=project,
        node=node,
        direction=payload.direction,
        reason=payload.reason,
        conflicts=conflicts,
        facts=valid_facts,
        relations=valid_relations,
        events=open_events,
        settings=list(setting_items),
    )
    settings = get_settings()
    provider = build_provider(settings)
    try:
        service = LLMService(
            provider=provider,
            session=session,
            project_id=project.id,
            max_output_tokens=min(settings.max_output_tokens, 1600),
        )
        parsed, _ = service.generate_json(
            endpoint="nodes:content:direction:patch",
            system=system,
            user=user,
            task="ledger_patch",
        )
    except AppError as exc:
        return DirectionPatchRead(
            status="needs_fix",
            reason=f"无法自动生成补丁：{exc.message}",
            conflicts=_conflict_reads(conflicts),
        )
    finally:
        close = getattr(provider, "close", None)
        if callable(close):
            close()

    patch, reason = parse_direction_patch_output(parsed)
    if patch is None:
        return DirectionPatchRead(
            status="needs_fix",
            reason=reason,
            conflicts=_conflict_reads(conflicts),
        )

    try:
        overlay = build_overlay(
            session,
            project,
            patch,
            direction=payload.direction,
            node_id=node.id,
        )
    except AppError as exc:
        return DirectionPatchRead(
            status="needs_fix",
            reason=f"补丁校验失败：{exc.message}",
            conflicts=_conflict_reads(conflicts),
        )

    remaining = audit_direction(
        session, project, node, payload.direction, active_path, overlay=overlay
    )
    if remaining:
        return DirectionPatchRead(
            status="needs_fix",
            reason="补丁没有解释全部台账冲突，请补充更具体的理由或去台账页修改。",
            conflicts=_conflict_reads(remaining),
        )

    diff = describe_patch(session, project.id, patch,node_id=node.id)
    return DirectionPatchRead(
        status="ok",
        patch=patch,
        patch_hash=patch_hash(patch),
        diff=_patch_diff_read(diff),
    )


@router.post("/nodes/{node_id}/content:generate", response_model=NodeContentRead)
def generate_node_content(
    node_id: str,
    payload: ContentGenerateRequest,
    session: Session = Depends(get_db),
) -> NodeContentRead:
    """AI 起草正文；先过台账冲突，再过去 AI 味门禁。"""
    node = _get_node_or_404(session, node_id)
    project = _get_project_or_404(session, node.project_id)
    active_path = _writing_path(session, project, node)
    base_hash = ledger_sync.content_hash(node.content)
    with ai_cancel.track(payload.request_id):
        text, meta, audit, conflicts, report, context, _ = (
            _run_content_pipeline(
                project=project,
                node=node,
                session=session,
                active_path=active_path,
                mode="generate",
                payload=payload,
                endpoint="nodes:content:generate",
                ledger_patch=payload.ledger_patch,
            )
        )

    return _content_result(
        text=text,
        node=node,
        meta=meta,
        audit=audit,
        conflicts=conflicts,
        report=report,
        context=context,
        session=session,
        payload=payload,
        base_hash=base_hash,
    )


def _sse_event(event: dict[str, Any]) -> str:
    """把事件编码成一条 SSE 消息；不写 event: 字段，前端统一看 data.type。"""
    return f"data: {json.dumps(event, ensure_ascii=False)}\n\n"


async def _content_stream_response(
    *,
    mode: str,
    node_id: str,
    payload: ContentGenerateRequest,
    request: Request,
    session: Session,
) -> StreamingResponse:
    """SSE 版正文生成/润色：边生成边推送，最后一条事件带完整结果。

    语义与同步端点一致：preview=true 不写库；非预览才走版本 + 台账门禁。
    门禁重写轮次不推 delta（否则同一段开头会出现两次），最终 done 里的
    content 是权威结果，前端用它整体替换缓冲区。

    长文分段润色不逐段推 delta：分段之间有 overlap，拼起来与最终稿不一致；
    改为先发一条 status，整篇完成后再给 done。
    """
    node = _get_node_or_404(session, node_id)
    if mode == "polish" and not (node.content or "").strip():
        raise AppError(422, "CONTENT_REQUIRED", "正文为空，先写一段再来润色", False)
    project = _get_project_or_404(session, node.project_id)
    active_path = _writing_path(session, project, node)

    loop = asyncio.get_running_loop()
    queue: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue()
    stop = threading.Event()
    # 请求会话属于路由线程；worker 必须用同一引擎的新会话（测试会替换成临时库）。
    factory = session_factory_for(session)
    # 校验与路径已经取完，流可能持续几十秒：提前归还连接，否则并发 SSE
    # 会一直占着连接池（QueuePool 默认 5+10，20 并发就会排队到超时）。
    session.close()

    def emit_delta(chunk: str) -> None:
        loop.call_soon_threadsafe(
            queue.put_nowait, {"type": "delta", "text": chunk}
        )

    def emit_recovery(code: str) -> None:
        loop.call_soon_threadsafe(queue.put_nowait, {
            "type": "status", "reset_draft": True, "reason_code": code,
            "message": "模型返回异常正文，已撤下旧预览，正在尝试一次恢复生成…",
        })

    def should_stop() -> bool:
        return stop.is_set() or ai_cancel.is_cancelled(payload.request_id)

    def run_pipeline() -> None:
        worker = factory()
        try:
            current = worker.get(Node, node_id)
            current_project = worker.get(Project, node.project_id)
            if current is None or current_project is None:
                raise AppError(404, "NODE_NOT_FOUND", "节点不存在")
            base_hash = ledger_sync.content_hash(current.content)
            path = _writing_path(worker, current_project, current)

            settings = get_settings()
            long_polish = (
                mode == "polish"
                and len(current.content or "")
                > settings.polish_chunk_threshold_chars
            )

            def emit_long_polish_progress(done: int, total: int) -> None:
                loop.call_soon_threadsafe(
                    queue.put_nowait,
                    {
                        "type": "status",
                        "message": f"长文分段润色中：正在处理第 {done}/{total} 段…",
                    },
                )

            with ai_cancel.track(payload.request_id):
                if long_polish:
                    loop.call_soon_threadsafe(
                        queue.put_nowait,
                        {
                            "type": "status",
                            "message": "长文分段润色中，整篇完成后再显示结果…",
                        },
                    )
                    text, meta, audit, conflicts, report, context, _ = (
                        _run_long_polish_pipeline(
                            project=current_project,
                            node=current,
                            session=worker,
                            active_path=path,
                            payload=payload,
                            on_progress=emit_long_polish_progress,
                        )
                    )
                else:
                    text, meta, audit, conflicts, report, context, _ = (
                        _run_content_pipeline(
                            project=current_project,
                            node=current,
                            session=worker,
                            active_path=path,
                            mode=mode,
                            payload=payload,
                            endpoint=f"nodes:content:{mode}:stream",
                            ledger_patch=payload.ledger_patch,
                            on_delta=emit_delta,
                            should_stop=should_stop,
                            on_recovery=emit_recovery,
                        )
                    )

            if not payload.preview and should_stop():
                raise AppError(499, "AI_CANCELLED", "生成已取消")
            result = _content_result(
                text=text,
                node=current,
                meta=meta,
                audit=audit,
                conflicts=conflicts,
                report=report,
                context=context,
                session=worker,
                payload=payload,
                base_hash=base_hash,
            )
            loop.call_soon_threadsafe(
                queue.put_nowait,
                {"type": "done", "result": result.model_dump(mode="json")},
            )
        except AppError as exc:
            body: dict[str, Any] = {
                "code": exc.code,
                "message": exc.message,
                "retryable": exc.retryable,
            }
            if exc.details:
                body.update(exc.details)
            loop.call_soon_threadsafe(
                queue.put_nowait, {"type": "error", "error": body}
            )
        except Exception:
            logger.exception("流式正文生成失败（node=%s）", node_id)
            loop.call_soon_threadsafe(
                queue.put_nowait,
                {
                    "type": "error",
                    "error": {
                        "code": "LLM_UNEXPECTED",
                        "message": "生成失败，请重试",
                        "retryable": False,
                    },
                },
            )
        finally:
            worker.close()
            loop.call_soon_threadsafe(queue.put_nowait, None)

    from contextvars import copy_context
    worker_context = copy_context()
    threading.Thread(
        target=lambda: worker_context.run(run_pipeline),
        daemon=True,
        name=f"content-stream-{node_id[:8]}",
    ).start()

    async def event_stream():
        completed = False
        yield ": connected\n\n"
        yield _sse_event({"type": "meta", "request_id": payload.request_id})
        try:
            while True:
                try:
                    event = await asyncio.wait_for(queue.get(), timeout=15)
                except asyncio.TimeoutError:
                    if await request.is_disconnected():
                        break
                    yield ": ping\n\n"
                    continue
                if event is None:
                    break
                yield _sse_event(event)
                if event.get("type") in ("done", "error"):
                    completed = True
        finally:
            stop.set()
            if not completed:
                # 客户端断开：让 provider 的 should_stop 尽快收手。
                ai_cancel.cancel(payload.request_id)

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )


@router.post("/nodes/{node_id}/content:generate:stream")
async def generate_node_content_stream(
    node_id: str,
    payload: ContentGenerateRequest,
    request: Request,
    session: Session = Depends(get_db),
) -> StreamingResponse:
    """SSE 版 AI 起草。"""
    return await _content_stream_response(
        mode="generate",
        node_id=node_id,
        payload=payload,
        request=request,
        session=session,
    )


@router.post("/nodes/{node_id}/content:polish:stream")
async def polish_node_content_stream(
    node_id: str,
    payload: ContentGenerateRequest,
    request: Request,
    session: Session = Depends(get_db),
) -> StreamingResponse:
    """SSE 版 AI 润色；长文走分段管线，先发 status 再给 done。"""
    return await _content_stream_response(
        mode="polish",
        node_id=node_id,
        payload=payload,
        request=request,
        session=session,
    )


@router.post("/nodes/{node_id}/content:polish", response_model=NodeContentRead)
def polish_node_content(
    node_id: str,
    payload: ContentGenerateRequest,
    session: Session = Depends(get_db),
) -> NodeContentRead:
    """AI 润色已有正文；先过台账冲突，再过去 AI 味门禁。"""
    node = _get_node_or_404(session, node_id)
    if not (node.content or "").strip():
        raise AppError(422, "CONTENT_REQUIRED", "正文为空，先写一段再来润色", False)

    project = _get_project_or_404(session, node.project_id)
    active_path = _writing_path(session, project, node)
    settings = get_settings()
    base_hash = ledger_sync.content_hash(node.content)
    with ai_cancel.track(payload.request_id):
        if len(node.content or "") > settings.polish_chunk_threshold_chars:
            text, meta, audit, conflicts, report, context, _ = (
                _run_long_polish_pipeline(
                    project=project,
                    node=node,
                    session=session,
                    active_path=active_path,
                    payload=payload,
                )
            )
        else:
            text, meta, audit, conflicts, report, context, _ = (
                _run_content_pipeline(
                    project=project,
                    node=node,
                    session=session,
                    active_path=active_path,
                    mode="polish",
                    payload=payload,
                    endpoint="nodes:content:polish",
                    ledger_patch=payload.ledger_patch,
                )
            )

    return _content_result(
        text=text,
        node=node,
        meta=meta,
        audit=audit,
        conflicts=conflicts,
        report=report,
        context=context,
        session=session,
        payload=payload,
        base_hash=base_hash,
    )


@router.post("/nodes/{node_id}/content:diagnose", response_model=LocalDiagnoseRead)
def diagnose_node_content(
    node_id: str,
    payload: LocalDiagnoseRequest,
    session: Session = Depends(get_db),
) -> LocalDiagnoseRead:
    """诊断选中的一段：只给意见，不改正文（方案 §3.9）。

    为什么不给 local-edit 加一个 mode 参数：那个端点 preview=false 时会保存
    正文，诊断永远不该保存；分成两条路径后，各自的分支都只有一种含义，
    也不用在保存前再判断「这次到底是不是诊断」。
    """
    node = _get_node_or_404(session, node_id)
    if payload.base_content_hash and payload.base_content_hash != ledger_sync.content_hash(node.content):
        raise AppError(409, "NODE_CONTENT_STALE", "正文已变化，请重新打开最新章节再选择片段")
    project = _get_project_or_404(session, node.project_id)
    active_path = _writing_path(session, project, node)

    with ai_cancel.track(payload.request_id):
        result = local_edit.run_local_diagnose(
            session=session,
            project=project,
            node=node,
            selection_start=payload.selection_start,
            selection_end=payload.selection_end,
            intent=payload.intent,
            instruction=payload.instruction,
        )

    return LocalDiagnoseRead(
        summary=result.summary,
        issues=[
            LocalDiagnoseIssueRead(
                kind=item.kind,
                quote=item.quote,
                comment=item.comment,
                fix=item.fix,
                quote_matched=item.quote_matched,
            )
            for item in result.issues
        ],
        selection_start=result.selection_start,
        selection_end=result.selection_end,
        base_content_hash=result.base_content_hash,
        meta=result.meta,
        dropped_issues=result.dropped,
    )


@router.post("/nodes/{node_id}/content:local-edit", response_model=LocalEditRead)
def local_edit_node_content(
    node_id: str,
    payload: LocalEditRequest,
    session: Session = Depends(get_db),
) -> LocalEditRead:
    """选中一段，只改这一段（方案 §3.9）。

    与整章润色的区别：选区外的字节必须原样保留。所以这里生成完先做确定性
    校验，不通过就报 `LOCAL_EDIT_OUT_OF_SELECTION`，绝不返回一个「大概对」
    的整篇稿；作者看不到自己哪句被悄悄改了。

    `preview=true`（默认）只回建议稿；保存发生在作者点「采纳」之后，用
    `base_content_hash` 走乐观锁，避免覆盖这期间的手改。
    """
    node = _get_node_or_404(session, node_id)
    if payload.base_content_hash and payload.base_content_hash != ledger_sync.content_hash(node.content):
        raise AppError(409, "NODE_CONTENT_STALE", "正文已变化，请重新打开最新章节再选择片段")
    project = _get_project_or_404(session, node.project_id)
    active_path = _writing_path(session, project, node)

    with ai_cancel.track(payload.request_id):
        result = local_edit.run_local_edit(
            session=session,
            project=project,
            node=node,
            selection_start=payload.selection_start,
            selection_end=payload.selection_end,
            intent=payload.intent,
            instruction=payload.instruction,
        )

    if payload.preview:
        return LocalEditRead(
            content=result.text,
            suggestion=result.suggestion,
            selection_start=result.selection_start,
            selection_end=result.selection_end,
            base_content_hash=result.base_content_hash,
            meta=result.meta,
            echoed_context=result.echoed_context,
            segments=result.segments,
        )

    # 采纳：复用共享保存服务，保证修订、台账同步与乐观锁口径一致。
    try:
        content_save.save_content(
            session,
            content_save.ContentSaveCommand(
                node_id=node.id,
                data={"content": result.text},
                ledger_sync_mode="background",
                base_content_hash=result.base_content_hash,
                commit=True,
            ),
        )
    except Exception:
        session.rollback()
        raise
    session.refresh(node)
    return LocalEditRead(
        content=result.text,
        suggestion=result.suggestion,
        selection_start=result.selection_start,
        selection_end=result.selection_end,
        base_content_hash=result.base_content_hash,
        meta=result.meta,
        echoed_context=result.echoed_context,
        segments=result.segments,
        node=node_to_read(node),
    )


@router.post("/nodes/{node_id}/content:integrity", status_code=204)
def check_node_content_integrity(node_id: str, payload: ContentAuditRequest,
                                 session: Session = Depends(get_db)) -> Response:
    """Deterministic preview check. No model invocation, revisions or writes."""
    from app.llm.content_integrity import author_requests_chinese, require_intact
    _get_node_or_404(session, node_id)
    require_intact(payload.content, expect_chinese=author_requests_chinese(payload.direction))
    return Response(status_code=204)


@router.post("/nodes/{node_id}/content:audit", response_model=ContentAuditRead)
def audit_node_content(
    node_id: str,
    payload: ContentAuditRequest,
    session: Session = Depends(get_db),
) -> ContentAuditRead:
    """对预览里手动编辑后的草稿复检冲突 + lint；不写库。"""
    from app.llm.content_integrity import author_requests_chinese, require_intact
    node = _get_node_or_404(session, node_id)
    require_intact(payload.content, expect_chinese=author_requests_chinese(payload.direction))
    project = _get_project_or_404(session, node.project_id)
    active_path = _writing_path(session, project, node)
    base_contract = compile_style_contract(project)
    checks_enabled=continuation_flow.enabled()
    stamp=continuation_flow.input_snapshot(session,project.id) if checks_enabled else None
    contract=relax_contract(base_contract,payload.relaxed_rule_ids) if checks_enabled else base_contract
    audit = (audit_text(payload.content,contract,suppressed_checks=relaxed_checks(base_contract,payload.relaxed_rule_ids))
             if checks_enabled else audit_text(payload.content,contract))
    overlay = (
        build_overlay(session, project, payload.ledger_patch, node_id=node.id,
                      **({"direction":payload.direction} if checks_enabled else {}))
        if payload.ledger_patch is not None else None
    )
    state = load_review_state(session, project, node, overlay)
    conflicts = audit_draft(
        session, project, node, payload.content, active_path, overlay=overlay, state=state
    )
    review_options={}
    inspection=None
    if checks_enabled:
        from app.services.continuation_review import inspect_draft
        def verify_not_cancelled():
            if ai_cancel.is_cancelled(payload.request_id):
                raise AppError(499,"AI_CANCELLED","复检已取消",False)
        verify_not_cancelled()
        policy=_content_policy(project,node,active_path,payload)
        unknown=(set(payload.included_sources or [])|set(payload.excluded_sources or []))-set(ALL_SOURCES)
        if unknown:
            raise AppError(422,"CONTEXT_POLICY_INVALID","复检来源类别无效。")
        # Revalidate the author's input and selected sources on the actual target
        # timeline. Never interpret the edited draft as an authorization.
        scoped=build_content_context(session=session,project=project,node=node,active_path=active_path,
            mode="generate",instruction=payload.instruction,direction=payload.direction,
            settings=payload.settings,relaxed_rule_ids=payload.relaxed_rule_ids,overlay=overlay,
            policy=policy,use_author_preferences=True,snapshot_token=stamp)
        def verify_before_review():
            verify_not_cancelled()
            continuation_flow.validate_timeline(session,scoped)
        inspection=inspect_draft(scoped,payload.content)
        conflicts=continuation_flow.visible_conflicts(conflicts,scoped.visibility,scoped)
        review_options=dict(checks_enabled=True,checks_context=scoped,draft_check=inspection,
                            before_provider_call=verify_before_review)
    semantic = _semantic_check(
        project=project,
        node=node,
        session=session,
        active_path=active_path,
        text=payload.content,
        mode="generate",
        reuse_success=True,
        state=state,**review_options,
    )
    report = build_report(
        audit, conflicts, conflict_rounds=0, lint_rounds=0, semantic=semantic,
    )
    if checks_enabled:
        verify_before_review()
        continuation_flow.finish_report(report,inspection)
    return ContentAuditRead(
        content=payload.content,
        audit=TextAuditRead.model_validate(audit),
        conflicts=_conflict_reads(conflicts),
        quality=_quality_read(report),
    )


@router.post("/ai-cancel/{request_id}", status_code=status.HTTP_204_NO_CONTENT)
def cancel_ai_request(request_id: str) -> Response:
    """取消一次进行中的 AI 请求；后端在下次模型调用前停止。"""
    ai_cancel.cancel(request_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/nodes/{node_id}/revisions", response_model=NodeRevisionList)
def list_node_revisions(
    node_id: str,
    session: Session = Depends(get_db),
) -> NodeRevisionList:
    """正文最近 10 个版本，新的在前。"""
    node = _get_node_or_404(session, node_id)
    rows = list_revisions(session, node.id)
    return NodeRevisionList(revisions=[revision_to_read(row) for row in rows])


@router.post(
    "/nodes/{node_id}/revisions/{revision_id}:restore",
    response_model=NodeSaveRead,
)
def restore_node_revision(
    node_id: str,
    revision_id: str,
    payload: RevisionRestore,
    session: Session = Depends(get_db),
) -> NodeSaveRead:
    """把历史版本恢复为新版本。

    恢复是「再写一次」而不是「回滚」：被恢复的旧版本本身保持不变，当前
    正文作为新版本入栈，因此恢复动作同样可被再次恢复。写入仍走
    `content_save`，台账同步、版本记录和门禁语义与手动保存完全一致。
    """
    node = _get_node_or_404(session, node_id)
    revision = session.get(NodeRevision, revision_id)
    if revision is None or revision.node_id != node.id:
        raise AppError(404, "NODE_REVISION_NOT_FOUND", "该版本不存在")
    if not (revision.content or "").strip():
        raise AppError(
            422, "NODE_REVISION_EMPTY", "该版本没有正文，无法恢复"
        )
    result = content_save.save_content(
        session,
        content_save.ContentSaveCommand(
            node_id=node.id,
            # 只恢复正文；标题/摘要/核心保持当前值，避免把结构字段一并回退。
            data={"content": revision.content},
            ledger_sync_mode="background",
            idempotency_key=payload.idempotency_key,
            allow_empty=False,
            base_content_hash=payload.base_content_hash,
        ),
    )
    return NodeSaveRead(
        **node_to_read(result.node).model_dump(),
        ledger_sync=(
            ledger_sync_job_to_read(result.job, node_title=result.node.title)
            if result.job is not None
            else None
        ),
    )


@router.patch("/nodes/{node_id}", response_model=NodeSaveRead)
def update_node(
    node_id: str,
    payload: NodeUpdate,
    session: Session = Depends(get_db),
) -> NodeSaveRead:
    """改节点字段并通过共享正文保存服务同步台账。"""
    result = content_save.save_content(
        session,
        content_save.ContentSaveCommand(
            node_id=node_id,
            data=payload.model_dump(exclude_unset=True),
            ledger_patch=payload.ledger_patch,
            provided_patch_hash=payload.patch_hash,
            ledger_sync_mode=payload.ledger_sync or "background",
            ledger_candidate_policy=payload.ledger_candidate_policy or "strict",
            idempotency_key=payload.idempotency_key,
            allow_empty=payload.allow_empty,
            patch_not_applied_action=payload.patch_not_applied_action,
            base_content_hash=payload.base_content_hash,
        ),
    )
    return NodeSaveRead(
        **node_to_read(result.node).model_dump(),
        ledger_sync=(
            ledger_sync_job_to_read(result.job, node_title=result.node.title)
            if result.job is not None
            else None
        ),
    )


@router.delete("/nodes/{node_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_node(node_id: str, session: Session = Depends(get_db)) -> Response:
    """删除节点及其子分支（数据库外键级联），同时清理补丁提交标记。"""
    node = _get_node_or_404(session, node_id)
    for removed_id in collect_subtree_ids(session, node.id):
        clear_committed_patch(session, removed_id)
    delete_node(session, node)
    session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/nodes/{node_id}/select", response_model=SelectNodeResult)
def select_current_node(
    node_id: str, session: Session = Depends(get_db), only_candidate: bool = False
) -> SelectNodeResult:
    """选中节点，切换当前路径；旧路径回到 `branch`。"""
    node = _get_node_or_404(session, node_id)
    if only_candidate:
        _guard_auto_select(session, node)
    project = _get_project_or_404(session, node.project_id)
    switched_from, active_path = select_node(session, project, node)
    removed = _remove_unselected_ai_siblings(session, node)
    session.commit()
    return SelectNodeResult(
        active_node_id=node.id,
        active_path=active_path,
        switched_from=switched_from,
        removed_candidates=removed,
    )


@router.post("/nodes/{node_id}/ending", response_model=NodeRead)
def set_ending(
    node_id: str,
    payload: NodeEndingUpdate,
    session: Session = Depends(get_db),
) -> NodeRead:
    """标记/取消结尾；允许节点仍有子节点，不强制结束。"""
    node = _get_node_or_404(session, node_id)
    node.is_ending = 1 if payload.is_ending else 0
    session.commit()
    return node_to_read(node)
