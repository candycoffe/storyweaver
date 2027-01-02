"""辅助建卡：台账推导候选与批量落库（设计见 docs/辅助建卡设计方案.md）。"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.models import CharacterRelation, NarrativeEvent, NarrativeFact, SettingItem
from app.services.setting_derive import normalize_name

PROJECTS_URL = "/api/v1/projects"


def _project(client: TestClient) -> str:
    response = client.post(PROJECTS_URL, json={"title": "辅助建卡测试"})
    assert response.status_code == 201, response.text
    return response.json()["id"]


def _fact(
    session: Session,
    project_id: str,
    *,
    name: str,
    subject_type: str = "character",
    predicate: str = "身份",
    value: str = "测试",
    node_id: str | None = None,
) -> None:
    session.add(
        NarrativeFact(
            project_id=project_id,
            subject_type=subject_type,
            subject_name=name,
            predicate=predicate,
            value=value,
            source="author",
            valid_from_node=node_id,
        )
    )


def _relation(session: Session, project_id: str, a: str, b: str) -> None:
    session.add(
        CharacterRelation(
            project_id=project_id,
            a_name=a,
            b_name=b,
            surface="朋友",
            status="active",
        )
    )


def _event(session: Session, project_id: str, related: list[str]) -> None:
    session.add(
        NarrativeEvent(
            project_id=project_id,
            kind="foreshadow",
            description="旧怀表",
            related_json=__import__("json").dumps(related, ensure_ascii=False),
            state="planted",
        )
    )


def _derive(client: TestClient, project_id: str) -> dict:
    response = client.get(f"{PROJECTS_URL}/{project_id}/setting-items:derive")
    assert response.status_code == 200, response.text
    return response.json()


def _by_key(payload: dict) -> dict[str, dict]:
    return {item["key"]: item for item in payload["items"]}


def test_normalize_name_rules() -> None:
    """T1 / T2 / T5 的归一化前置条件。"""
    assert normalize_name("林　默") == "林默"  # 全角空格 U+3000
    assert normalize_name("林 默") == "林默"
    assert normalize_name("林默先生") == "林默"
    assert normalize_name("王先生") == "王先生"  # 长度不足，不剥
    assert normalize_name("ＡＢ") == normalize_name("AB")
    assert normalize_name("阿·里") == "阿里"
    assert normalize_name("李医生") == "李医生"  # 不剥身份词


def test_aggregate_and_dedup(client: TestClient, db_session: Session) -> None:
    project_id = _project(client)
    # T1：全角空格与普通写法归入同一候选
    _fact(db_session, project_id, name="林默", value="旧书店店主")
    _fact(db_session, project_id, name="林　默", value="左眉有旧疤")
    _fact(db_session, project_id, name="林默", predicate="持有", value="父亲的怀表")
    _relation(db_session, project_id, "林默", "老周头")
    _event(db_session, project_id, ["林默", "旧书店"])
    _fact(db_session, project_id, name="旧书店", subject_type="scene")
    # T8：world 不进候选，但计数
    _fact(db_session, project_id, name="架空王朝", subject_type="world")
    db_session.commit()

    payload = _derive(client, project_id)
    items = _by_key(payload)

    assert "林默" in items, items.keys()
    linmo = items["林默"]
    assert set(linmo["variants"]) == {"林默", "林　默"}
    assert linmo["sources"]["facts"] == 3
    assert linmo["sources"]["relations"] == 1
    assert linmo["sources"]["events"] == 1
    # 3*3 + 1*2 + 1 = 12
    assert linmo["score"] == 12
    assert linmo["tier"] == "hot"
    assert linmo["suggested_type"] == "character"
    assert linmo["default_checked"] is True

    # world 被剔除，但必须计数——静默丢弃会让人以为没找到
    assert payload["stats"]["world_skipped"] == 1
    assert all(item["suggested_type"] != "world" for item in payload["items"])


def test_existing_marks_not_default_checked(
    client: TestClient, db_session: Session
) -> None:
    """T3 + T12：名字命中与别名命中都不默认勾选。"""
    project_id = _project(client)
    created = client.post(
        f"{PROJECTS_URL}/{project_id}/setting-items",
        json={"type": "character", "name": "林默"},
    ).json()
    # 别名卡
    client.post(
        f"{PROJECTS_URL}/{project_id}/setting-items",
        json={"type": "character", "name": "老周头", "traits": {"aliases": ["周师傅"]}},
    )
    _fact(db_session, project_id, name="林默先生")  # 敬称归一后命中「林默」
    _fact(db_session, project_id, name="周师傅")
    db_session.commit()

    items = _by_key(_derive(client, project_id))

    assert items["林默"]["existing"]["item_id"] == created["id"]
    assert items["林默"]["existing"]["matched_by"] == "name"
    assert items["林默"]["default_checked"] is False

    # 别名匹配：「周师傅」被归到「老周头」的别名索引
    hit = items["周师傅"]["existing"]
    assert hit is not None
    assert hit["matched_by"] == "alias"
    assert items["周师傅"]["default_checked"] is False


def test_substring_conflict_does_not_change_default(
    client: TestClient, db_session: Session
) -> None:
    """包含关系只提示、不合并、不压低 default_checked。"""
    project_id = _project(client)
    _fact(db_session, project_id, name="老周头")
    _fact(db_session, project_id, name="老周")
    db_session.commit()

    items = _by_key(_derive(client, project_id))

    assert items["老周头"]["conflicts"]
    assert items["老周"]["conflicts"]
    # 两者都按分数决定是否默认勾选，冲突不参与
    assert items["老周头"]["score"] == items["老周"]["score"] == 3
    assert items["老周头"]["default_checked"] is True


def test_single_char_name_not_in_conflicts(
    client: TestClient, db_session: Session
) -> None:
    """T5：单字名不参与包含关系判定。"""
    project_id = _project(client)
    _fact(db_session, project_id, name="王")
    _fact(db_session, project_id, name="王大力")
    db_session.commit()

    items = _by_key(_derive(client, project_id))
    assert items["王"]["conflicts"] == []


def test_identity_words_not_stripped(
    client: TestClient, db_session: Session
) -> None:
    """T4：「李医生」与「李警官」互不冲突、互不判重。"""
    project_id = _project(client)
    _fact(db_session, project_id, name="李医生")
    _fact(db_session, project_id, name="李警官")
    db_session.commit()

    items = _by_key(_derive(client, project_id))
    assert "李医生" in items and "李警官" in items
    assert items["李医生"]["existing"] is None
    assert items["李警官"]["existing"] is None
    assert items["李医生"]["conflicts"] == []


def test_type_conflict_falls_back_to_character(
    client: TestClient, db_session: Session
) -> None:
    """T6：同名在 character / scene 各有 2 条事实 → 标记并列，取 character。"""
    project_id = _project(client)
    for _ in range(2):
        _fact(db_session, project_id, name="旧书店", subject_type="character")
        _fact(db_session, project_id, name="旧书店", subject_type="scene")
    db_session.commit()

    items = _by_key(_derive(client, project_id))
    assert items["旧书店"]["type_conflict"] is True
    assert items["旧书店"]["suggested_type"] == "character"


def test_event_only_entity_has_no_type(
    client: TestClient, db_session: Session
) -> None:
    """T7：只在事件 related 里出现 → 类型未知，默认不勾。"""
    project_id = _project(client)
    _event(db_session, project_id, ["铜铃"])
    db_session.commit()

    payload = _derive(client, project_id)
    items = _by_key(payload)
    assert items["铜铃"]["suggested_type"] is None
    assert items["铜铃"]["default_checked"] is False
    assert payload["stats"]["type_unknown"] == 1


def test_empty_ledger(client: TestClient) -> None:
    project_id = _project(client)
    payload = _derive(client, project_id)
    assert payload["items"] == []
    assert payload["stats"]["total_entities"] == 0


def test_derive_is_stable(client: TestClient, db_session: Session) -> None:
    """同一份台账推导两次，顺序与内容完全一致。"""
    project_id = _project(client)
    for name in ("甲", "乙", "丙", "丁"):
        _fact(db_session, project_id, name=name)
    db_session.commit()

    assert _derive(client, project_id) == _derive(client, project_id)


def test_bulk_create_only_writes_type_and_name(
    client: TestClient, db_session: Session
) -> None:
    """T14：落库只写 type + name，其余字段为 NULL。"""
    project_id = _project(client)

    response = client.post(
        f"{PROJECTS_URL}/{project_id}/setting-items:bulk",
        json={
            "items": [
                {"type": "character", "name": "林默"},
                {"type": "scene", "name": "旧书店"},
            ]
        },
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert len(body["created"]) == 2
    assert body["skipped"] == []

    rows = db_session.query(SettingItem).filter_by(project_id=project_id).all()
    assert len(rows) == 2
    for row in rows:
        assert row.description is None
        assert row.appearance is None
        assert row.role is None
        assert row.lock_words_json in (None, "[]")


def test_bulk_is_idempotent(client: TestClient) -> None:
    """T10：同一 payload 连发两次，第二次全部 skip。"""
    project_id = _project(client)
    payload = {"items": [{"type": "character", "name": "林默"}]}

    first = client.post(
        f"{PROJECTS_URL}/{project_id}/setting-items:bulk", json=payload
    )
    assert first.status_code == 200
    assert len(first.json()["created"]) == 1

    second = client.post(
        f"{PROJECTS_URL}/{project_id}/setting-items:bulk", json=payload
    )
    assert second.status_code == 200
    assert second.json()["created"] == []
    assert second.json()["skipped"] == [
        {"name": "林默", "reason": "DUPLICATE_EXISTING"}
    ]


def test_bulk_dedup_within_request(client: TestClient) -> None:
    """T11：请求内「林默」与「林　默」只建 1 张。"""
    project_id = _project(client)
    response = client.post(
        f"{PROJECTS_URL}/{project_id}/setting-items:bulk",
        json={
            "items": [
                {"type": "character", "name": "林默"},
                {"type": "character", "name": "林　默"},
            ]
        },
    )
    assert response.status_code == 200
    body = response.json()
    assert len(body["created"]) == 1
    assert body["skipped"] == [{"name": "林　默", "reason": "DUPLICATE_IN_REQUEST"}]


@pytest.mark.parametrize(
    "payload",
    [
        # T9：extra="forbid"
        {"items": [{"type": "character", "name": "林默", "lock_words": []}]},
        # 空数组
        {"items": []},
        # 空白名
        {"items": [{"type": "character", "name": "   "}]},
        # world 不在 SettingType 里
        {"items": [{"type": "world", "name": "架空王朝"}]},
    ],
)
def test_bulk_rejects_invalid_payload(client: TestClient, payload: dict) -> None:
    project_id = _project(client)
    response = client.post(
        f"{PROJECTS_URL}/{project_id}/setting-items:bulk", json=payload
    )
    assert response.status_code == 422, response.text


def test_bulk_rejects_over_100_items(client: TestClient) -> None:
    """T13：超过 100 项直接 422。"""
    project_id = _project(client)
    payload = {
        "items": [{"type": "character", "name": f"角色{index}"} for index in range(101)]
    }
    response = client.post(
        f"{PROJECTS_URL}/{project_id}/setting-items:bulk", json=payload
    )
    assert response.status_code == 422, response.text


def test_derive_rejects_unknown_project(client: TestClient) -> None:
    response = client.get(f"{PROJECTS_URL}/not-a-project/setting-items:derive")
    assert response.status_code == 404, response.text


def test_new_item_has_empty_fields(client: TestClient) -> None:
    """新建的空壳卡在列表里应显示为未填状态。"""
    project_id = _project(client)
    client.post(
        f"{PROJECTS_URL}/{project_id}/setting-items:bulk",
        json={"items": [{"type": "prop", "name": "铜铃"}]},
    )
    listed = client.get(f"{PROJECTS_URL}/{project_id}/setting-items").json()
    item = listed["items"][0]
    assert item["name"] == "铜铃"
    assert item["type"] == "prop"
    assert item["description"] is None
    assert item["lock_words"] == []
    assert item["reference_images"] == []

def test_derive_active_path_excludes_entities_from_other_branches(client, db_session):
    from app.models import Node
    project_id = _project(client)
    root = Node(project_id=project_id, title="起", summary="开篇")
    db_session.add(root)
    db_session.flush()
    branch = Node(project_id=project_id, title="岔路", summary="别的剧本", parent_id=root.id)
    db_session.add(branch)
    db_session.flush()
    _fact(db_session, project_id, name="主线角色", node_id=root.id)
    _fact(db_session, project_id, name="岔路角色", node_id=branch.id)
    db_session.commit()
    scoped = client.get(f"{PROJECTS_URL}/{project_id}/setting-items:derive?active_path_only=true")
    assert scoped.status_code == 200, scoped.text
    assert {item["name"] for item in scoped.json()["items"]} == {"主线角色"}
    assert {item["name"] for item in _derive(client, project_id)["items"]} == {"主线角色", "岔路角色"}


def test_derive_sees_unflushed_node_title(client, session_factory):
    """未提交的节点标题改动必须按 identity map 可见（node_rows 回退 ORM）。"""
    from app.models import Node, Project
    from app.services.setting_derive import derive_candidates

    project_id = _project(client)
    created = client.post(
        f"{PROJECTS_URL}/{project_id}/nodes",
        json={"title": "第一章", "summary": "摘要", "core": "推进", "content": "正文"},
    )
    assert created.status_code == 201, created.text
    node_id = created.json()["id"]
    with session_factory() as session:
        _fact(session, project_id, name="林默", node_id=node_id)
        session.commit()
    with session_factory() as session:
        project = session.get(Project, project_id)
        node = session.get(Node, node_id)
        assert project is not None and node is not None
        node.title = "未提交的标题"
        items, _ = derive_candidates(session, project)
        candidate = next(item for item in items if item.name == "林默")
        assert candidate.sources.first_node_title == "未提交的标题"
