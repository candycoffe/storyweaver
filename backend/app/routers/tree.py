"""故事树与节点 API（设计说明 2.2 / 3.1 / 5.2）。

W1 读写闭环：树读取、节点新建/编辑/删除、选中切换路径、标记结尾，
以及由 mock provider 提供的候选生成。正文生成与历史版本属于 W2，
不在此处实现。
"""

from __future__ import annotations

import json
import time
from typing import Any

from fastapi import APIRouter, Depends, Response, status
from pydantic import ValidationError
from sqlalchemy import exists, func, select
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
from app.llm.context_pack import (
    ContentContext,
    build_content_context,
    fit_context_user,
    render_event_block,
    render_fact_block,
    render_relation_block,
)
from app.llm.direction_patch import (
    build_direction_patch_prompt,
    parse_direction_patch_output,
)
from app.llm.generation_settings import (
    apply_generation_settings,
    render_generation_settings,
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
from app.services import ai_cancel, ledger, ledger_sync, outline
from app.services.consistency_audit import Conflict, audit_draft
from app.services.direction_audit import audit_direction
from app.services.ledger_patch import (
    LedgerOverlay,
    build_overlay,
    clear_committed_patch,
    commit_overlay,
    describe_patch,
    filter_extraction_for_patch,
    find_unapplied_patch_events,
    patch_hash,
    render_patch_note,
    save_committed_patch,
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
)
from app.revisions import record_revision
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
    NodeContentRead,
    NodeCreate,
    NodeEndingUpdate,
    NodeRead,
    NodeRevisionList,
    NodeSaveRead,
    NodeUpdate,
    QualityReportRead,
    SelectNodeResult,
    StoryTreeRead,
    StyleRuleRead,
    TextAuditRead,
    ledger_sync_job_to_read,
    node_to_read,
    revision_to_read,
)

router = APIRouter(tags=["tree"])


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
    project: Project,
    session: Session,
    endpoint: str,
    system: str,
    user: str,
    deadline: float | None = None,
    mode: str = "generate",
) -> tuple[str, GenerationMeta]:
    """调用一次文本生成；失败时不改节点。

    `LLM_TRUNCATED` 只自动重试一次：提高 max_tokens 并在提示里说明上次截断；
    仍失败则抛出，交给门禁/调用方决定是否回退上一版草稿。
    润色使用更收敛的 `polish_temperature`，起草使用 `content_temperature`。
    """
    settings = get_settings()
    temperature = (
        settings.polish_temperature
        if mode == "polish"
        else settings.content_temperature
    )

    def call(max_tokens: int, note: str = ""):
        provider = build_provider(settings)
        try:
            service = LLMService(
                provider=provider,
                session=session,
                project_id=project.id,
                max_output_tokens=max_tokens,
                deadline=deadline,
            )
            return service.generate_text(
                endpoint=endpoint,
                system=system,
                user=user + note,
                temperature=temperature,
                thinking=settings.content_thinking,
            )
        finally:
            close = getattr(provider, "close", None)
            if callable(close):
                close()

    try:
        result = call(settings.max_output_tokens)
    except AppError as exc:
        if exc.code != "LLM_TRUNCATED":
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

    text = sanitize_generated_content(result.text)
    if not text:
        raise AppError(502, "LLM_EMPTY_RESPONSE", "模型返回空正文", True)

    return text, GenerationMeta(
        model=result.model,
        prompt_tokens=result.prompt_tokens,
        completion_tokens=result.completion_tokens,
        style_hash=style_hash(project),
        temperature=temperature,
        thinking=settings.content_thinking,
    )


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
) -> dict[str, Any]:
    """语义体检：模型失败降级为 error，不打断生成。"""
    valid_facts, valid_relations, open_events = ledger.collect_valid(
        session, project.id, active_path, node.id
    )
    settings = get_settings()
    provider = build_provider(settings)
    try:
        service = LLMService(
            provider=provider,
            session=session,
            project_id=project.id,
            max_output_tokens=min(settings.max_output_tokens, 1400),
        )
        return run_semantic_audit(
            service=service,
            project=project,
            node=node,
            text=text,
            facts=valid_facts,
            relations=valid_relations,
            events=open_events,
            mode=mode,
        )
    finally:
        close = getattr(provider, "close", None)
        if callable(close):
            close()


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
    )
    base_contract = compile_style_contract(project)
    contract = relax_contract(base_contract, payload.relaxed_rule_ids)
    suppressed = relaxed_checks(base_contract, payload.relaxed_rule_ids)
    meta_box: dict[str, GenerationMeta] = {}
    deadline = time.monotonic() + get_settings().ai_request_deadline_seconds

    def generate(instruction: str = "") -> str:
        # 每轮（含首稿）都按同一可删预算重算，P0/P1 不计入。
        if ai_cancel.is_cancelled(payload.request_id):
            raise AppError(499, "AI_CANCELLED", "生成已取消", False)
        user = fit_context_user(
            context,
            instruction,
            omit_source=(mode == "polish" and bool(instruction)),
        )
        call_endpoint = endpoint
        if instruction:
            call_endpoint = f"{endpoint}:rewrite"
        text, meta = _generate_text(
            project=project,
            session=session,
            endpoint=call_endpoint,
            system=context.system,
            user=user,
            deadline=deadline,
            mode=mode,
        )
        meta_box["meta"] = meta
        return text

    draft = generate()
    text, audit, conflicts, report = run_gate(
        draft=draft,
        generate=generate,
        check_conflicts=lambda candidate: audit_draft(
            session, project, node, candidate, active_path, overlay=overlay
        ),
        check_lint=lambda candidate: audit_text(
            candidate, contract, suppressed_checks=suppressed
        ),
        check_semantic=lambda candidate: _semantic_check(
            project=project,
            node=node,
            session=session,
            active_path=active_path,
            text=candidate,
            mode=mode,
        ),
    )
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
    for chunk in chunks:
        if ai_cancel.is_cancelled(payload.request_id):
            raise AppError(499, "AI_CANCELLED", "润色已取消", False)
        system, user = build_long_polish_prompt(
            contract=contract,
            relaxed_labels=labels,
            chunk=chunk,
            total=total,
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
    direction: str | None = None,
    ledger_patch: LedgerPatch | None = None,
) -> NodeContentRead:
    diff = (
        describe_patch(session, node.project_id, ledger_patch)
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

    候选必须是能支撑 1000 字正文的场景/小章节，因此 summary 至少 80 字、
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
            or len(summary) < MIN_CANDIDATE_SUMMARY_CHARS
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
def get_tree(project_id: str, session: Session = Depends(get_db)) -> StoryTreeRead:
    """返回项目的正式节点 + 当前路径；空树开篇候选单独返回。"""
    project = _get_project_or_404(session, project_id)
    path = compute_active_path(session, project_id)
    placeholder = get_opening_placeholder(session, project_id)

    statement = select(Node).where(Node.project_id == project_id)
    if placeholder is not None:
        opening_child_ids = select(Node.id).where(Node.parent_id == placeholder.id)
        statement = statement.where(
            Node.is_placeholder == 0,
            ~Node.id.in_(opening_child_ids),
        )
    nodes = session.scalars(
        statement.order_by(Node.order_index, Node.created_at, Node.id)
    ).all()

    opening_candidates: list[Node] = []
    if placeholder is not None:
        opening_candidates = session.scalars(
            select(Node)
            .where(Node.parent_id == placeholder.id)
            .order_by(Node.order_index, Node.created_at, Node.id)
        ).all()

    return StoryTreeRead(
        nodes=[node_to_read(node) for node in nodes],
        active_node_id=None if placeholder is not None else project.active_node_id,
        active_path=[node.id for node in path],
        node_count=len(nodes),
        opening_placeholder_id=placeholder.id if placeholder is not None else None,
        opening_candidates=[node_to_read(node) for node in opening_candidates],
    )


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
    # 父节点可能在当前活动路径之外（从候选继续分支），按它自己的祖先链取上下文。
    path_to_parent = compute_path_to_node(session, project, parent)
    valid_facts, valid_relations, open_events = ledger.collect_valid(
        session, project.id, path_to_parent, parent.id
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
    user = apply_generation_settings(user, session, project, payload.settings)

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
    user = apply_generation_settings(user, session, project, payload.settings)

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
    node_id: str, session: Session = Depends(get_db)
) -> SelectNodeResult:
    """把选中开篇的内容并入临时根，使其成为正式根，并删除其余候选。

    不直接把候选改成根：唯一根索引要求同一项目最多一个根，而临时根在
    同一事务里仍然存在。把内容并入临时根既满足约束，也不丢用户编辑。
    """
    node = _get_node_or_404(session, node_id)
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

    placeholder.title = node.title
    placeholder.summary = node.summary
    placeholder.core = node.core
    placeholder.content = node.content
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
    active_path = compute_active_path(session, node.project_id)
    _ensure_node_on_active_path(node, active_path)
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
                session, project.id, active_path, node.id
            )
            # 与正文生成同一套完整台账渲染：推断/知情/计划回收全部保留，不截断。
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
                settings_block=render_generation_settings(session, project),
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
    active_path = compute_active_path(session, node.project_id)
    conflicts = audit_direction(
        session, project, node, payload.direction, active_path
    )
    if not conflicts:
        return DirectionPatchRead(
            status="needs_fix",
            reason="这个方向与叙事台账没有冲突，不需要补丁；可直接生成。",
        )

    valid_facts, valid_relations, open_events = ledger.collect_valid(
        session, project.id, active_path, node.id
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

    diff = describe_patch(session, project.id, patch)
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
    active_path = compute_active_path(session, node.project_id)
    _ensure_node_on_active_path(node, active_path)
    with ai_cancel.track(payload.request_id):
        text, meta, audit, conflicts, report, context, overlay = (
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

    if payload.preview:
        return _content_result(
            text=text,
            node=node,
            meta=meta,
            audit=audit,
            conflicts=conflicts,
            report=report,
            context=context,
            session=session,
            direction=payload.direction,
            ledger_patch=payload.ledger_patch,
        )

    if report.blocked:
        raise AppError(
            409,
            "CONTENT_CONFLICTS_UNRESOLVED",
            "台账冲突未清零，不能写入正文；请先手动修改并重新检查。",
        )

    # 长文任一段失败时返回原文：不重复写一份相同正文的版本快照。
    if report.degraded and text == (node.content or ""):
        return _content_result(
            text=text,
            node=node,
            meta=meta,
            audit=audit,
            conflicts=conflicts,
            report=report,
            context=context,
            session=session,
            direction=payload.direction,
            ledger_patch=payload.ledger_patch,
        )

    try:
        record_revision(session, node)
        node.content = text
        if payload.writing_mode is not None:
            node.writing_mode = payload.writing_mode
        if overlay is not None and payload.ledger_patch is not None:
            commit_overlay(session, project, node, overlay)
            save_committed_patch(
                session, node.id, payload.ledger_patch, patch_hash(payload.ledger_patch)
            )
        else:
            clear_committed_patch(session, node.id)
        session.commit()
    except Exception:
        session.rollback()
        raise
    return _content_result(
        text=text,
        node=node,
        meta=meta,
        audit=audit,
        conflicts=conflicts,
        report=report,
        context=context,
        session=session,
        direction=payload.direction,
        ledger_patch=payload.ledger_patch,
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
    active_path = compute_active_path(session, node.project_id)
    _ensure_node_on_active_path(node, active_path)
    settings = get_settings()
    with ai_cancel.track(payload.request_id):
        if len(node.content or "") > settings.polish_chunk_threshold_chars:
            text, meta, audit, conflicts, report, context, overlay = (
                _run_long_polish_pipeline(
                    project=project,
                    node=node,
                    session=session,
                    active_path=active_path,
                    payload=payload,
                )
            )
        else:
            text, meta, audit, conflicts, report, context, overlay = (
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

    if payload.preview:
        return _content_result(
            text=text,
            node=node,
            meta=meta,
            audit=audit,
            conflicts=conflicts,
            report=report,
            context=context,
            session=session,
            direction=payload.direction,
            ledger_patch=payload.ledger_patch,
        )

    if report.blocked:
        raise AppError(
            409,
            "CONTENT_CONFLICTS_UNRESOLVED",
            "台账冲突未清零，不能写入正文；请先手动修改并重新检查。",
        )

    # 长文任一段失败时返回原文：不重复写一份相同正文的版本快照。
    if report.degraded and text == (node.content or ""):
        return _content_result(
            text=text,
            node=node,
            meta=meta,
            audit=audit,
            conflicts=conflicts,
            report=report,
            context=context,
            session=session,
            direction=payload.direction,
            ledger_patch=payload.ledger_patch,
        )

    try:
        record_revision(session, node)
        node.content = text
        if payload.writing_mode is not None:
            node.writing_mode = payload.writing_mode
        if overlay is not None and payload.ledger_patch is not None:
            commit_overlay(session, project, node, overlay)
            save_committed_patch(
                session, node.id, payload.ledger_patch, patch_hash(payload.ledger_patch)
            )
        else:
            clear_committed_patch(session, node.id)
        session.commit()
    except Exception:
        session.rollback()
        raise
    return _content_result(
        text=text,
        node=node,
        meta=meta,
        audit=audit,
        conflicts=conflicts,
        report=report,
        context=context,
        session=session,
        direction=payload.direction,
        ledger_patch=payload.ledger_patch,
    )


@router.post("/nodes/{node_id}/content:audit", response_model=ContentAuditRead)
def audit_node_content(
    node_id: str,
    payload: ContentAuditRequest,
    session: Session = Depends(get_db),
) -> ContentAuditRead:
    """对预览里手动编辑后的草稿复检冲突 + lint；不写库。"""
    node = _get_node_or_404(session, node_id)
    project = _get_project_or_404(session, node.project_id)
    active_path = compute_active_path(session, node.project_id)
    _ensure_node_on_active_path(node, active_path)
    contract = compile_style_contract(project)
    audit = audit_text(payload.content, contract)
    overlay = (
        build_overlay(session, project, payload.ledger_patch, node_id=node.id)
        if payload.ledger_patch is not None
        else None
    )
    conflicts = audit_draft(
        session, project, node, payload.content, active_path, overlay=overlay
    )
    semantic = _semantic_check(
        project=project,
        node=node,
        session=session,
        active_path=active_path,
        text=payload.content,
        mode="generate",
    )
    report = build_report(
        audit,
        conflicts,
        conflict_rounds=0,
        lint_rounds=0,
        semantic=semantic,
    )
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
    rows = session.scalars(
        select(NodeRevision)
        .where(NodeRevision.node_id == node.id)
        .order_by(NodeRevision.created_at.desc(), NodeRevision.id.desc())
        .limit(10)
    ).all()
    return NodeRevisionList(revisions=[revision_to_read(row) for row in rows])


@router.patch("/nodes/{node_id}", response_model=NodeSaveRead)
def update_node(
    node_id: str,
    payload: NodeUpdate,
    session: Session = Depends(get_db),
) -> NodeSaveRead:
    """改标题/摘要/核心/正文/写作模式/排序/画布位置。

    12.11：可选的 `ledger_patch` 随最终正文一起提交：后端重算 hash、用最终
    正文复检冲突，同一事务写正文 + `node_revisions` + 补丁（事件/事实/关系）。

    12.12 两条通道：
    - `ledger_sync="gate"`：先提取台账（最多 3 次），成功才在同一事务写正文、
      版本、台账、补丁；失败回滚且不写正文，返回 `LEDGER_SYNC_FAILED`。
    - `ledger_sync="background"`（默认）：正文 + 任务行同事务，后台重试并显示状态。
    无 `ledger_sync` 时默认 background，保持旧客户端兼容。
    """
    node = _get_node_or_404(session, node_id)
    data: dict[str, Any] = payload.model_dump(exclude_unset=True)
    patch = payload.ledger_patch
    provided_hash = payload.patch_hash
    sync_mode = payload.ledger_sync or "background"
    idempotency_key = payload.idempotency_key
    patch_action = payload.patch_not_applied_action
    for field in (
        "ledger_patch",
        "patch_hash",
        "ledger_sync",
        "idempotency_key",
        "allow_empty",
        "patch_not_applied_action",
        "base_content_hash",
    ):
        data.pop(field, None)

    # 12.14：手动改大纲归属；显式传 null 表示改为未归属。留在 data 里由下方
    # 两条保存通道统一 setattr，gate 路径 rollback 后重新取节点也不会丢。
    if data.get("outline_item_id") is not None:
        outline.validate_item(session, node.project_id, data["outline_item_id"])

    # 3a：乐观并发保护。前端基于加载时正文计算 hash；不一致说明正文已被
    # 其他操作（另一个页面/后台 AI 保存）改过，拒绝静默覆盖。未带该字段的
    # 旧客户端保持兼容。
    if "content" in data and payload.base_content_hash:
        if ledger_sync.content_hash(node.content) != payload.base_content_hash:
            raise AppError(
                409,
                "NODE_CONTENT_STALE",
                "正文已被其他操作修改，请刷新后再保存",
                False,
            )

    # 幂等：重复请求直接返回已有任务与节点，不重复写版本。
    if idempotency_key:
        existing_job = ledger_sync.find_job_by_idempotency(
            session, node.id, idempotency_key
        )
        if existing_job is not None:
            # 幂等键只允许复用同一份载荷；不同正文直接拒绝，避免静默丢弃新内容。
            expected_content_hash = ledger_sync.content_hash(
                data.get("content", node.content)
            )
            expected_patch_hash = patch_hash(patch) if patch is not None else None
            if (
                existing_job.content_hash != expected_content_hash
                or (existing_job.patch_hash or None) != expected_patch_hash
            ):
                raise AppError(
                    409,
                    "IDEMPOTENCY_KEY_REUSED",
                    "该幂等键已用于不同正文或补丁，请更换 idempotency_key",
                    False,
                )
            return NodeSaveRead(
                **node_to_read(node).model_dump(),
                ledger_sync=ledger_sync_job_to_read(
                    existing_job, node_title=node.title
                ),
            )

    # 数据库 NOT NULL 的列，显式传 null 视为参数错误，而不是清空。
    for field in ("title", "summary", "writing_mode", "order_index"):
        if field in data and data[field] is None:
            raise AppError(422, "VALIDATION_ERROR", "该字段不能为空")

    overlay: LedgerOverlay | None = None
    if patch is not None:
        expected_hash = patch_hash(patch)
        if provided_hash and provided_hash != expected_hash:
            raise AppError(
                422,
                "LEDGER_PATCH_HASH_MISMATCH",
                "补丁指纹不一致，请重新生成补丁后再保存",
            )
        final_content = data.get("content", node.content)
        if not (final_content or "").strip():
            raise AppError(
                422,
                "LEDGER_PATCH_CONTENT_REQUIRED",
                "带补丁保存时需要正文；请先写入正文再保存",
            )
        unapplied_events = find_unapplied_patch_events(final_content, patch)
        if unapplied_events and patch_action is None:
            raise AppError(
                409,
                "LEDGER_PATCH_NOT_APPLIED",
                "补丁中的伏笔没有落到正文里，请选择是否仍然登记。",
                False,
                details={
                    "events": unapplied_events,
                    "can_review": True,
                },
            )
        if unapplied_events and patch_action == "cancel":
            raise AppError(
                409,
                "LEDGER_PATCH_CANCELLED",
                "已取消保存，正文与补丁均未写入。",
                False,
                details={"events": unapplied_events},
            )
        if unapplied_events and patch_action == "discard":
            # 作者选择丢弃补丁：后续按「无补丁保存」走，正文照常保存。
            patch = None
            provided_hash = None
        if patch is not None:
            project = _get_project_or_404(session, node.project_id)
            active_path = compute_active_path(session, node.project_id)
            overlay = build_overlay(session, project, patch, node_id=node.id)
            conflicts = audit_draft(
                session,
                project,
                node,
                final_content,
                active_path,
                overlay=overlay,
            )
            if conflicts:
                raise AppError(
                    409,
                    "CONTENT_CONFLICTS_UNRESOLVED",
                    "最终正文仍有未放行的台账冲突，未保存；请修改正文后重试。",
                )

    content_changed = "content" in data and data["content"] != node.content

    if sync_mode == "gate":
        project = _get_project_or_404(session, node.project_id)
        final_content = data.get("content", node.content)
        if not (final_content or "").strip():
            raise AppError(
                422,
                "LEDGER_TEXT_REQUIRED",
                "AI 稿为空，无法同步台账；请先写入正文再保存",
                False,
            )
        context = ledger_sync.build_extraction_context(
            session,
            project,
            node,
            patch=patch,
            use_committed_marker=False,
        )
        prompt_project_id = project.id
        prompt_project_title = project.title
        prompt_node_title = node.title
        prompt_node_summary = node.summary
        prompt_text = (final_content or "").strip()
        factory = session_factory_for(session)
        # 提取期间不持有 SQLite 读事务：llm_calls 由独立 session 提交。
        session.rollback()
        try:
            outcome = run_ledger_extraction(
                project_id=prompt_project_id,
                project_title=prompt_project_title,
                node_title=prompt_node_title,
                node_summary=prompt_node_summary,
                text=prompt_text,
                existing_summary=context.existing_summary,
                strict=True,
                allow_empty=True,
                session_factory=factory,
            )
        except AppError as exc:
            session.rollback()
            attempts = int(exc.details.get("attempts") or 0)
            last_code = str(exc.details.get("last_error_code") or exc.code)
            last_message = str(
                exc.details.get("last_error_message") or exc.message
            )
            raise AppError(
                502,
                "LEDGER_SYNC_FAILED",
                "台账同步失败，正文未保存；可重试同步或复制正文",
                bool(exc.details.get("retryable", exc.retryable)),
                details={
                    "mode": "gate",
                    "attempts": attempts,
                    "last_error_code": last_code,
                    "last_error_message": last_message,
                },
            ) from exc

        # 提取成功：正文、版本、台账、补丁、任务同一事务提交。
        node = _get_node_or_404(session, node_id)
        project = _get_project_or_404(session, node.project_id)
        revision = record_revision(session, node) if content_changed else None
        parsed = outcome.parsed
        dropped = 0
        if patch is not None:
            parsed, dropped = filter_extraction_for_patch(parsed, patch)
        counts = ledger.apply_extraction(
            session, project, node, parsed, source="confirmed_text"
        )
        skipped = sum(
            int(part.get("skipped", 0)) for part in counts.values()
        )
        if dropped:
            counts["facts"]["skipped"] += dropped
        deferred = ledger.mark_due_events_deferred(
            session, project.id, node.id
        )
        for field, value in data.items():
            setattr(node, field, value)
        if patch is not None:
            gate_overlay = build_overlay(
                session, project, patch, node_id=node.id
            )
            commit_overlay(session, project, node, gate_overlay)
        # gate 已在本次保存内完成提取并提交补丁；标记的使命结束，立即清除，
        # 避免旧的补丁继续过滤后续 `ledger:extract`。失败路径在提交前返回，不会走到这里。
        clear_committed_patch(session, node.id)
        ledger_sync.cancel_open_jobs(session, node.id)
        job = ledger_sync.create_job(
            session,
            project_id=node.project_id,
            node_id=node.id,
            content_hash_value=ledger_sync.content_hash(node.content),
            mode="gate",
            revision_id=revision.id if revision is not None else None,
            idempotency_key=idempotency_key,
            patch_hash_value=patch_hash(patch) if patch is not None else None,
        )
        job.status = "succeeded"
        job.attempts = outcome.attempts
        job.skipped = skipped
        job.result_json = json.dumps(
            {
                "counts": counts,
                "deferred_count": deferred,
                "no_changes": outcome.no_changes,
                "reason": outcome.reason,
                "accepted_empty": outcome.accepted_empty,
                "skipped": skipped,
            },
            ensure_ascii=False,
        )
        job.finished_at = utc_now_iso()
        try:
            session.commit()
        except Exception:
            session.rollback()
            raise
        return NodeSaveRead(
            **node_to_read(node).model_dump(),
            ledger_sync=ledger_sync_job_to_read(
                job, node_title=node.title
            ),
        )

    # background：正文 + 任务行同事务；响应后由后台任务提取。
    project = _get_project_or_404(session, node.project_id)
    revision = None
    if content_changed:
        ledger_sync.cancel_open_jobs(session, node.id)
        revision = record_revision(session, node)
    for field, value in data.items():
        setattr(node, field, value)
    if patch is not None:
        if overlay is None:
            overlay = build_overlay(session, project, patch, node_id=node.id)
        commit_overlay(session, project, node, overlay)
        save_committed_patch(session, node.id, patch, patch_hash(patch))
    elif content_changed:
        # 无补丁的手动保存不再沿用上一次补丁的提取豁免。
        clear_committed_patch(session, node.id)

    job = None
    if content_changed and (node.content or "").strip():
        job = ledger_sync.create_job(
            session,
            project_id=node.project_id,
            node_id=node.id,
            content_hash_value=ledger_sync.content_hash(node.content),
            mode="background",
            revision_id=revision.id if revision is not None else None,
            idempotency_key=idempotency_key,
            patch_hash_value=patch_hash(patch) if patch is not None else None,
        )
    try:
        session.commit()
    except Exception:
        session.rollback()
        raise

    if job is not None:
        factory = session_factory_for(session)
        ledger_sync.submit_job(job.id, factory)
    return NodeSaveRead(
        **node_to_read(node).model_dump(),
        ledger_sync=(
            ledger_sync_job_to_read(job, node_title=node.title)
            if job is not None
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
    node_id: str, session: Session = Depends(get_db)
) -> SelectNodeResult:
    """选中节点，切换当前路径；旧路径回到 `branch`。"""
    node = _get_node_or_404(session, node_id)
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