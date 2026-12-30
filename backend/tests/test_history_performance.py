"""Real historical selection, with visible sources and no private fixtures."""
import pytest

from app.llm import continuation_checks as checks
from test_completeness_history_lookup import past
from test_completeness_pipeline import capture, set_on
from test_remediation_selection import chain


@pytest.mark.parametrize("query,expected", [
    ("黎澜并没有拿出青瓷瓶。", False),
    ("黎澜说：“我没拿出青瓷瓶。”", False),
    ("有人念道：“后来呢？黎澜拿出青瓷瓶。”", False),
    ("黎澜未曾把青瓷瓶拿出。", False),
    ("黎澜拿出另一个青瓷瓶。", False),
    ("黎澜取出新买的一只青瓷瓶。", False),
    ("薛舟捧着青瓷瓶。", False),
    ("黎澜拿出青瓷瓶。", True),
    ("黎澜说完，拿出青瓷瓶。", True),
    ("黎澜没有拿回青瓷瓶，却拿出青瓷瓶。", True),
    ("黎澜没有拿出铜哨。黎澜拿出青瓷瓶。", True),
    ("黎澜说：“还没找到。”黎澜取出青瓷瓶。", True),
])
def test_write_time_active_object_binding(query, expected):
    history = past(["黎澜把青瓷瓶交给卓宁保管。"])
    assert any(g.kind == "object" for g in history.select(query).groups) is expected


@pytest.mark.parametrize("denial", [True, False])
def test_http_does_not_promote_denied_use(client, db_session, monkeypatch, denial):
    set_on(monkeypatch)
    original = "唐宁把白玉梳交给杜月保管。"
    draft = "唐宁并未取出白玉梳。" if denial else "唐宁取出白玉梳。"
    _, nodes = chain(db_session, [original] + ["雾气笼罩着岸边。"] * 8, draft)
    calls = capture(monkeypatch, draft)
    res = client.post(f"/api/v1/nodes/{nodes[-1].id}/content:generate", json={"preview": True})
    assert res.status_code == 200
    data = res.json()
    active = [r for block in data["context_manifest"] if not block["dropped"]
              for r in block["source_refs"] if r.get("reason") == "history_evidence"]
    assert bool(active) is not denial
    assert [c[0] for c in calls] == ["W", "V"]
    assert (original in calls[1][2]) is not denial
    assert any("取回" in note for note in data["quality"]["notes"]) is not denial


def test_unrequested_knowledge_not_materialised(monkeypatch):
    original = checks.Fragment
    built = []
    def count(*args, **kwargs):
        built.append(1)
        return original(*args, **kwargs)
    monkeypatch.setattr(checks, "Fragment", count)
    history = past([f"程榕知道邮袋里面有存折。第{i}次下雨。" for i in range(50)])
    assert not history.select("纸船搁浅。").groups
    assert not built
    found = history.select("程榕打算告诉同伴邮袋里有存折的消息。")
    assert any(g.kind == "knowledge" for g in found.groups)
    assert found == history.select("程榕打算告诉同伴邮袋里有存折的消息。")



@pytest.mark.parametrize("held,used", [
    ("银柄折扇", "银柄短刀"), ("澄江图册", "澄江地图"), ("蓝色笔记本", "蓝色文件夹"),
    ("漆木匣", "漆木匣子的钥匙"), ("云纹金簪", "云纹银簪"), ("刻着鲤鱼的铜锁", "刻着鲤鱼的铁锁"),
    ("灯笼", "灯笼的照片"), ("望远镜", "望远镜盒"), ("罗盘", "罗盘的仿制模型"),
    ("黑钢钥匙", "黑钢钥匙扣"), ("檀木扇", "檀木扇后面的信"), ("青瓷杯", "青瓷碗"),
])
def test_shared_description_does_not_identify_an_item(held, used):
    history = past([f"吕行把{held}交给海叔保管。"])
    assert not history.select(f"吕行取出{used}。").groups
    assert history.select(f"吕行取出{held}后转身离开。").groups


@pytest.mark.parametrize("query", [
    "刘明拿出钢笔。", "刘明从口袋取出钢笔。", "刘明拿出自己的钢笔。",
    "周景荣拿出钢笔。", "周景看见李由拿出钢笔。", "杨周景拿出钢笔。",
])
def test_title_and_instruction_cannot_change_actor(client, db_session, monkeypatch, query):
    set_on(monkeypatch)
    original = "周景把钢笔交给朋友保管。"
    _, path = chain(db_session, [original] + ["行人穿过树影。"] * 9, query)
    calls = capture(monkeypatch, query)
    res = client.post(f"/api/v1/nodes/{path[-1].id}/content:generate",
                      json={"preview": True, "instruction": "按本章安排续写。"})
    assert res.status_code == 200
    assert not any(r.get("reason") == "history_evidence"
                   for block in res.json()["context_manifest"] if not block["dropped"]
                   for r in block["source_refs"])
    assert [c[0] for c in calls] == ["W", "V"]
    assert original not in calls[1][2]


def test_promised_transfer_is_a_promise_only():
    history = past(["周景答应把钢笔交给朋友保管。"])
    groups = history.select("周景拿出钢笔。").groups
    assert [group.kind for group in groups] == ["promise"]
    assert not groups[0].needs_review


@pytest.mark.parametrize("verb", [
    "手中握着", "手里拿着", "随手掏出", "默默拿起", "手心握着", "紧紧握住",
    "小心拿出", "悄悄拿出", "一手拿着", "手持", "拿出那面",
])
def test_actor_is_not_extended_by_a_manner_or_location(verb):
    history = past(["尉迟把琉璃镜交给庄叔保管。"])
    assert history.select("尉迟"+verb+"琉璃镜。").groups
    assert not history.select("尉迟远"+verb+"琉璃镜。").groups


@pytest.mark.parametrize("verb", ["取消了", "收回了", "撤销了", "撤回了", "并未取消", "听说有人取消了", "打算撤回"])
def test_explicit_promise_update(verb):
    history = past(["教师承诺明年重修学堂。", f"众人{verb}教师重修学堂的承诺。"])
    group, = history.select("教师决定重修学堂。").groups
    changed = verb in ("取消了", "收回了", "撤销了", "撤回了")
    assert group.status == ("changed" if changed else "historical")
    assert len(group.fragments) == (2 if changed else 1)


@pytest.mark.parametrize("subject", ["周易只听说过", "周易从未听见", "周易没有听见", "周易不曾获悉",
                                    "听说周易知道", "周易可能听说过", "赵飞只听说过", "周易梦见自己听说"])
def test_identified_knowledge_boundary(subject):
    history = past([subject + "村长回乡的消息。"])
    groups = history.select("周易向邻居解释村长回乡的经过。").groups
    expected = subject in ("周易只听说过", "周易从未听见", "周易没有听见", "周易不曾获悉")
    assert [g.kind for g in groups] == (["knowledge"] if expected else [])
