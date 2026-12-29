"""第二轮独立验收：从原文来源、可见范围和 Fake 实发核对。"""
import pytest

from app.config import get_settings
from app.llm.base import LLMResult
from app.llm.context_pack import build_content_context, fit_context_user
from app.llm.continuation_required import RequiredSource, parse_required_sources
from app.llm.continuation_selection import Passage, select_continuation
from app.llm.providers import FakeProvider
from app.routers.tree import _content_policy
from app.schemas import ContentGenerateRequest, GenerationSettings
from test_remediation_selection import chain


@pytest.mark.parametrize("strategy", ["legacy", "shadow", "candidate"])
@pytest.mark.parametrize("query", [
    "必须逐字引用第一章「旧渡口」，「墨绿水车」。",
    "必须引用第1章的原话‘墨绿水车’。",
    "必须保留第一章原文「墨绿水车」。",
    "必须逐字引用第一章「墨绿水车，找不到就停止。",
    "必须引用第一〇二章原话「北站」。",
])
def test_required_missing_is_not_sent(client, db_session, monkeypatch, strategy, query):
    _, path = chain(db_session, ["旧渡口空无一人。", "北站要关了。"], "继续。")
    monkeypatch.setattr(get_settings(), "continuation_strategy", strategy)
    calls = []

    def capture(self, **kwargs):
        calls.append(kwargs)
        return LLMResult(text="一阵风。", model=self.model)

    monkeypatch.setattr(FakeProvider, "generate_text", capture)
    res = client.post(f"/api/v1/nodes/{path[-1].id}/content:generate",
                      json={"instruction": query, "preview": True})
    assert (res.status_code, len(calls)) == (422, 0)
    assert "CONTEXT_REQUIRED_SOURCE_" in res.text


def test_quoted_list_inherits_scope_only_in_same_sentence():
    req = "必须逐字引用第一〇二章「甲」，「乙」。‘丙’是下一章的标题。"
    assert parse_required_sources(req) == (RequiredSource(102, "甲"), RequiredSource(102, "乙"))
    assert not parse_required_sources("不要逐字引用第一章‘甲’。")
    assert not parse_required_sources("他不知道‘明天’意味着什么。")
    assert parse_required_sources("必须逐字引用第1〇2章「北站」。") == (RequiredSource(102, "北站"),)
    assert not parse_required_sources("不得引用第八章原文「水车」，必须保留悬念。")


@pytest.mark.parametrize("strategy", ["legacy", "shadow", "candidate"])
def test_required_and_reference_keep_each_span_once(db_session, monkeypatch, strategy):
    p, path = chain(db_session, [" 道口结冰。火车进站。雪停了。 ", "潮声。"], "继续。")
    monkeypatch.setattr(get_settings(), "continuation_strategy", strategy)
    settings = GenerationSettings(reference_node_ids=[path[0].id], reference_text="参考叙事节奏")
    ctx = build_content_context(session=db_session, project=p, node=path[-1], active_path=path,
                                mode="generate", instruction="务必引用第一章原话「火车」。",
                                settings=settings)
    for retry in ("", "改写结尾。"):
        user = str(fit_context_user(ctx, retry))
        for piece in ("道口结冰。", "火车进站。", "雪停了。", "参考叙事节奏"):
            assert user.count(piece) == 1
        ranges = sorted((r["start"], r["end"]) for b in ctx.blocks if not b.dropped
                        for r in b.source_refs if r.get("node_id") == path[0].id and "start" in r)
        assert all(a[1] <= b[0] for a, b in zip(ranges, ranges[1:]))


@pytest.mark.parametrize("strategy", ["legacy", "shadow", "candidate"])
@pytest.mark.parametrize("excluded", ["adjacent_chapters", "related_memory", "none"])
def test_reference_nodes_follow_source_scope(db_session, monkeypatch, strategy, excluded):
    p, path = chain(db_session, ["旧桥桥底有神秘标记。", "小船。", "木头。", "昨日留下朱红印章。"], "继续。")
    monkeypatch.setattr(get_settings(), "continuation_strategy", strategy)
    settings = GenerationSettings(reference_node_ids=[path[0].id, path[-2].id])
    request = ContentGenerateRequest(instruction="继续。", preview=True, settings=settings,
                                     author_excludes=[] if excluded == "none" else [excluded])
    policy = _content_policy(p, path[-1], path, request)
    ctx = build_content_context(session=db_session, project=p, node=path[-1],
                                active_path=path, mode="generate", instruction="继续。",
                                settings=settings, policy=policy)
    user = str(fit_context_user(ctx))
    for node, category in [(path[0], "related_memory"), (path[-2], "adjacent_chapters")]:
        assert user.count(node.content) == int(category != excluded)
        refs = [r for b in ctx.blocks if not b.dropped for r in b.source_refs
                if r.get("node_id") == node.id and "start" in r]
        assert len(refs) == int(category != excluded)
        for ref in refs:
            assert node.content[ref["start"]:ref["end"]] in user


def test_polish_tail_declares_only_transmitted_range(db_session):
    p, path = chain(db_session, ["  " + "船正在远去。" * 180 + "潮落。  "], "继续。")
    path[-1].content = "她停下来。"
    db_session.commit()
    ctx = build_content_context(session=db_session, project=p, node=path[-1],
                                active_path=path, mode="polish", instruction="润色")
    user = str(fit_context_user(ctx))
    block = ctx.block("adjacent_chapters")
    ref, = block.source_refs
    raw = path[0].content[ref["start"]:ref["end"]]
    assert raw == path[0].content.strip()[-240:] and raw in user
    assert ref["partial"] and block.truncated and "全文" not in block.text


def test_other_scene_is_not_a_confirmed_action_result():
    text = ("他捧着碧玉匣，打算开锁。" + "纸窗透着微光。" * 190 +
            "隔壁的房东打开了锁，里面是空屋。" + "雨落下来。" * 260)
    result = select_continuation(
        passages=[Passage("a", "旧事", text, 0, source_length=len(text)),
                  Passage("b", "最近", "她离开。", 1, continuity=True)],
        hints="承接「碧玉匣」开锁的结果。", budget=1700)
    assert "action_result" in result.missing


@pytest.mark.parametrize("has_far", [False, True])
def test_exact_budget_only_reserves_headers_that_are_sent(has_far):
    from app.llm.continuation_fit import pack

    tail = "他熄了灯。"
    rows = [Passage("near", "近日", tail, 4, continuity=True, source_length=len(tail))]
    if has_far:
        old = "瓷猫腹内有纸条。"
        rows.append(Passage("far", "旧事", old, 0, source_length=len(old)))

    def fit(limit):
        return pack(passages=rows, parts=[], hints="看着「瓷猫」", aliases={},
                    available=limit, pinned=frozenset(), recent_ids={"near"})

    baseline = fit(2000)
    assert tail in baseline.adjacent
    assert bool(baseline.sections["related_memory"]) == has_far
    exact = fit(baseline.used_chars)
    assert exact.adjacent == baseline.adjacent
    assert exact.sections["related_memory"] == baseline.sections["related_memory"]
    assert fit(baseline.used_chars - 1).used_chars < baseline.used_chars


def test_candidate_excluded_summary_stays_auditable(db_session, monkeypatch):
    from test_remediation_selection import assemble

    project, path = chain(db_session, ["夜色。", "雨停。"], "继续。")
    ctx, _ = assemble(db_session, project, path, monkeypatch, excludes=["chapter_summaries"])
    block = ctx.block("chapter_summaries")
    assert block is not None and block.dropped and not block.source_refs
    assert block.reason == "excluded_by_author"
