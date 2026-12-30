"""Anonymous public regressions: distinguish an asserted object change from speech and intent."""
import pytest

from app.config import get_settings
from app.models import Node
from test_completeness_pipeline import capture, set_on
from test_completeness_history_security import make_project, preview, message, actual_node_refs
from test_completeness_history_remaining import make_chain


# All judgments and content are fixed before changing implementation.
@pytest.mark.parametrize("name,prior,anchor,forbidden", [
    ("indirect_order", ["母亲吩咐杜宁把刻雁纹的白银怀表交给叔叔保管。"], "", "交给叔叔保管"),
    ("directive_after_comma", ["母亲叮嘱杜宁，务必把刻雁纹的白银怀表托付叔叔，杜宁始终没有照办。"], "", "托付叔叔"),
    ("quoted_multisentence", ["母亲说：“记住昨天的安排。把刻雁纹的白银怀表交给叔叔保管吧。”杜宁最终没有照做。"], "", "交给叔叔保管"),
    ("reported_question", ["杜宁问母亲：「把刻雁纹的白银怀表交给叔叔保管吗？」"], "", "交给叔叔保管"),
    ("mixed_different_object", ["母亲嘱咐杜宁把刻雁纹的白银怀表交给叔叔，杜宁亲手把紫檀木梳交给姐姐。"], "", "交给叔叔"),
    ("explicit_actual_after_order", ["母亲嘱咐杜宁把刻雁纹的白银怀表交给叔叔，杜宁当晚果然把刻雁纹的白银怀表交给了叔叔。"], "杜宁当晚果然把刻雁纹的白银怀表交给了叔叔。", "母亲嘱咐"),
    ("speech_ends_then_act", ["杜宁说完便把刻雁纹的白银怀表交给叔叔。"], "杜宁说完便把刻雁纹的白银怀表交给叔叔。", ""),
    ("object_name_quoted_but_act_outside", ["杜宁把“刻雁纹的白银怀表”交给叔叔。"], "杜宁把“刻雁纹的白银怀表”交给叔叔。", ""),
    ("actual_and_unrelated_denial", ["杜宁把刻雁纹的白银怀表交给叔叔，但并未把紫檀木梳交给姐姐。"], "杜宁把刻雁纹的白银怀表交给叔叔，", "紫檀木梳"),
    ("explicit_same_act_retraction", ["杜宁把刻雁纹的白银怀表交给叔叔。其实杜宁根本没有交。"], "", "交给叔叔"),
    ("return_quoted_not_completed", ["杜宁把刻雁纹的白银怀表交给叔叔。", "叔叔说：「我会把刻雁纹的白银怀表还给你。」后来并没有还。"], "杜宁把刻雁纹的白银怀表交给叔叔。", "还给你"),
    ("actual_return", ["杜宁把刻雁纹的白银怀表交给叔叔。", "叔叔终于把刻雁纹的白银怀表交还给杜宁。"], "", ""),
    ("quoted_denial_not_correction", ["杜宁把刻雁纹的白银怀表交给叔叔。沈舟谎称：『其实杜宁根本没有交。』"], "杜宁把刻雁纹的白银怀表交给叔叔。", "根本没有交"),
    ("different_actor_denial_not_correction", ["杜宁把刻雁纹的白银怀表交给叔叔。其实沈舟根本没有交。"], "杜宁把刻雁纹的白银怀表交给叔叔。", "沈舟根本没有交"),
    ("unexecuted_return_does_not_undo_handover", ["杜宁把刻雁纹的白银怀表交给叔叔。后来杜宁并未取回。"], "杜宁把刻雁纹的白银怀表交给叔叔。", "并未取回"),
])
def test_object_assertion_through_actual_review_and_writer(client, db_session, monkeypatch, name, prior, anchor, forbidden):
    set_on(monkeypatch)
    monkeypatch.setattr(get_settings(), "context_budget_chars", 440)
    p = make_project(client, "河湾杂记")
    ids, target = make_chain(client, p, prior)
    draft = "杜宁从衣袋里掏出刻雁纹的白银怀表。"
    calls = capture(monkeypatch, draft)
    result = preview(client, target, instruction=draft)
    assert [c[0] for c in calls] == ["W", "V"]
    assert result["content"] == draft and not result["quality"]["blocked"] and not result["quality"]["rewrite_rounds"]
    comparison = calls[1][2].partition("【历史对照】")[2]
    warning = any("前文是否已取回" in n for n in result["quality"]["notes"])
    print("OBJECT_ASSERTION", name, "warning", warning, "comparison", comparison)
    assert warning == bool(anchor)
    if anchor:
        assert anchor in comparison
        refs = actual_node_refs(result, db_session, calls[0])
        assert any(ref[0] in ids and anchor in db_session.get(Node, ref[0]).content[ref[1]:ref[2]] for ref in refs)
    if forbidden:
        assert forbidden not in comparison
    if name == "actual_return":
        assert prior[1] in comparison
