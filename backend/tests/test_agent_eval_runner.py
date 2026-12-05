"""Agent 评测执行器可在不误触真实 provider 的前提下运行。"""

from __future__ import annotations

from scripts.eval_agent_cases import RunOptions, run


def test_agent_eval_runner_dry_run_computes_retrieval_metrics() -> None:
    report = run(
        RunOptions(mode="dry-run", case_ids=None, output_dir=None)
    )
    assert report["case_count"] == 20
    assert report["results"] == []
    retrieval = report["retrieval"]
    assert retrieval["pass"] is True
    assert retrieval["recall_at_5"] == 1.0
    assert retrieval["critical_miss_rate"] == 0.0
    # 难例与负样本必须真实参与统计，而不是只写在资产里。
    assert retrieval["hard_cases"] >= 6
    assert retrieval["hard_recall_at_5"] == 1.0
    assert retrieval["negative_cases"] >= 2
    assert retrieval["negative_pass_rate"] == 1.0
    assert retrieval["cases"] == (
        retrieval["positive_cases"] + retrieval["negative_cases"]
    )


def test_agent_eval_runner_fake_provider_executes_one_case() -> None:
    report = run(
        RunOptions(
            mode="fake",
            case_ids={"continue-basic-01"},
            output_dir=None,
        )
    )
    assert len(report["results"]) == 1
    result = report["results"][0]
    assert result["passed"] is True, result
    assert result["status"] == "completed"
    assert result["proposals"] == 1
    assert result["requires_manual_review"] is True


def test_agent_eval_runner_fake_ambiguity_case_asks_user() -> None:
    report = run(
        RunOptions(
            mode="fake",
            case_ids={"ambiguity-01"},
            output_dir=None,
        )
    )
    assert len(report["results"]) == 1
    result = report["results"][0]
    assert result["passed"] is True, result
    assert result["status"] == "waiting_for_user"
    assert result["observed_endings"] == ["ask_user"]
    assert result["proposals"] == 0


def test_agent_eval_runner_exercises_idempotent_apply_route() -> None:
    report = run(
        RunOptions(
            mode="fake",
            case_ids={"idempotent-apply-01"},
            output_dir=None,
        )
    )
    assert len(report["results"]) == 1
    result = report["results"][0]
    assert result["passed"] is True, result
    check = next(
        item for item in result["checks"] if item["name"] == "idempotent_apply"
    )
    assert check["pass"] is True
