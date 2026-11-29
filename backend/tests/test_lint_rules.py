"""新增 lint 规则：三重排比、段落均一、段首主题句、同构句式、万能修饰词。"""

from __future__ import annotations

import json

from app.llm.style_contract import (
    audit_text,
    compile_style_contract,
    relaxed_checks,
)
from app.models import Project


def _contract():
    return compile_style_contract(Project(title="lint 测试"))


def _ids(text: str) -> set[str]:
    return {issue["rule_id"] for issue in audit_text(text, _contract())["issues"]}


def test_triple_parallel_detected() -> None:
    assert "ai.triple_parallel" in _ids(
        "有的在笑，有的在哭，有的在沉默。"
    )
    assert "ai.triple_parallel" in _ids(
        "他一会儿看表，一会儿看门，一会儿看手机。"
    )


def test_uniform_paragraphs_topic_openers_and_isomorphic() -> None:
    text = (
        "他把门推开。灯还没亮。\n\n"
        "他站在门口。雨声很密。\n\n"
        "他看见柜台。上面有灰。\n\n"
        "他伸手去摸。指尖发凉。"
    )
    ids = _ids(text)
    assert "ai.uniform_paragraphs" in ids
    assert "ai.topic_sentence_openers" in ids


def test_isomorphic_sentence_run_detected() -> None:
    ids = _ids("他推门。他坐下。他抬头。他开口。他沉默。")
    assert "ai.isomorphic_sentences" in ids


def test_filler_adverbs_detected() -> None:
    assert "ai.filler_adverbs" in _ids(
        "她深深地看了一眼，又轻轻地叹气，然后静静地走开。"
    )


def test_clean_text_does_not_trigger_new_rules() -> None:
    text = "他把钥匙放在桌上，出门。风从门缝里进来。"
    new_rules = {
        "ai.triple_parallel",
        "ai.uniform_paragraphs",
        "ai.topic_sentence_openers",
        "ai.isomorphic_sentences",
        "ai.filler_adverbs",
    }
    assert _ids(text) & new_rules == set()


def test_new_rules_are_warnings_not_errors() -> None:
    text = (
        "有的在笑，有的在哭，有的在沉默。\n\n"
        "她把杯子放下，又拿起来。\n\n"
        "窗外有风。\n\n"
        "她深深地看了一眼，又轻轻地叹气，然后静静地走开。"
    )
    audit = audit_text(text, _contract())
    for issue in audit["issues"]:
        if issue["rule_id"].startswith("ai.") and issue["rule_id"] in {
            "ai.triple_parallel",
            "ai.uniform_paragraphs",
            "ai.topic_sentence_openers",
            "ai.isomorphic_sentences",
            "ai.filler_adverbs",
        }:
            assert issue["severity"] == "warning"

def test_relaxed_pov_rule_suppresses_first_person_leak() -> None:
    project = Project(
        title="视角放宽",
        writing_style_json=json.dumps(
            {"profile": {"pov": "第三人称限知"}}, ensure_ascii=False
        ),
    )
    contract = compile_style_contract(project)
    text = "我推门进去，雨声跟着灌进来。"

    base = audit_text(text, contract)
    assert any(
        issue["rule_id"] == "ai.first_person_leak"
        and issue["severity"] == "error"
        for issue in base["issues"]
    )

    suppressed = relaxed_checks(contract, ["POV"])
    assert "pov" in suppressed
    relaxed = audit_text(text, contract, suppressed_checks=suppressed)
    assert not any(
        issue["rule_id"] == "ai.first_person_leak"
        for issue in relaxed["issues"]
    )


def test_same_fatigue_word_counts_as_one_warning() -> None:
    text = "他仿佛看见门开。她仿佛听见雨。他又仿佛想起什么。"
    issues = audit_text(text, _contract())["issues"]
    fatigue = [
        issue
        for issue in issues
        if issue["rule_id"] == "ai.fatigue_word" and "仿佛" in issue["label"]
    ]
    assert len(fatigue) == 1
