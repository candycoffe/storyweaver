"""Author-bound literal-diff regression independent of the planner's prose."""
import pytest
from app.errors import AppError
from app.services.agent_literal_edit import parse_literal_edit, verify_literal_result

GOAL = "只把本章首句“灯亮了。”替换为“灯熄了。”，其余原文必须逐字保持不变。"

def test_literal_hash_and_remainder_are_exact():
    old = "  灯亮了。\\r\\n她仍留着  两格空白。🪶"
    new = "  灯熄了。\\r\\n她仍留着  两格空白。🪶"
    assert parse_literal_edit(GOAL).apply(old) == new
    verify_literal_result(GOAL, old, new)
    for candidate in (old, new.strip(), new.replace("  两", " 两"), new + "。"):
        with pytest.raises(AppError) as error:
            verify_literal_result(GOAL, old, candidate)
        assert error.value.code == "AGENT_LOCAL_EDIT_SCOPE_MISMATCH"

@pytest.mark.parametrize("original", ["灯亮了。后来灯亮了。", "引言。灯亮了。", "没有灯。"])
def test_wrong_anchor_never_rewrites_whole_chapter(original):
    with pytest.raises(AppError):
        parse_literal_edit(GOAL).apply(original)

@pytest.mark.parametrize("goal", [
    "只替换首句，其余不变。",
    "把首句改得更自然，其他文字原样保留。只出提案，不要重写整章。",
    "不要把“灯亮了。”替换为“灯熄了。”，其他不动。",
    "只把“甲”替换为“乙”、把“丙”替换为“丁”，其他不动。",
])
def test_unsupported_scope_asks_for_clarification(goal):
    with pytest.raises(AppError) as error:
        parse_literal_edit(goal)
    assert error.value.code == "AGENT_LOCAL_EDIT_AMBIGUOUS"

def test_ordinary_generation_does_not_become_a_replacement():
    assert parse_literal_edit("创作钟楼的一章，保留角色，顺序可以改变。") is None


@pytest.mark.parametrize("keep", ["其余一个字都别动", "其他所有字都不能动", "其余不要改", "其余不得改", "保留其他文字", "其余的文字不要随意调整"])
def test_colloquial_rest_is_still_a_scope_contract(keep):
    goal = "把本章首句“灯亮了。”改成“灯熄了。”，" + keep
    assert parse_literal_edit(goal).apply("灯亮了。🪶") == "灯熄了。🪶"
