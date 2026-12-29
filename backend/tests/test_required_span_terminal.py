"""Synthetic boundary test for mandatory-source ranges (no model or storage)."""
import pytest

from app.llm.continuation_required import parse_required_sources, resolve_required_sources
from app.llm.continuation_selection import Passage


@pytest.mark.parametrize("stop", ["。", "！", "？", "!", "?", "；"])
def test_completed_quoted_sentence_does_not_force_the_unrelated_next_sentence(stop):
    anchor = "明日门开" + stop
    prefix = "此前无事。"
    body = prefix + anchor + "隔日的另一场对话" * 1600 + "。"
    p = Passage("anon-1", "开篇", body, 0)
    req = parse_required_sources("必须逐字引用前文原话「" + anchor + "」。")
    (selected,) = resolve_required_sources(req, [p])
    assert (selected.start, selected.end) == (len(prefix), len(prefix) + len(anchor))
    assert selected.text == anchor


def test_mid_sentence_keyword_still_retains_its_containing_sentence():
    body = "此前。老树旁，银铃已经响过了。下一幕。"
    p = Passage("anon-2", "开篇", body, 0)
    req = parse_required_sources("必须逐字引用前文原话「银铃」。")
    (selected,) = resolve_required_sources(req, [p])
    assert selected.text == "老树旁，银铃已经响过了。"
