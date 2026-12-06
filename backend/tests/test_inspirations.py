"""灵感花园（方案 §3.2）：灵感卡、随机组合与 AI 前提候选。

四条验收对应这里：

1. **可跳过 AI**——保存灵感卡不碰模型；
2. **中断后灵感仍保存**——新建即落库，刷新还在；
3. **从任一候选进入现有预览/应用流程**——前提候选只返回，不写卡、不写故事事实；
4. **能看出原始点子和 AI 改写的差异**——原文在卡上，候选另开一份，互不覆盖。
"""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.services import inspirations
from app.services.project_archive import PROJECT_TABLES

PROJECTS_URL = "/api/v1/projects"


def _project(client: TestClient, title: str = "灵感花园") -> str:
    response = client.post(PROJECTS_URL, json={"title": title})
    assert response.status_code == 201, response.text
    return response.json()["id"]


def _card(client: TestClient, project_id: str, content: str, **payload) -> dict:
    body = {"content": content, **payload}
    response = client.post(PROJECTS_URL + "/" + project_id + "/inspirations", json=body)
    assert response.status_code == 201, response.text
    return response.json()


def _list(client: TestClient, project_id: str, **params) -> dict:
    response = client.get(
        PROJECTS_URL + "/" + project_id + "/inspirations", params=params
    )
    assert response.status_code == 200, response.text
    return response.json()


def test_create_and_list_cards(client: TestClient) -> None:
    """新建即落库：`GET` 立刻读得到，来源固定 human。"""
    project_id = _project(client)
    created = _card(client, project_id, "修表匠发现父亲的表慢了七分钟", note="深夜想到的")
    assert created["source"] == "human"
    assert created["status"] == "active"
    assert created["note"] == "深夜想到的"
    assert created["derived_from"] == []

    listing = _list(client, project_id)
    assert listing["total"] == 1
    assert listing["items"][0]["content"] == "修表匠发现父亲的表慢了七分钟"


def test_blank_content_is_rejected(client: TestClient) -> None:
    project_id = _project(client)
    response = client.post(
        PROJECTS_URL + "/" + project_id + "/inspirations", json={"content": "   "}
    )
    assert response.status_code == 422, response.text


def test_archive_hides_from_list_but_keeps_data(client: TestClient) -> None:
    """归档 ≠ 删除：默认列表看不到，但数据还在，能恢复。"""
    project_id = _project(client)
    card = _card(client, project_id, "雨夜的钟楼")

    archived = client.patch(
        PROJECTS_URL + "/" + project_id + "/inspirations/" + card["id"],
        json={"status": "archived"},
    )
    assert archived.status_code == 200, archived.text
    assert _list(client, project_id)["total"] == 0
    assert _list(client, project_id)["archived"] == 1

    with_archived = _list(client, project_id, include_archived=True)
    assert with_archived["total"] == 1
    assert with_archived["items"][0]["content"] == "雨夜的钟楼"

    restored = client.patch(
        PROJECTS_URL + "/" + project_id + "/inspirations/" + card["id"],
        json={"status": "active"},
    )
    assert restored.status_code == 200, restored.text
    assert _list(client, project_id)["total"] == 1


def test_card_from_other_project_is_not_found(client: TestClient) -> None:
    first = _project(client, "甲")
    second = _project(client, "乙")
    card = _card(client, first, "甲的点子")

    response = client.patch(
        PROJECTS_URL + "/" + second + "/inspirations/" + card["id"],
        json={"content": "越权"},
    )
    assert response.status_code == 404, response.text
    assert response.json()["error"]["code"] == "INSPIRATION_NOT_FOUND"


def test_batch_create_saves_all_answers_at_once(client: TestClient) -> None:
    """向导一轮的答案一次落库：不是 5 个请求，也不是部分成功。"""
    project_id = _project(client)
    response = client.post(
        PROJECTS_URL + "/" + project_id + "/inspirations:batch",
        json={
            "items": [
                {"content": "主角是修表匠", "note": "来自问题：主角是谁"},
                {"content": "他想要找回父亲的手艺"},
                {"content": "钟楼停摆那晚发生了事", "kind": "what_if"},
            ]
        },
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["total"] == 3
    assert all(item["source"] == "human" for item in body["items"])
    contents = {item["content"] for item in body["items"]}
    assert "主角是修表匠" in contents
    # 一次请求就写完了：列表口径与批量接口一致
    assert _list(client, project_id)["total"] == 3


def test_batch_create_rejects_empty_list(client: TestClient) -> None:
    project_id = _project(client)
    response = client.post(
        PROJECTS_URL + "/" + project_id + "/inspirations:batch",
        json={"items": []},
    )
    assert response.status_code == 422, response.text


def test_batch_create_is_atomic_on_invalid_item(client: TestClient) -> None:
    """有一条空白就整批不落库——否则作者的问答会缺一块且看不出来。"""
    project_id = _project(client)
    response = client.post(
        PROJECTS_URL + "/" + project_id + "/inspirations:batch",
        json={
            "items": [
                {"content": "好的回答"},
                {"content": "   "},
            ]
        },
    )
    assert response.status_code == 422, response.text
    assert _list(client, project_id)["total"] == 0

def test_combo_needs_two_cards(client: TestClient) -> None:
    """一张卡组不起来：直接告诉作者，而不是返回一句无意义的话。"""
    project_id = _project(client)
    _card(client, project_id, "只有一个点子")

    response = client.post(PROJECTS_URL + "/" + project_id + "/inspirations:combo")
    assert response.status_code == 422, response.text
    assert response.json()["error"]["code"] == "INSPIRATION_TOO_FEW"


def test_combo_is_deterministic_with_seed_and_writes_nothing(client: TestClient) -> None:
    """组合只返回文本，不落库；同一个 seed 结果一致。"""
    project_id = _project(client)
    _card(client, project_id, "旧书店")
    _card(client, project_id, "停在午夜的钟")
    _card(client, project_id, "守夜人")

    first = client.post(
        PROJECTS_URL + "/" + project_id + "/inspirations:combo", params={"seed": 7}
    )
    second = client.post(
        PROJECTS_URL + "/" + project_id + "/inspirations:combo", params={"seed": 7}
    )
    assert first.status_code == 200, first.text
    assert first.json()["content"] == second.json()["content"]
    assert "会怎样" in first.json()["content"]
    assert len(first.json()["derived_from"]) == 2
    # 组合不写库：还是那三张卡。
    assert _list(client, project_id)["total"] == 3


def test_premises_generation_writes_nothing(client: TestClient) -> None:
    """AI 只给候选：卡数量不变，项目的一句话故事也不变。"""
    project = client.post(
        PROJECTS_URL, json={"title": "前提", "inspiration": "原来的灵感"}
    ).json()
    project_id = project["id"]
    _card(client, project_id, "修表匠")
    _card(client, project_id, "停在午夜的钟")

    response = client.post(
        PROJECTS_URL + "/" + project_id + "/inspirations:premises", json={}
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert len(body["items"]) == 3, body
    assert body["items"][0]["premise"]
    assert body["items"][0]["goal"]

    assert _list(client, project_id)["total"] == 2
    refreshed = client.get(PROJECTS_URL + "/" + project_id).json()
    assert refreshed["inspiration"] == "原来的灵感"


def test_premises_replace_returns_single_new_option(client: TestClient) -> None:
    """局部重生成：传 avoid 就只要 1 条，且不写库。"""
    project_id = _project(client)
    _card(client, project_id, "修表匠")
    _card(client, project_id, "停在午夜的钟")

    response = client.post(
        PROJECTS_URL + "/" + project_id + "/inspirations:premises",
        json={"avoid": ["假前提 1：旧的这一条"]},
    )
    assert response.status_code == 200, response.text
    items = response.json()["items"]
    assert len(items) == 1, items
    assert "替换" in items[0]["premise"], items[0]["premise"]
    assert _list(client, project_id)["total"] == 2


def test_premises_without_avoid_returns_full_batch(client: TestClient) -> None:
    """不传 avoid 时仍是整批：两条路径不能混。"""
    project_id = _project(client)
    _card(client, project_id, "修表匠")
    response = client.post(
        PROJECTS_URL + "/" + project_id + "/inspirations:premises", json={}
    )
    assert response.status_code == 200, response.text
    assert len(response.json()["items"]) == 3

def test_premises_without_cards_is_rejected(client: TestClient) -> None:
    project_id = _project(client)
    response = client.post(
        PROJECTS_URL + "/" + project_id + "/inspirations:premises", json={}
    )
    assert response.status_code == 422, response.text
    assert response.json()["error"]["code"] == "INSPIRATION_EMPTY"


def test_premise_draft_returns_six_fields_without_writing(client: TestClient) -> None:
    """选中的前提 → 六字段草稿；只返回，不写库。"""
    project = client.post(
        PROJECTS_URL, json={"title": "前提草稿", "inspiration": "原来的灵感"}
    ).json()
    project_id = project["id"]
    _card(client, project_id, "修表匠")
    _card(client, project_id, "停在午夜的钟")

    response = client.post(
        PROJECTS_URL + "/" + project_id + "/inspirations:premise:draft",
        json={"premise": "守住旧书店", "goal": "保住店", "obstacle": "旧事", "cost": "认账"},
    )
    assert response.status_code == 200, response.text
    draft = response.json()["draft"]
    assert set(draft) == {
        "logline",
        "characters",
        "world",
        "tone",
        "rules",
        "ending_direction",
    }, draft
    assert draft["logline"]

    # 草稿不落库：故事事实与灵感卡都没变
    refreshed = client.get(PROJECTS_URL + "/" + project_id).json()
    assert refreshed["story_bible"] in ({}, None) or not refreshed["story_bible"]
    assert refreshed["inspiration"] == "原来的灵感"
    assert _list(client, project_id)["total"] == 2


def test_premise_draft_requires_premise_text(client: TestClient) -> None:
    project_id = _project(client)
    response = client.post(
        PROJECTS_URL + "/" + project_id + "/inspirations:premise:draft",
        json={"premise": "   "},
    )
    assert response.status_code == 422, response.text


def test_normalize_premises_keeps_warnings() -> None:
    """不合格候选要留痕迹，不能静默吞掉。"""
    items, warnings = inspirations.normalize_premises(
        {
            "premises": [
                {"premise": "好的", "goal": "想要", "obstacle": "挡住", "cost": "代价"},
                {"premise": "   "},
                "不是对象",
            ]
        }
    )
    assert len(items) == 1
    assert len(warnings) == 2, warnings


def test_normalize_premises_without_list_is_reported() -> None:
    items, warnings = inspirations.normalize_premises({"nothing": True})
    assert items == []
    assert warnings == ["模型没有返回前提列表"]


def test_inspiration_cards_are_in_frozen_table_list() -> None:
    """新表必须登记进备份的冻结表清单。"""
    assert "inspiration_cards" in PROJECT_TABLES

def test_init_db_creates_inspiration_cards_on_legacy_database(tmp_path) -> None:
    """灵感卡表也靠 create_all：drop 掉再跑 init_db，表要自己回来。"""
    from sqlalchemy import inspect

    from app.db import create_engine_for, init_db

    url = f"sqlite:///{(tmp_path / 'legacy-insp.db').as_posix()}"
    engine = create_engine_for(url)
    try:
        init_db(engine)
        assert "inspiration_cards" in set(inspect(engine).get_table_names())

        with engine.begin() as connection:
            connection.exec_driver_sql("DROP TABLE inspiration_cards")
        assert "inspiration_cards" not in set(inspect(engine).get_table_names())

        init_db(engine)
        assert "inspiration_cards" in set(inspect(engine).get_table_names())
    finally:
        engine.dispose()

