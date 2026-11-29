"""质量门禁：先台账冲突、后去 AI 味；重写后必须复检冲突。"""

from __future__ import annotations

from app.services.consistency_audit import Conflict
from app.services.quality_gate import (
    MAX_REWRITE_ROUNDS,
    build_conflict_rewrite_instruction,
    run_gate,
)


def _conflict(label: str = "死亡角色出场") -> Conflict:
    return Conflict(
        rule_id="ledger.dead_character",
        label=label,
        severity="error",
        start=0,
        end=6,
        excerpt="老周推门进来。",
        ledger_entry="老周｜状态：已死亡",
        suggestion="不要把已死亡角色写成在场行动。",
    )


def _clean_audit() -> dict:
    return {"issues": [], "stats": {}, "counts": {}}


def _error_audit() -> dict:
    return {
        "issues": [
            {
                "rule_id": "ai.meta_discourse",
                "label": "助手腔",
                "severity": "error",
                "start": 0,
                "end": 2,
                "excerpt": "总之",
                "suggestion": "删掉。",
            }
        ],
        "stats": {},
        "counts": {},
    }


def test_conflicts_clear_before_lint_runs() -> None:
    drafts = iter(["林默把钥匙放在桌上。"])
    instructions: list[str] = []
    lint_calls: list[str] = []

    def generate(instruction: str) -> str:
        instructions.append(instruction)
        return next(drafts)

    def check_conflicts(text: str) -> list[Conflict]:
        return [_conflict()] if "老周" in text else []

    def check_lint(text: str) -> dict:
        lint_calls.append(text)
        return _clean_audit()

    text, audit, conflicts, report = run_gate(
        draft="老周推门进来。",
        generate=generate,
        check_conflicts=check_conflicts,
        check_lint=check_lint,
    )

    assert text == "林默把钥匙放在桌上。"
    assert instructions and "台账冲突" in instructions[0]
    assert "老周｜状态：已死亡" in instructions[0]
    # 冲突清零前不跑 lint
    assert lint_calls == ["林默把钥匙放在桌上。"]
    assert conflicts == []
    assert report.conflict_rounds == 1
    assert report.lint_rounds == 0
    assert report.blocked is False
    assert report.passed is True


def test_conflicts_block_after_max_rounds() -> None:
    calls = 0

    def generate(_instruction: str) -> str:
        nonlocal calls
        calls += 1
        return "老周还站在那里。"

    text, audit, conflicts, report = run_gate(
        draft="老周推门进来。",
        generate=generate,
        check_conflicts=lambda _text: [_conflict()],
        check_lint=lambda _text: _clean_audit(),
    )

    assert text == "老周还站在那里。"
    assert len(conflicts) == 1
    assert calls == MAX_REWRITE_ROUNDS
    assert report.conflict_rounds == MAX_REWRITE_ROUNDS
    assert report.blocked is True
    assert report.passed is False
    assert any("阻止确认" in note for note in report.notes)


def test_lint_stops_after_two_rounds_and_still_delivers() -> None:
    calls = 0

    def generate(_instruction: str) -> str:
        nonlocal calls
        calls += 1
        return f"第 {calls} 次重写。"

    text, audit, conflicts, report = run_gate(
        draft="初稿。",
        generate=generate,
        check_conflicts=lambda _text: [],
        check_lint=lambda _text: _error_audit(),
    )

    assert calls == MAX_REWRITE_ROUNDS
    assert report.lint_rounds == MAX_REWRITE_ROUNDS
    assert report.blocked is False
    assert report.passed is False
    assert report.errors == 1
    assert any("交付" in note for note in report.notes)


def test_lint_rewrite_reintroduces_conflict_and_returns_to_conflict_stage() -> None:
    drafts = iter(["lint 改写稿。", "冲突修复稿。"])
    instructions: list[str] = []

    def generate(instruction: str) -> str:
        instructions.append(instruction)
        return next(drafts)

    def check_conflicts(text: str) -> list[Conflict]:
        return [_conflict()] if text == "lint 改写稿。" else []

    def check_lint(text: str) -> dict:
        return _error_audit() if text == "干净初稿。" else _clean_audit()

    text, audit, conflicts, report = run_gate(
        draft="干净初稿。",
        generate=generate,
        check_conflicts=check_conflicts,
        check_lint=check_lint,
    )

    assert text == "冲突修复稿。"
    assert len(instructions) == 2
    assert "体检报告" in instructions[0]
    assert "台账冲突" in instructions[1]
    assert conflicts == []
    assert report.conflict_rounds == 1
    assert report.lint_rounds == 1
    assert report.passed is True
    assert any("引入" in note for note in report.notes)


def _semantic_fail() -> dict:
    return {
        "status": "fail",
        "findings": [
            {
                "rule_id": "semantic.hollow_assertion",
                "label": "空洞断言",
                "severity": "FAIL",
                "excerpt": "他觉得很孤独。",
                "reason": "只有抽象判断",
                "suggestion": "写一个具体动作",
            }
        ],
    }


def _semantic_pass() -> dict:
    return {"status": "pass", "findings": []}


def test_semantic_fail_triggers_rewrite_after_lint_passes() -> None:
    instructions: list[str] = []

    def generate(instruction: str) -> str:
        instructions.append(instruction)
        return "语义改写稿。"

    def check_semantic(text: str) -> dict:
        return _semantic_fail() if text == "初稿。" else _semantic_pass()

    text, audit, conflicts, report = run_gate(
        draft="初稿。",
        generate=generate,
        check_conflicts=lambda _text: [],
        check_lint=lambda _text: _clean_audit(),
        check_semantic=check_semantic,
    )

    assert text == "语义改写稿。"
    assert len(instructions) == 1
    assert "语义体检报告" in instructions[0]
    assert "他觉得很孤独" in instructions[0]
    assert report.lint_rounds == 1
    assert report.semantic == "pass"
    assert report.passed is True


def test_semantic_still_fails_after_two_rounds_but_delivers() -> None:
    text, audit, conflicts, report = run_gate(
        draft="初稿。",
        generate=lambda _instruction: "仍不合格。",
        check_conflicts=lambda _text: [],
        check_lint=lambda _text: _clean_audit(),
        check_semantic=lambda _text: _semantic_fail(),
    )

    assert report.lint_rounds == 2
    assert report.semantic == "fail"
    assert report.semantic_failures == 1
    assert report.blocked is False
    assert report.passed is False
    assert any("FAIL" in note for note in report.notes)


def test_semantic_error_does_not_block_delivery() -> None:
    calls = 0

    def generate(_instruction: str) -> str:
        nonlocal calls
        calls += 1
        return "重写稿。"

    text, audit, conflicts, report = run_gate(
        draft="初稿。",
        generate=generate,
        check_conflicts=lambda _text: [],
        check_lint=lambda _text: _clean_audit(),
        check_semantic=lambda _text: {"status": "error", "findings": []},
    )

    assert calls == 0
    assert report.semantic == "error"
    assert report.blocked is False
    assert report.passed is True
    assert any("跳过" in note for note in report.notes)


def test_lint_rewrite_runs_before_semantic_rewrite() -> None:
    drafts = iter(["lint 改写稿。", "语义改写稿。"])
    instructions: list[str] = []

    def generate(instruction: str) -> str:
        instructions.append(instruction)
        return next(drafts)

    def check_lint(text: str) -> dict:
        return _error_audit() if text == "初稿。" else _clean_audit()

    def check_semantic(text: str) -> dict:
        return _semantic_fail() if text in {"初稿。", "lint 改写稿。"} else _semantic_pass()

    text, audit, conflicts, report = run_gate(
        draft="初稿。",
        generate=generate,
        check_conflicts=lambda _text: [],
        check_lint=check_lint,
        check_semantic=check_semantic,
    )

    assert text == "语义改写稿。"
    assert "去 AI 味体检报告" in instructions[0]
    assert "语义体检报告" in instructions[1]
    assert report.lint_rounds == 2
    assert report.semantic == "pass"
    assert report.passed is True


def test_conflict_rewrite_instruction_carries_evidence() -> None:
    instruction = build_conflict_rewrite_instruction(
        "老周推门进来。", [_conflict()]
    )
    assert "【台账冲突｜必须全部消除，否则不能交付】" in instruction
    assert "草稿：「老周推门进来。」" in instruction
    assert "台账：老周｜状态：已死亡" in instruction
    assert "不要把已死亡角色写成在场行动。" in instruction

def _warning_conflict() -> Conflict:
    return Conflict(
        rule_id="ledger.knowledge_leak",
        label="知情状态矛盾",
        severity="warning",
        start=0,
        end=4,
        excerpt="林默说漏了嘴。",
        ledger_entry="林默｜知情：否",
        suggestion="改成不知情的反应。",
    )


def test_warning_conflict_does_not_block_or_trigger_rewrite() -> None:
    calls = 0

    def generate(_instruction: str) -> str:
        nonlocal calls
        calls += 1
        return "林默没有接话。"

    text, audit, conflicts, report = run_gate(
        draft="林默说漏了嘴。",
        generate=generate,
        check_conflicts=lambda _text: [_warning_conflict()],
        check_lint=lambda _text: _clean_audit(),
    )

    assert text == "林默说漏了嘴。"
    assert calls == 0
    assert len(conflicts) == 1
    assert report.blocked is False
    assert report.passed is True


def test_lint_conflict_gets_its_own_two_rewrite_rounds() -> None:
    drafts = iter(
        [
            "老周还站着。",  # 第一阶段第 1 轮，仍有冲突
            "干净初稿。",  # 第一阶段第 2 轮，冲突清零
            "lint 改写稿。",  # lint 第 1 轮，引入新冲突
            "第二阶段修复 1。",  # 第二阶段第 1 轮，仍有冲突
            "第二阶段修复 2。",  # 第二阶段第 2 轮，清零
        ]
    )
    instructions: list[str] = []

    def generate(instruction: str) -> str:
        instructions.append(instruction)
        return next(drafts)

    def check_conflicts(text: str) -> list[Conflict]:
        return [_conflict()] if text in {
            "老周推门进来。",
            "老周还站着。",
            "lint 改写稿。",
            "第二阶段修复 1。",
        } else []

    def check_lint(text: str) -> dict:
        return _error_audit() if text == "干净初稿。" else _clean_audit()

    text, audit, conflicts, report = run_gate(
        draft="老周推门进来。",
        generate=generate,
        check_conflicts=check_conflicts,
        check_lint=check_lint,
    )

    assert text == "第二阶段修复 2。"
    assert conflicts == []
    assert len(instructions) == 5
    # 第一次是冲突指令，第二次是 lint 指令，后面两次是第二阶段冲突指令
    assert "台账冲突" in instructions[0]
    assert "体检报告" in instructions[2]
    assert "台账冲突" in instructions[3]
    assert "台账冲突" in instructions[4]
    assert report.conflict_rounds == 4
    assert report.lint_rounds == 1
    assert report.blocked is False
    assert any("第二阶段冲突修复 2 轮后已清零" in note for note in report.notes)


def test_generate_failure_returns_last_good_draft_and_marks_degraded() -> None:
    calls = {"n": 0}

    def generate(_instruction: str) -> str:
        calls["n"] += 1
        if calls["n"] == 1:
            return "第一版可用稿。"
        raise RuntimeError("模型超时")

    def check_conflicts(text: str) -> list[Conflict]:
        return [_conflict()] if text == "冲突初稿。" else []

    text, _audit, _conflicts, report = run_gate(
        draft="冲突初稿。",
        generate=generate,
        check_conflicts=check_conflicts,
        check_lint=lambda _text: _error_audit(),
    )

    assert text == "第一版可用稿。"
    assert report.degraded is True
    assert report.blocked is False
    assert report.passed is False
    assert any("已返回上一版草稿" in note for note in report.notes)
    # 第一次成功 + 两次失败重试 = 3 次调用，绝不无限重试。
    assert calls["n"] == 3
