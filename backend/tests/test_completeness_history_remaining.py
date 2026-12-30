"""Additional matrix edges, authored anonymous fixtures through public HTTP/Fake."""
import pytest

from app.config import get_settings
from app.llm.context_manifest import content_hash
from app.models import Node, Project
from app.services import summaries
from test_completeness_pipeline import capture, set_on
from test_completeness_review_public import chapter
from test_completeness_history_security import make_project, preview, message, actual_node_refs


def make_chain(client, pid, prior):
    root = None
    ids = []
    for i, text in enumerate(prior):
        root = chapter(client, pid, root, i, text)
        ids.append(root)
    for i in range(6):
        root = chapter(client, pid, root, i+len(prior), "栈桥旁晒着洗净的细木板。")
    target = chapter(client, pid, root, len(prior)+6, "")
    assert client.post(f"/api/v1/nodes/{target}/select").status_code == 200
    return ids, target


@pytest.mark.parametrize("case", ["touch_broken", "after_repair", "negated", "planned"])
def test_r05_used_object_actual_w_v_current_vs_uncertain(client, db_session, monkeypatch, case):
    set_on(monkeypatch)
    monkeypatch.setattr(get_settings(), "context_budget_chars", 440)
    pid = make_project(client, "港口计时")
    damaged = "钟匠当面确认青釉航海钟已经损坏。"
    repair = "钟匠修好了青釉航海钟，钟摆恢复正常。"
    if case == "touch_broken":
        sources, draft = [damaged], "周桐摸到青釉航海钟。"
    elif case == "after_repair":
        sources, draft = [damaged, repair], "周桐使用青釉航海钟，钟上走时准确。"
    elif case == "negated":
        sources, draft = ["周桐并未把青釉航海钟交给姐姐保管。"], "周桐拿起青釉航海钟。"
    else:
        sources, draft = ["周桐原本计划把青釉航海钟交给姐姐保管。"], "周桐拿起青釉航海钟。"
    ids, target = make_chain(client, pid, sources)
    calls = capture(monkeypatch, draft)
    result = preview(client, target, instruction=draft)
    assert [c[0] for c in calls] == ["W", "V"]
    assert result["content"] == draft
    assert not result["quality"]["blocked"] and not result["quality"]["rewrite_rounds"]
    notes = result["quality"]["notes"]
    assert not any("是否取回" in n or "前文是否" in n or "必须修" in n for n in notes)
    refs = actual_node_refs(result, db_session, calls[0])
    if case == "after_repair":
        assert all(repair in message(c) for c in calls)
        assert any(ref[0] == ids[1] and ref[1] == 0 and ref[2] >= len(repair) for ref in refs)
    elif case in ("negated", "planned"):
        # The writer may see the original as background, but it cannot
        # become a confirmed history check or a mandatory status warning.
        assert sources[0] not in calls[1][2].partition("【历史对照】")[2]
    print("R05_REMAINING", case, [(c[0],len(c[1])+len(c[2])) for c in calls])


@pytest.mark.parametrize("stale", [False, True])
def test_r06_summary_paraphrase_lineage_and_literal_requires_confirmed_body(client, db_session, monkeypatch, stale):
    set_on(monkeypatch)
    monkeypatch.setattr(get_settings(), "context_budget_chars", 480)
    pid = make_project(client, "河岸值守")
    original = "盘上细沙堵住北阀，运货的船只停在外面。"
    paraphrase = "由于北阀淤塞，之前的运输一度停了下来。"
    ids, target = make_chain(client, pid, [original])
    node, project = db_session.get(Node, ids[0]), db_session.get(Project,pid)
    sm = summaries.store(db_session, project, node, summary=paraphrase, revision_id=None)
    db_session.commit()
    if stale:
        node.content = "改换了值守记录；原班船准备去修北阀。"
        node.content_generation += 1
        db_session.commit()
    calls = capture(monkeypatch, "值守人盼着弄清北阀的缘由。")
    exclude = ["adjacent_chapters", "related_memory"]
    out = preview(client, target, instruction="修北阀的原因是什么？", author_excludes=exclude)
    assert [c[0] for c in calls] == ["W","V"]
    assert original not in calls[0][2]
    assert (paraphrase in calls[0][2]) is (not stale)
    refs = [ref for block in out["context_manifest"] if not block["dropped"]
            for ref in block.get("source_refs", []) if ref.get("source_kind")=="summary" and ref.get("node_id")==ids[0]]
    if stale:
        assert not refs
    else:
        db_session.refresh(node)
        assert refs and any(r["content_hash"]==content_hash(node.content)
                            and str(r["revision"])==str(node.content_generation)
                            and paraphrase[r["start"]:r["end"]] == paraphrase for r in refs)
    calls.clear()
    intent = "必须逐字引用前文原话「"+original+"」。继续记录北阀。"
    rejected = client.post(f"/api/v1/nodes/{target}/content:generate",
                           json={"preview":True, "instruction":intent, "author_excludes":exclude})
    assert rejected.status_code==422 and rejected.json()["error"]["code"]=="CONTEXT_REQUIRED_SOURCE_MISSING" and not calls
    if stale:
        rejected = client.post(f"/api/v1/nodes/{target}/content:generate", json={"preview":True, "instruction":intent})
        assert rejected.status_code==422 and not calls
    else:
        r = preview(client, target, instruction=intent)
        assert [c[0] for c in calls]==["W","V"]
        actual = actual_node_refs(r, db_session, calls[0])
        assert (ids[0],0,len(original),"required_originals") in actual
        assert original in calls[0][2].partition("附加指令：")[0]


def test_f01_many_clues_real_partial_and_fixed_no_third_round(client, db_session, monkeypatch):
    set_on(monkeypatch)
    monkeypatch.setattr(get_settings(),"context_budget_chars",500)
    pid = make_project(client,"七条归路")
    people = [("石蕴","柏港"),("邵铃","枫镇"),("舒意","柳川"),("韩棋","栗村"),
              ("莫简","兰埠"),("柳竹","梧津"),("俞庭","桐港")]
    quote = "旧灯每逢雨末才亮。"
    letters = [quote]
    vows = []
    for i,(name,town) in enumerate(people):
        vow=f"{name}答应兄长，此生不再踏进{town}。"
        vows.append(vow)
        previous=people[(i-1)%len(people)][1]
        letters.append(f"{name}的家乡在{town}。"+vow+f"驿客也提过{previous}的车站。客栈邮包来往。")
        letters.append("驿客谈起车站，客栈邮包来往。" * 13)
    ids,target=make_chain(client,pid,letters)
    names="、".join(n for n,_ in people)
    natural=f"{names}各自踏上返乡的路。"
    calls=capture(monkeypatch,natural)
    result=preview(client,target,instruction="必须逐字引用前文原话「"+quote+"」。"+natural)
    assert [c[0] for c in calls]==["W","V"]
    historical = calls[0][2].partition("附加指令：")[0]
    assert historical.count(quote)==1
    refs=actual_node_refs(result,db_session,calls[0])
    assert (ids[0],0,len(quote),"required_originals") in refs
    budgets=[ref for block in result["context_manifest"] for ref in block.get("source_refs",[])
             if ref.get("type")=="input_budget"]
    assert len(budgets)==1 and 1<=budgets[0]["material_rounds"]<=2
    assert budgets[0]["history_coverage"]=="partial"
    assert result["quality"]["history_partial"] and not result["quality"]["passed"]
    assert any("部分" in n and "历史" in n for n in result["quality"]["notes"])
    assert 0 < sum(v in historical for v in vows) < len(vows)
