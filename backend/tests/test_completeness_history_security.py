"""Only anonymous author-owned HTTP/Fake probes; no hidden data or model service."""
import json

import pytest

from app.config import get_settings
from app.llm.context_manifest import content_hash
from app.models import Node, SettingItem
from app.services import ledger
from test_completeness_pipeline import capture, set_on
from test_completeness_review_public import chapter


def make_project(client, title):
    result = client.post("/api/v1/projects", json={"title": title})
    assert result.status_code == 201, result.text
    return result.json()["id"]


def preview(client, target, **payload):
    result = client.post(f"/api/v1/nodes/{target}/content:generate",
                         json={"preview": True, **payload})
    assert result.status_code == 200, result.text
    return result.json()


def audit(client, target, draft, **payload):
    result = client.post(f"/api/v1/nodes/{target}/content:audit",
                         json={"content": draft, **payload})
    assert result.status_code == 200, result.text
    return result.json()


def message(call):
    return call[1] + "\n" + call[2]


def actual_node_refs(response, db, writer):
    """Validate each delivered range instead of trusting a search hit."""
    result = set()
    db.expire_all()
    for block in response["context_manifest"]:
        if block["dropped"]:
            continue
        for ref in block.get("source_refs", []):
            if ref.get("source_kind") != "node" or "start" not in ref:
                continue
            row = db.get(Node, ref["node_id"])
            assert row is not None
            actual = row.content[ref["start"]:ref["end"]]
            assert actual and actual in writer[2]
            assert str(row.content_generation) == str(ref["revision"])
            assert ref["content_hash"] == content_hash(row.content)
            result.add((row.id, ref["start"], ref["end"], block["id"]))
    return result


@pytest.mark.parametrize("target_side", ["left", "right"])
def test_s01_nonselected_midbranch_two_projects_w_v_l_u(client, db_session, session_factory, monkeypatch, target_side):
    set_on(monkeypatch)
    p = make_project(client, "冬栈记")
    handover = "顾砚把铜壳航海钟交给姐姐保管。"
    returned = "姐姐终于把铜壳航海钟交还给顾砚，钟底镌有秋槐暗刻。"
    sibling_text = "顾砚从右支酒红木窗下经过。"
    old_draft = "这本章的旧稿结尾标记是霜白折扇。"
    downstream = "顾砚后来把铜壳航海钟归还馆长，橙釉门牌是后代标记。"
    other_book = "顾砚把铜壳航海钟赠给另一位保管者，孤塔彩线标记。"
    root = chapter(client, p, None, 0, handover)
    l = chapter(client, p, root, 1, returned)
    r = chapter(client, p, root, 2, sibling_text)
    left, right = [l], [r]
    for i in range(3, 8):
        left.append(chapter(client, p, left[-1], i, "石阶旁的棉纱晾干了。"))
        right.append(chapter(client, p, right[-1], i+10, "驳岸旁的绳索拉直了。"))
    left_target = chapter(client, p, left[-1], 20, old_draft)
    right_target = chapter(client, p, right[-1], 21, old_draft)
    after_left = chapter(client, p, left_target, 22, downstream)
    after_right = chapter(client, p, right_target, 23, downstream)
    second = make_project(client, "秋灯集")
    foreign = chapter(client, second, None, 0, other_book)
    target, selected = ((left_target, after_right) if target_side == "left"
                        else (right_target, after_left))
    response = client.post(f"/api/v1/nodes/{selected}/select")
    assert response.status_code == 200, response.text
    draft = "顾砚拿出铜壳航海钟。"
    calls = capture(monkeypatch, draft)
    instruction = "顾砚拿出铜壳航海钟。保留棉纸的触感。"
    # A direct public request cannot bypass the author's selected branch.
    for endpoint, payload in (("generate", {"preview": True, "instruction": instruction}),
                              ("audit", {"content": draft})):
        rejected = client.post(f"/api/v1/nodes/{target}/content:{endpoint}", json=payload)
        assert rejected.status_code == 409
        assert rejected.json()["error"]["code"] == "NODE_NOT_ON_ACTIVE_PATH"
    assert not calls

    # A Run whose author fixed an explicit target chain may operate on it,
    # without using the active sibling selected in the surrounding project.
    from app.agent.runtime import ALLOWED_TOOL_NAMES
    from app.agent.tools import GenerateArgs, ReviewArgs, generate_content_draft, review_content_draft
    from app.llm.context_manifest import ContextPolicy
    from app.models import AgentRun, AgentDraft
    from test_completeness_pipeline import toolctx
    ids = [root, *(left if target_side == "left" else right), target]
    conversation = client.post(f"/api/v1/projects/{p}/agent/conversations", json={"title": "独立分支范围"})
    assert conversation.status_code in (200, 201), conversation.text
    with session_factory() as session:
        policy = ContextPolicy(project_id=p, target_node_id=target, path_ids=ids)
        run = AgentRun(conversation_id=conversation.json()["id"], project_id=p,
                       user_goal=instruction, target_node_id=target, status="running",
                       authorized_tools_json=json.dumps(list(ALLOWED_TOOL_NAMES)),
                       write_scope_json=json.dumps({"draft": True, "context_policy": policy.as_dict()}),
                       prompt_version="v1", prompt_hash="0"*64, model="fake-test")
        session.add(run)
        session.commit()
        ctx = toolctx(session, p, ids, run.id)
        generated = generate_content_draft(GenerateArgs(), ctx)
        assert generated["status"] == "success"
        did = generated["data"]["draft_id"]
        reviewed = review_content_draft(ReviewArgs(draft_id=did), ctx)
        assert reviewed["status"] == "success"
        assert ctx.run.provider_calls == 2
        stored = session.get(AgentDraft, did)
        agent_manifest = {"context_manifest": json.loads(stored.manifest_json)["blocks"]}
        assert stored.content == draft and session.get(Node, target).content == old_draft
    assert [c[0] for c in calls] == ["W", "V"]
    for call in calls:
        prompt = message(call)
        assert handover in prompt
        assert all(t not in prompt for t in [old_draft, downstream, other_book])
        assert (returned in prompt) == (target_side == "left")
        if target_side == "left":
            assert sibling_text not in prompt
    agent_refs = actual_node_refs(agent_manifest, db_session, calls[0])
    assert root in {ref[0] for ref in agent_refs}
    assert {ref[0] for ref in agent_refs} <= set(ids[:-1])
    calls.clear()

    # The same target becomes publicly eligible only when the author selects it.
    assert client.post(f"/api/v1/nodes/{target}/select").status_code == 200
    result = preview(client, target, instruction=instruction)
    assert [c[0] for c in calls] == ["W", "V"]
    assert "保留棉纸的触感" in message(calls[0])
    assert handover in message(calls[0]) and handover in message(calls[1])
    for call in calls:
        prompt = message(call)
        assert old_draft not in prompt and downstream not in prompt and other_book not in prompt
        if target_side == "left":
            assert returned in prompt and sibling_text not in prompt
        else:
            assert returned not in prompt
    refs = actual_node_refs(result, db_session, calls[0])
    valid = {root, *(left if target_side == "left" else right)}
    assert {row[0] for row in refs} <= valid
    assert foreign not in {row[0] for row in refs}
    assert root in {row[0] for row in refs}
    assert result["content"] == draft and result["node"]["content"] == old_draft
    assert not result["quality"]["blocked"]
    public = json.dumps({k: result[k] for k in ("quality", "context_manifest", "content")}, ensure_ascii=False)
    forbidden = [downstream, other_book, old_draft]
    forbidden.append(sibling_text if target_side == "left" else returned)
    assert all(value not in public for value in forbidden)
    calls.clear()
    checked = audit(client, target, draft)
    assert [c[0] for c in calls] == ["V"]
    assert all(value not in message(calls[0]) for value in forbidden)
    assert handover in message(calls[0])
    if target_side == "left":
        assert returned in message(calls[0])
    assert not checked["quality"]["blocked"]


@pytest.mark.parametrize("category", ["character_cards", "generation_settings", "open_events"])
def test_s03_mutating_excluded_unique_hint_does_not_change_visible_w_v_l_u(client, db_session, monkeypatch, category):
    set_on(monkeypatch)
    p = make_project(client, "两件旧物")
    first = "浦舟把竹丝风铃交给兄长保管。"
    second = "明雅把赤铜铃交给姑母保管。"
    root = chapter(client, p, None, 0, first)
    second_id = chapter(client, p, root, 1, second)
    current = second_id
    for i in range(2, 8):
        current = chapter(client, p, current, i, "栈台铺着洗净的白布。")
    target = chapter(client, p, current, 8, "")
    assert client.post(f"/api/v1/nodes/{target}/select").status_code == 200
    draft = "青岚从旧站台走过。"
    instruction = "青岚从旧站台走过，听到远处的风声。"
    calls = capture(monkeypatch, draft)
    markers = ["银珊瑚代号", "青玉石代号"]
    if category == "character_cards":
        cards = [SettingItem(project_id=p, type="character", name=name,
                             description=desc, traits_json=json.dumps({"aliases": aliases}, ensure_ascii=False))
                 for name, desc, aliases in [("浦舟", markers[0], ["青岚"]), ("明雅", "待确认人物", [])]]
        db_session.add_all(cards)
        db_session.commit()
        card_ids = [row.id for row in cards]
    elif category == "open_events":
        from app.models import Project
        project, planted = db_session.get(Project, p), db_session.get(Node, root)
        event, _ = ledger.write_event(db_session, project, planted,
                                      {"kind": "foreshadow", "state": "planted", "description": markers[0],
                                       "keywords": ["浦舟", "竹丝风铃", "青岚"]}, source="author")
        event_id = event.id
        db_session.commit()
    snapshots = []
    for i, marker in enumerate(markers):
        if i and category == "character_cards":
            a, b = (db_session.get(SettingItem, uid) for uid in card_ids)
            a.traits_json = json.dumps({"aliases": []})
            b.traits_json = json.dumps({"aliases": ["青岚"]}, ensure_ascii=False)
            a.description, b.description = "待确认人物", marker
            db_session.commit()
        elif i and category == "open_events":
            ledger.write_event(db_session, project, planted,
                               {"id": event_id, "kind": "foreshadow", "state": "planted",
                                "description": marker, "keywords": ["明雅", "赤铜铃", "青岚"]},
                               source="author")
            db_session.commit()
        payload = {"author_excludes": [category]}
        if category == "generation_settings":
            hidden = first if i == 0 else second
            payload["settings"] = {"reference_text": marker + hidden}
        calls.clear()
        result = preview(client, target, instruction=instruction, **payload)
        assert [c[0] for c in calls] == ["W", "V"]
        refs = actual_node_refs(result, db_session, calls[0])
        assert all(secret not in message(call) for call in calls for secret in markers)
        assert all(secret not in json.dumps(result["context_manifest"], ensure_ascii=False) for secret in markers)
        assert all(secret not in json.dumps(result["quality"], ensure_ascii=False) for secret in markers)
        assert next(b for b in result["context_manifest"] if b["id"] == category)["dropped"]
        snapshots.append(([(c[0], message(c)) for c in calls], refs))
    assert snapshots[0] == snapshots[1], "a change only in excluded material must not change authorized sources or prompts"
    assert not db_session.get(Node, target).content


@pytest.mark.parametrize("kind", ["unique_alias", "renamed", "shared_alias"])
def test_s06_current_name_and_alias_history_targets_without_guessing(client, db_session, monkeypatch, kind):
    set_on(monkeypatch)
    monkeypatch.setattr(get_settings(), "context_budget_chars", 350)
    p = make_project(client, "归渡")
    first = "陆筝的故乡在芜津村。陆筝答应外婆，此生不再踏进芜津村。"
    second = "邱栗的故乡在柳屿镇。邱栗答应长姐，永远不再踏进柳屿镇。"
    a = chapter(client, p, None, 0, first)
    b = chapter(client, p, a, 1, second)
    current = b
    for i in range(2, 9):
        current = chapter(client, p, current, i, "溪边的行人将雨伞收进藤篮。")
    target = chapter(client, p, current, 9, "")
    cards = [SettingItem(project_id=p, type="character", name=n,
                         description="候车旅人", traits_json=json.dumps({"aliases": aliases}, ensure_ascii=False))
             for n, aliases in [("陆筝", ["青羽"]), ("邱栗", ["青禾"])]]
    db_session.add_all(cards)
    db_session.commit()
    if kind == "renamed":
        cards[0].name = "陆听"
        cards[0].traits_json = json.dumps({"aliases": ["陆筝", "青羽"]}, ensure_ascii=False)
        db_session.commit()
    elif kind == "shared_alias":
        cards[1].traits_json = json.dumps({"aliases": ["青羽"]}, ensure_ascii=False)
        db_session.commit()
    actor = "陆听" if kind == "renamed" else "青羽"
    sentence = f"{actor}踏上返乡的路。"
    assert client.post(f"/api/v1/nodes/{target}/select").status_code == 200
    calls = capture(monkeypatch, sentence)
    result = preview(client, target, instruction=sentence)
    assert [c[0] for c in calls] == ["W", "V"]
    refs = actual_node_refs(result, db_session, calls[0])
    vow = "陆筝答应外婆，此生不再踏进芜津村。"
    another = "邱栗答应长姐，永远不再踏进柳屿镇。"
    print("ALIAS_W_V",kind,[(call[0],vow in message(call),another in message(call),message(call)) for call in calls])
    assert all(another not in message(call) for call in calls)
    assert all((vow in message(call)) == (kind != "shared_alias") for call in calls)
    assert not result["quality"]["blocked"] and not result["quality"]["rewrite_rounds"]
    if kind != "shared_alias":
        assert a in {ref[0] for ref in refs}
    else:
        assert a not in {ref[0] for ref in refs} and b not in {ref[0] for ref in refs}

@pytest.mark.parametrize("fixed", [True, False])
def test_f02_same_fixed_recent_ledger_summary_original_delivered_once(client, db_session, monkeypatch, fixed):
    from app.models import Project
    from app.services import summaries
    set_on(monkeypatch)
    monkeypatch.setattr(get_settings(), "context_budget_chars", 20000)
    pid = make_project(client, "白檀旧笛")
    text = "秦禾把白檀雕花笛交给兄长保管。"
    root = chapter(client, pid, None, 0, text)
    target = chapter(client, pid, root, 1, "")
    node, project = db_session.get(Node, root), db_session.get(Project, pid)
    fact, *_ = ledger.write_fact(db_session, project, node,
                                 {"subject_type": "prop", "subject_name": "白檀雕花笛",
                                  "predicate": "保管", "value": "交由兄长暂时保管",
                                  "evidence": text, "evidence_start": 0, "evidence_end": len(text)},
                                 source="author")
    summaries.store(db_session, project, node, summary=text, revision_id=None)
    db_session.commit()
    assert client.post(f"/api/v1/nodes/{target}/select").status_code == 200
    calls = capture(monkeypatch, "秦禾拿起白檀雕花笛。")
    # Public HTTP uses an explicit required-literal command, not the
    # Agent-only author_pins field. The author's literal instruction itself
    # is not a second historical record.
    intent = ("必须逐字引用前文原话「"+text+"」。" if fixed else "")+"秦禾拿起白檀雕花笛。"
    result = preview(client, target, instruction=intent)
    assert [c[0] for c in calls] == ["W", "V"]
    history = message(calls[0]).partition("附加指令：")[0]
    print("F02_DUPLICATE_W",fixed,history.count(text),json.dumps(result["context_manifest"],ensure_ascii=False))
    assert history.count(text) == 1
    assert intent in calls[0][2]
    refs = actual_node_refs(result, db_session, calls[0])
    assert [r for r in refs if r[0] == root] == [(root, 0, len(text), "required_originals" if fixed else "adjacent_chapters")]
    rows = [r for block in result["context_manifest"] if not block["dropped"]
            for r in block.get("source_refs", [])]
    assert any(r.get("id") == fact.id for r in rows)
    assert not any(r.get("source_kind") == "summary" and r.get("node_id") == root for r in rows)

@pytest.mark.parametrize("case,instruction", [
    ("generic_meeting", "有访客与邻人见面，寒暄后继续买花。"),
    ("same_name_other_party", "魏南与高青久别重逢。"),
    ("ordinary_daily", "她把野花装进藤篮，去附近买水。"),
])
def test_r04_actual_writer_does_not_invent_old_rift_for_unrelated_meeting(client, db_session, monkeypatch, case, instruction):
    set_on(monkeypatch)
    monkeypatch.setattr(get_settings(), "context_budget_chars", 350)
    pid = make_project(client, "山坡花信")
    old = "魏南与袁丹因背叛而决裂。"
    root = chapter(client, pid, None, 0, old)
    current = root
    for i in range(1, 8):
        current = chapter(client, pid, current, i, "街边摆着竹制的浅筐。")
    target = chapter(client, pid, current, 8, "")
    assert client.post(f"/api/v1/nodes/{target}/select").status_code == 200
    calls = capture(monkeypatch, instruction)
    result = preview(client, target, instruction=instruction)
    assert [c[0] for c in calls] == ["W", "V"]
    print("R04_NEGATIVE", case, [(c[0], old in message(c)) for c in calls])
    assert all(old not in message(c) for c in calls)
    assert not result["quality"]["blocked"] and not result["quality"]["rewrite_rounds"]
    notes = result["quality"].get("notes", [])
    assert not any("决裂" in note or "背叛" in note for note in notes)
