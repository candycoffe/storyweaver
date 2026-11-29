"""质量门禁（设计说明 12.7）：先台账冲突，后去 AI 味。

顺序固定，不能反过来：

1. 冲突清零：有冲突就带「草稿句子 vs 台账条目」证据重写，最多 2 轮；
2. 冲突清零后才跑 lint：lint 最多 2 轮，2 轮后仍不达标可交付，附报告；
3. 每次重写后重新跑冲突检测，防止 lint 重写把冲突写回来。

任何时刻冲突未清零，预览标记 `blocked`，禁止替换/确认。
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from app.services.consistency_audit import Conflict

MAX_REWRITE_ROUNDS = 2
MAX_LINT_WARNINGS = 3
MAX_REPORT_CONFLICTS = 8
MAX_PREVIOUS_CHARS = 6000


@dataclass
class QualityReport:
    """一次生成的门禁结果；前端直接展示。"""

    passed: bool
    blocked: bool
    errors: int
    warnings: int
    infos: int
    conflict_count: int
    conflict_rounds: int
    lint_rounds: int
    rewrite_rounds: int
    semantic: str = "skipped"
    semantic_failures: int = 0
    semantic_findings: list[dict[str, Any]] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {
            "passed": self.passed,
            "blocked": self.blocked,
            "errors": self.errors,
            "warnings": self.warnings,
            "infos": self.infos,
            "conflict_count": self.conflict_count,
            "conflict_rounds": self.conflict_rounds,
            "lint_rounds": self.lint_rounds,
            "rewrite_rounds": self.rewrite_rounds,
            "semantic": self.semantic,
            "semantic_failures": self.semantic_failures,
            "semantic_findings": list(self.semantic_findings),
            "notes": list(self.notes),
        }


def audit_counts(audit: dict[str, Any]) -> tuple[int, int, int]:
    """从 lint 结果里数 error/warning/info。"""
    issues = audit.get("issues") or []
    errors = sum(1 for issue in issues if issue.get("severity") == "error")
    warnings = sum(1 for issue in issues if issue.get("severity") == "warning")
    infos = sum(1 for issue in issues if issue.get("severity") == "info")
    return errors, warnings, infos


def lint_passed(audit: dict[str, Any]) -> bool:
    errors, warnings, _ = audit_counts(audit)
    return errors == 0 and warnings <= MAX_LINT_WARNINGS


def semantic_ok(semantic: dict[str, Any] | None) -> bool:
    """语义体检 pass/skipped/error 都不阻塞；只有 fail 需要重写。"""
    if not semantic:
        return True
    return semantic.get("status") in {"pass", "skipped", "error"}


def build_report(
    audit: dict[str, Any],
    conflicts: list[Conflict],
    *,
    conflict_rounds: int,
    lint_rounds: int,
    semantic: dict[str, Any] | None = None,
    notes: list[str] | None = None,
) -> QualityReport:
    errors, warnings, infos = audit_counts(audit)
    semantic = semantic or {"status": "skipped", "findings": []}
    findings = semantic.get("findings") or []
    semantic_failures = sum(
        1 for item in findings if item.get("severity") == "FAIL"
    )
    return QualityReport(
        passed=lint_passed(audit)
        and not conflicts
        and semantic_ok(semantic),
        blocked=bool(conflicts),
        errors=errors,
        warnings=warnings,
        infos=infos,
        conflict_count=len(conflicts),
        conflict_rounds=conflict_rounds,
        lint_rounds=lint_rounds,
        rewrite_rounds=conflict_rounds + lint_rounds,
        semantic=str(semantic.get("status") or "skipped"),
        semantic_failures=semantic_failures,
        semantic_findings=list(findings),
        notes=list(notes or []),
    )


def _previous_block(draft: str) -> str:
    text = (draft or "").strip()
    if len(text) > MAX_PREVIOUS_CHARS:
        text = text[:MAX_PREVIOUS_CHARS] + "\n（上一稿已截断）"
    return f"【上一稿｜只作修改底稿，不要解释】\n{text}"


def build_conflict_rewrite_instruction(
    draft: str, conflicts: list[Conflict]
) -> str:
    """冲突阶段的重写指令：把冲突证据直接注入下一稿。"""
    lines = [_previous_block(draft), "", "【台账冲突｜必须全部消除，否则不能交付】"]
    for index, item in enumerate(conflicts[:MAX_REPORT_CONFLICTS], start=1):
        lines.append(
            f"{index}. {item.label}（{item.severity}）\n"
            f"   草稿：「{item.excerpt}」\n"
            f"   台账：{item.ledger_entry}\n"
            f"   处理：{item.suggestion}"
        )
    if len(conflicts) > MAX_REPORT_CONFLICTS:
        lines.append(f"（另有 {len(conflicts) - MAX_REPORT_CONFLICTS} 条冲突未列出）")
    lines.extend(
        [
            "",
            "【重写要求】",
            "- 先逐条消除上面所有台账冲突；与冲突无关的句子尽量保留。",
            "- 台账是硬约束：不得用“做梦/幻觉/假消息”绕开，除非原文明确写出这层依据。",
            "- 不要新增与台账矛盾的事实、关系、伏笔或位置变化。",
            "- 只输出正文本身，不要标题、解释或检查过程。",
        ]
    )
    return "\n".join(lines)


def build_lint_rewrite_instruction(draft: str, audit: dict[str, Any]) -> str:
    """去 AI 味阶段：只处理 lint 报告，不得改情节事实。"""
    issues = (audit.get("issues") or [])[:24]
    lines = [_previous_block(draft), "", "【去 AI 味体检报告｜按此重写】"]
    for index, issue in enumerate(issues, start=1):
        lines.append(
            f"{index}. {issue.get('severity', 'info')}｜{issue.get('label')}："
            f"「{issue.get('excerpt')}」→ {issue.get('suggestion')}"
        )
    if not issues:
        lines.append("（无具体问题，保持原稿事实，只收紧语言）")
    lines.extend(
        [
            "",
            "【重写要求】",
            "- 逐条消除 error，尽量消除 warning；不要为了去 AI 味改掉情节、人物、信息与结尾事实。",
            "- 台账冲突已清零；重写不得引入新的事实、关系、伏笔或位置变化。",
            "- 保持段落顺序与视角；只改语言与节奏。",
            "- 只输出正文本身，不要标题、解释或检查过程。",
        ]
    )
    return "\n".join(lines)


def build_semantic_rewrite_instruction(
    draft: str, semantic: dict[str, Any]
) -> str:
    """语义体检 FAIL/WARN 的定向重写；不改情节事实。"""
    findings = (semantic.get("findings") or [])[:MAX_REPORT_CONFLICTS]
    lines = [_previous_block(draft), "", "【语义体检报告｜按此重写】"]
    for index, item in enumerate(findings, start=1):
        lines.append(
            f"{index}. {item.get('severity')}｜{item.get('label')}："
            f"「{item.get('excerpt')}」\n"
            f"   原因：{item.get('reason')}\n"
            f"   改法：{item.get('suggestion')}"
        )
    if not findings:
        lines.append("（无具体问题，保持原稿事实，只收紧表达）")
    lines.extend(
        [
            "",
            "【重写要求】",
            "- 逐条消除 FAIL，尽量消除 WARN；不要新增或改掉情节、人物、信息与结尾事实。",
            "- 台账冲突已清零；重写不得引入新的事实、关系、伏笔或位置变化。",
            "- 只改对应句子，保留其余段落与视角。",
            "- 只输出正文本身，不要标题、解释或检查过程。",
        ]
    )
    return "\n".join(lines)


def run_gate(
    *,
    draft: str,
    generate: Callable[[str], str],
    check_conflicts: Callable[[str], list[Conflict]],
    check_lint: Callable[[str], dict[str, Any]],
    check_semantic: Callable[[str], dict[str, Any]] | None = None,
) -> tuple[str, dict[str, Any], list[Conflict], QualityReport]:
    """执行三段式门禁：台账冲突 → lint → 语义体检。

    冲突必须清零；lint 与语义共用最多 2 轮重写；每次重写后复检冲突。
    """
    text = draft
    notes: list[str] = []
    conflict_rounds = 0
    lint_rounds = 0
    skipped: dict[str, Any] = {"status": "skipped", "findings": []}

    def run_semantic(candidate: str) -> dict[str, Any]:
        return check_semantic(candidate) if check_semantic else dict(skipped)

    conflicts = check_conflicts(text)
    while conflicts and conflict_rounds < MAX_REWRITE_ROUNDS:
        text = generate(build_conflict_rewrite_instruction(text, conflicts))
        conflict_rounds += 1
        conflicts = check_conflicts(text)

    if conflicts:
        audit = check_lint(text)
        semantic = run_semantic(text)
        notes.append(
            f"台账冲突重写 {conflict_rounds} 轮后仍未清零，已阻止确认。"
        )
        report = build_report(
            audit,
            conflicts,
            conflict_rounds=conflict_rounds,
            lint_rounds=lint_rounds,
            semantic=semantic,
            notes=notes,
        )
        return text, audit, conflicts, report

    audit = check_lint(text)
    semantic = run_semantic(text)
    while (
        (not lint_passed(audit) or not semantic_ok(semantic))
        and lint_rounds < MAX_REWRITE_ROUNDS
    ):
        instruction = (
            build_lint_rewrite_instruction(text, audit)
            if not lint_passed(audit)
            else build_semantic_rewrite_instruction(text, semantic)
        )
        text = generate(instruction)
        lint_rounds += 1
        conflicts = check_conflicts(text)
        if conflicts:
            notes.append("质量重写引入了新的台账冲突，已回到冲突修复阶段。")
            while conflicts and conflict_rounds < MAX_REWRITE_ROUNDS:
                text = generate(
                    build_conflict_rewrite_instruction(text, conflicts)
                )
                conflict_rounds += 1
                conflicts = check_conflicts(text)
            if conflicts:
                audit = check_lint(text)
                semantic = run_semantic(text)
                break
        audit = check_lint(text)
        semantic = run_semantic(text)

    if conflicts:
        notes.append(
            f"冲突重写累计 {conflict_rounds} 轮后仍未清零，已阻止确认。"
        )
    elif not lint_passed(audit):
        notes.append(
            f"去 AI 味重写 {lint_rounds} 轮后仍未达标，按约定交付并附完整报告。"
        )
    elif semantic.get("status") == "error":
        notes.append("语义体检调用失败，已跳过；不影响本次交付。")
    elif semantic.get("status") == "fail":
        failures = sum(
            1
            for item in semantic.get("findings") or []
            if item.get("severity") == "FAIL"
        )
        notes.append(
            f"语义体检重写 {lint_rounds} 轮后仍有 {failures} 个 FAIL，"
            "按约定交付并附报告。"
        )

    report = build_report(
        audit,
        conflicts,
        conflict_rounds=conflict_rounds,
        lint_rounds=lint_rounds,
        semantic=semantic,
        notes=notes,
    )
    return text, audit, conflicts, report