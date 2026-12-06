"""卧床状态冲突：台账写明某人起不来，正文却让他照常行动。

第一轮盲评的 C3b 写「他站在窗前说话」「他的脚步声在地板上响」，而台账明确记着
「自埋葬兔子那天早上起一直睡在一楼床上没有起来，只坐起看窗外」——硬冲突，
但当时的冲突检测只查「死人出场」，查不到「病人下床」。
"""

from __future__ import annotations

from app.models import CharacterRelation, NarrativeFact, Node, Project
from app.services.consistency_audit import audit_draft


def _project() -> Project:
    return Project(id="p", title="卧床")


def _node() -> Node:
    return Node(
        id="n",
        project_id="p",
        title="第十五章",
        summary="她一个人上到二楼",
        content="",
    )


def _fact(value: str, predicate: str = "status") -> NarrativeFact:
    return NarrativeFact(
        id="f1",
        project_id="p",
        subject_type="character",
        subject_name="制造者",
        predicate=predicate,
        value=value,
        confidence="fact",
        evidence="",
        status="active",
    )


def _relation() -> CharacterRelation:
    return CharacterRelation(
        id="r1",
        project_id="p",
        a_name="制造者",
        b_name="主角",
        surface="",
        true_relation="",
        known_by_json="{}",
        facade=0,
        status="active",
    )


def _audit(text: str, facts: list[NarrativeFact]) -> list:
    # 直接测判定规则本身：实体词典从台账实体名构建，与产品一致。
    from app.services.consistency_audit import (
        Entity,
        _check_incapacitated,
    )

    entities = [
        Entity(name=fact.subject_name, type=fact.subject_type) for fact in facts
    ]
    return _check_incapacitated(_sentences_of(text), entities, facts)


def _sentences_of(text: str):
    from app.services.consistency_audit import _sentences

    return _sentences(text)


def test_bedridden_character_moving_is_conflict() -> None:
    facts = [
        _fact("自埋葬兔子那天早上起一直睡在一楼床上没有起来，只坐起看窗外")
    ]
    text = "制造者站了起来，走到窗前。"
    conflicts = _audit(text, facts)
    assert len(conflicts) == 1, conflicts
    assert conflicts[0].rule_id == "ledger.incapacitated_moves"
    assert conflicts[0].severity == "error"
    assert conflicts[0].entity == "制造者"


def test_mentioned_without_action_is_not_conflict() -> None:
    """只提到人、不写他行动，不算冲突。"""
    facts = [_fact("一直睡在一楼床上没有起来")]
    text = "她想起制造者躺在床上的样子。"
    assert _audit(text, facts) == []


def test_flashback_is_not_conflict() -> None:
    """回忆里的行动不算冲突：明确标记了是回忆。"""
    facts = [_fact("一直睡在一楼床上没有起来")]
    text = "记得制造者站在厨房里切东西。"
    assert _audit(text, facts) == []


def test_weak_state_is_not_conflict() -> None:
    """「他很虚弱」不是卧床；措辞含糊时不能报，否则作者会不再信任这条规则。"""
    facts = [_fact("很虚弱，脸色发白")]
    text = "制造者站在门口看着她。"
    assert _audit(text, facts) == []


def test_other_predicate_is_ignored() -> None:
    facts = [_fact("一直睡在一楼床上没有起来", predicate="action")]
    text = "制造者站在门口看着她。"
    assert _audit(text, facts) == []


def test_pronoun_case_is_left_to_semantic_audit() -> None:
    """只用代词时**不报**：中文里「他」指谁无法确定性判定。

    这一类（C3b 的「他的脚步声才在地板上响起来」）交给语义体检的
    self_contradiction 规则——它带前文原文对照，能真的判断。
    """
    facts = [
        _fact("自埋葬兔子那天早上起一直睡在一楼床上没有起来，只坐起看窗外")
    ]
    text = "过了大概二十秒，他的脚步声才在地板上响起来，很慢，又停下了。"
    assert _audit(text, facts) == []
