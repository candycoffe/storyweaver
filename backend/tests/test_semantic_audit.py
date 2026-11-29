"""语义体检：prompt、findings 收口与失败降级。"""

from __future__ import annotations

import json

from app.errors import AppError
from app.models import CharacterRelation, NarrativeEvent, NarrativeFact, Node, Project
from app.services.semantic_audit import (
    MAX_TEXT_CHARS,
    build_semantic_prompt,
    normalize_semantic,
    run_semantic_audit,
)


def _project() -> Project:
    return Project(id="p1", title="语义体检")


def _node() -> Node:
    return Node(
        id="n1",
        project_id="p1",
        title="01 打烊",
        summary="林默在旧书店发现断剑。",
    )


def _fact() -> NarrativeFact:
    return NarrativeFact(
        id="f1",
        project_id="p1",
        subject_type="character",
        subject_name="林默",
        predicate="location",
        value="旧书店",
        confidence="fact",
        source="author",
    )


def _relation() -> CharacterRelation:
    return CharacterRelation(
        id="r1",
        project_id="p1",
        a_name="林默",
        b_name="苏眠",
        surface="信任",
        true_relation="卧底",
        known_by_json=json.dumps({"林默": False, "读者": True}, ensure_ascii=False),
        facade=1,
    )


def _event() -> NarrativeEvent:
    return NarrativeEvent(
        id="e1",
        project_id="p1",
        kind="foreshadow",
        description="断剑的来历",
        keywords_json=json.dumps(["断剑", "来历"], ensure_ascii=False),
        state="planted",
    )


def test_prompt_includes_text_and_ledger() -> None:
    system, user = build_semantic_prompt(
        project=_project(),
        node=_node(),
        text="林默把断剑收进柜台。",
        facts=[_fact()],
        relations=[_relation()],
        events=[_event()],
        mode="generate",
    )
    assert "只做语义体检" in system
    assert "林默把断剑收进柜台。" in user
    assert "林默｜location：旧书店" in user
    assert "真实：卧底" in user
    assert "断剑的来历" in user
    assert "semantic.fact_loss" in user
    assert "semantic.voice_homogenization" in user


def test_normalize_filters_invalid_and_sets_status() -> None:
    parsed = {
        "findings": [
            {
                "rule_id": "semantic.hollow_assertion",
                "severity": "FAIL",
                "excerpt": "他觉得很孤独。",
                "reason": "只有抽象判断",
                "suggestion": "写一个具体动作",
            },
            {
                "rule_id": "semantic.fact_loss",
                "severity": "WARN",
                "excerpt": "断剑被收进柜台。",
                "reason": "未写到断口细节",
                "suggestion": "补一句断口",
            },
            {
                "rule_id": "semantic.unknown",
                "severity": "FAIL",
                "excerpt": "无效规则",
                "reason": "x",
                "suggestion": "x",
            },
            {
                "rule_id": "semantic.false_depth",
                "severity": "WARN",
                "excerpt": "",
                "reason": "空证据",
                "suggestion": "x",
            },
        ]
    }
    result = normalize_semantic(parsed)
    assert result["status"] == "fail"
    assert len(result["findings"]) == 2
    assert result["findings"][0]["label"] == "空洞断言"

    warn_only = normalize_semantic(
        {
            "findings": [
                {
                    "rule_id": "semantic.false_depth",
                    "severity": "WARN",
                    "excerpt": "命运在此刻转弯。",
                    "reason": "大词",
                    "suggestion": "删掉",
                }
            ]
        }
    )
    assert warn_only["status"] == "pass"
    assert len(warn_only["findings"]) == 1


def test_normalize_rejects_non_list() -> None:
    assert normalize_semantic({})["status"] == "error"
    assert normalize_semantic({"findings": "bad"})["status"] == "error"
    assert normalize_semantic("bad")["status"] == "error"


class _Service:
    def __init__(self, result=None, error=None):
        self.result = result
        self.error = error

    def generate_json(self, **kwargs):
        if self.error:
            raise self.error
        return self.result, None


def test_run_semantic_audit_parses_output() -> None:
    service = _Service(
        result={
            "findings": [
                {
                    "rule_id": "semantic.emotion_label",
                    "severity": "FAIL",
                    "excerpt": "他很悲伤。",
                    "reason": "直接命名情绪",
                    "suggestion": "写他手上的动作",
                }
            ]
        }
    )
    result = run_semantic_audit(
        service=service,
        project=_project(),
        node=_node(),
        text="他很悲伤。",
        facts=[],
        relations=[],
        events=[],
    )
    assert result["status"] == "fail"
    assert result["findings"][0]["label"] == "情感直呼"


def test_run_semantic_audit_degrades_on_model_error() -> None:
    service = _Service(error=AppError(504, "LLM_TIMEOUT", "超时", True))
    result = run_semantic_audit(
        service=service,
        project=_project(),
        node=_node(),
        text="正文。",
        facts=[],
        relations=[],
        events=[],
    )
    assert result["status"] == "error"
    assert result["findings"] == []


def test_run_semantic_audit_reports_full_coverage_for_short_text() -> None:
    service = _Service(result={"findings": []})
    text = "正" * 1000
    result = run_semantic_audit(
        service=service,
        project=_project(),
        node=_node(),
        text=text,
        facts=[],
        relations=[],
        events=[],
    )
    assert result["truncated"] is False
    assert result["text_chars"] == 1000
    assert result["coverage_chars"] == 1000


def test_run_semantic_audit_marks_truncated_coverage() -> None:
    service = _Service(result={"findings": []})
    text = "正" * (MAX_TEXT_CHARS + 123)
    result = run_semantic_audit(
        service=service,
        project=_project(),
        node=_node(),
        text=text,
        facts=[],
        relations=[],
        events=[],
    )
    assert result["truncated"] is True
    assert result["text_chars"] == MAX_TEXT_CHARS + 123
    assert result["coverage_chars"] == MAX_TEXT_CHARS