"""W3：分镜生成、编辑、排序、拆分合并、旁白与提示词。"""

from __future__ import annotations

from typing import Any

from fastapi.testclient import TestClient

PROJECTS_URL = "/api/v1/projects"
SHOTS_URL = "/api/v1/shots"


def _project_with_root(client: TestClient) -> tuple[str, str]:
    project = client.post(PROJECTS_URL, json={"title": "分镜测试"}).json()
    node = client.post(
        f"{PROJECTS_URL}/{project['id']}/nodes",
        json={
            "title": "01 雨夜",
            "summary": "林默准备关店",
            "core": "建立世界",
            "parent_id": None,
        },
    ).json()
    return project["id"], node["id"]


def _manual_shot(client: TestClient, project_id: str, **payload: Any) -> dict[str, Any]:
    body = {"narration": "旁白", "visual_description": "画面"}
    body.update(payload)
    response = client.post(f"{PROJECTS_URL}/{project_id}/shots", json=body)
    assert response.status_code == 201, response.text
    return response.json()


def test_manual_shot_crud_and_reorder(client: TestClient) -> None:
    project_id, node_id = _project_with_root(client)
    first = _manual_shot(client, project_id, node_id=node_id)
    second = _manual_shot(client, project_id, narration="第二镜")

    listed = client.get(f"{PROJECTS_URL}/{project_id}/shots").json()
    assert listed["total"] == 2
    assert [item["order_index"] for item in listed["items"]] == [1, 2]

    patched = client.patch(
        f"{SHOTS_URL}/{first['id']}",
        json={"narration": "改过的旁白", "mode": "handoff"},
    )
    assert patched.status_code == 200, patched.text
    assert patched.json()["narration"] == "改过的旁白"
    assert patched.json()["mode"] == "handoff"

    reordered = client.post(
        f"{PROJECTS_URL}/{project_id}/shots/reorder",
        json={"order": [second["id"], first["id"]]},
    )
    assert reordered.status_code == 200, reordered.text
    assert [item["id"] for item in reordered.json()["items"]] == [
        second["id"],
        first["id"],
    ]

    assert client.delete(f"{SHOTS_URL}/{first['id']}").status_code == 204
    remaining = client.get(f"{PROJECTS_URL}/{project_id}/shots").json()
    assert remaining["total"] == 1
    assert remaining["items"][0]["order_index"] == 1


def test_manual_shot_structured_fields_roundtrip(client: TestClient) -> None:
    """结构化字段（运镜/焦段/节拍/起止状态）必须能建、能改、能读回。"""
    project_id, node_id = _project_with_root(client)
    created = _manual_shot(
        client,
        project_id,
        node_id=node_id,
        shot_type="中近景",
        angle="平视",
        camera_motion="推",
        focal_length="50mm",
        beat="establish",
        scene_no=3,
        start_state="站在柜台后",
        end_state="抬头看门",
    )
    assert created["camera_motion"] == "推"
    assert created["focal_length"] == "50mm"
    assert created["beat"] == "establish"
    assert created["scene_no"] == 3
    assert created["start_state"] == "站在柜台后"
    assert created["end_state"] == "抬头看门"

    patched = client.patch(
        f"{SHOTS_URL}/{created['id']}",
        json={"camera_motion": "拉", "end_state": "转身进内室"},
    )
    assert patched.status_code == 200, patched.text
    body = patched.json()
    assert body["camera_motion"] == "拉"
    assert body["end_state"] == "转身进内室"
    # 未提交的字段不能被清空
    assert body["focal_length"] == "50mm"
    assert body["start_state"] == "站在柜台后"


def test_shot_patch_cannot_write_gate_owned_fields(client: TestClient) -> None:
    """prompt_blocks/checks/approved_at 由装配、门禁与锁定流程独占，
    前端 PATCH 写不进去——否则「锁定后不可改」形同虚设。"""
    project_id, node_id = _project_with_root(client)
    shot = _manual_shot(client, project_id, node_id=node_id)
    patched = client.patch(
        f"{SHOTS_URL}/{shot['id']}",
        json={
            "approved_at": "2026-01-01T00:00:00Z",
            "prompt_blocks": {"subject": "伪造"},
            "checks": {"errors": 0},
        },
    )
    assert patched.status_code == 200, patched.text
    body = patched.json()
    assert body["approved_at"] is None
    assert body["prompt_blocks"] is None
    assert body["checks"] is None


def test_generate_shots_replaces_existing(client: TestClient) -> None:
    project_id, _ = _project_with_root(client)
    _manual_shot(client, project_id)

    response = client.post(
        f"{PROJECTS_URL}/{project_id}/shots:generate",
        json={"mode": "handoff"},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert len(body["shots"]) == 2
    assert body["meta"]["model"]
    assert all(shot["mode"] == "handoff" for shot in body["shots"])
    assert body["shots"][0]["node_id"]

    listed = client.get(f"{PROJECTS_URL}/{project_id}/shots").json()
    assert listed["total"] == 2
    assert [shot["order_index"] for shot in listed["items"]] == [1, 2]


def test_generate_shots_appends_existing(client: TestClient) -> None:
    project_id, _ = _project_with_root(client)
    _manual_shot(client, project_id)

    response = client.post(
        f"{PROJECTS_URL}/{project_id}/shots:generate",
        json={"mode": "handoff", "replace_existing": False},
    )
    assert response.status_code == 200, response.text
    assert len(response.json()["shots"]) == 2

    listed = client.get(f"{PROJECTS_URL}/{project_id}/shots").json()
    assert listed["total"] == 3
    assert [shot["order_index"] for shot in listed["items"]] == [1, 2, 3]


def test_narration_rewrite_and_prompt_generate(client: TestClient) -> None:
    project_id, node_id = _project_with_root(client)
    shot = _manual_shot(client, project_id, node_id=node_id)

    narration = client.post(f"{SHOTS_URL}/{shot['id']}/narration:rewrite", json={})
    assert narration.status_code == 200, narration.text
    assert narration.json()["narration"].startswith("假口语旁白")

    # 12.15：提示词改由纯代码装配，不再走模型。
    # 这个端点保留是为了兼容旧前端，但内容已经不是模型写的了。
    prompt = client.post(f"{SHOTS_URL}/{shot['id']}/prompt:generate", json={})
    assert prompt.status_code == 200, prompt.text
    body = prompt.json()
    assert body["positive_prompt"].startswith("9:16")
    assert body["prompt_blocks"]
    assert set(body["prompt_blocks"]) >= {
        "aspect",
        "style",
        "framing",
        "subject",
        "expression",
        "environment",
        "light",
        "exclusions",
    }
    # 负向词来自词表并集，包含基线项
    assert "文字" in body["negative_prompt"]


def test_prompt_assemble_writes_blocks_and_keeps_them_deterministic(
    client: TestClient,
) -> None:
    project_id, node_id = _project_with_root(client)
    shot = _manual_shot(
        client,
        project_id,
        node_id=node_id,
        shot_type="中近景",
        angle="平视",
        lighting="侧光",
        composition="三分",
        mood="下颌收紧",
    )
    first = client.post(f"{SHOTS_URL}/{shot['id']}/prompt:assemble")
    assert first.status_code == 200, first.text
    again = client.post(f"{SHOTS_URL}/{shot['id']}/prompt:assemble")
    assert again.json()["positive_prompt"] == first.json()["positive_prompt"]
    assert again.json()["prompt_blocks"] == first.json()["prompt_blocks"]


def test_prompt_assemble_single_block_regeneration(client: TestClient) -> None:
    """单块重生成只动那一块，其余块逐字不变。"""
    project_id, node_id = _project_with_root(client)
    shot = _manual_shot(client, project_id, node_id=node_id)
    base = client.post(f"{SHOTS_URL}/{shot['id']}/prompt:assemble").json()

    client.patch(
        f"{SHOTS_URL}/{shot['id']}",
        json={"lighting": "逆光", "visual_description": "已经修改过的画面", "negative_prompt": "保留手写"},
    )
    updated = client.post(
        f"{SHOTS_URL}/{shot['id']}/prompt:assemble", params={"block": "light"}
    )
    assert updated.status_code == 200, updated.text
    blocks = updated.json()["prompt_blocks"]
    assert "逆光" in blocks["light"]
    assert updated.json()["negative_prompt"] == "保留手写"
    # 其余块必须与上一版逐字相同
    for key in ("aspect", "style", "framing", "subject", "expression", "environment"):
        assert blocks[key] == base["prompt_blocks"][key]


def test_prompt_assemble_rejects_unknown_block(client: TestClient) -> None:
    project_id, node_id = _project_with_root(client)
    shot = _manual_shot(client, project_id, node_id=node_id)
    response = client.post(
        f"{SHOTS_URL}/{shot['id']}/prompt:assemble", params={"block": "nope"}
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "INVALID_BLOCK"


def test_split_and_merge(client: TestClient) -> None:
    project_id, _ = _project_with_root(client)
    first = _manual_shot(client, project_id)
    second = _manual_shot(client, project_id)

    split = client.post(f"{SHOTS_URL}/{first['id']}/split", json={})
    assert split.status_code == 200, split.text
    assert len(split.json()["shots"]) == 2
    total = client.get(f"{PROJECTS_URL}/{project_id}/shots").json()
    assert total["total"] == 3
    assert [shot["order_index"] for shot in total["items"]] == [1, 2, 3]

    merged = client.post(
        "/api/v1/shots:merge",
        json={"shot_ids": [first["id"], second["id"]]},
    )
    assert merged.status_code == 200, merged.text
    assert merged.json()["narration"]
    total = client.get(f"{PROJECTS_URL}/{project_id}/shots").json()
    assert total["total"] == 2
    assert [shot["order_index"] for shot in total["items"]] == [1, 2]


def test_reorder_rejects_partial_order(client: TestClient) -> None:
    project_id, _ = _project_with_root(client)
    first = _manual_shot(client, project_id)
    _manual_shot(client, project_id)

    response = client.post(
        f"{PROJECTS_URL}/{project_id}/shots/reorder",
        json={"order": [first["id"]]},
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "INVALID_ORDER"


def test_unknown_shot_and_empty_path(client: TestClient) -> None:
    assert client.patch(f"{SHOTS_URL}/missing", json={}).status_code == 404
    project = client.post(PROJECTS_URL, json={"title": "空路径"}).json()
    response = client.post(
        f"{PROJECTS_URL}/{project['id']}/shots:generate", json={"mode": "handoff"}
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "EMPTY_PATH"

# ---------- 阶段 4：人审锁定 ----------


def test_lock_and_unlock_roundtrip(client: TestClient) -> None:
    project_id, node_id = _project_with_root(client)
    shot = _manual_shot(client, project_id, node_id=node_id)
    assert shot["approved_at"] is None

    locked = client.post(f"{SHOTS_URL}/{shot['id']}/lock")
    assert locked.status_code == 200, locked.text
    assert locked.json()["approved_at"]

    # 重复锁定保持原时间戳，不刷新——刷新会让人以为"又审了一次"
    again = client.post(f"{SHOTS_URL}/{shot['id']}/lock").json()
    assert again["approved_at"] == locked.json()["approved_at"]

    unconfirmed = client.post(f"{SHOTS_URL}/{shot['id']}/unlock", json={})
    assert unconfirmed.status_code == 422
    assert unconfirmed.json()["error"]["code"] == "UNLOCK_UNCONFIRMED"

    unlocked = client.post(
        f"{SHOTS_URL}/{shot['id']}/unlock", json={"confirm": True}
    )
    assert unlocked.status_code == 200, unlocked.text
    assert unlocked.json()["approved_at"] is None


def test_locked_shot_rejects_edits(client: TestClient) -> None:
    """锁定后 PATCH / DELETE / 装配 / 改写旁白全部拒绝。"""
    project_id, node_id = _project_with_root(client)
    shot = _manual_shot(client, project_id, node_id=node_id)
    client.post(f"{SHOTS_URL}/{shot['id']}/lock")

    patched = client.patch(f"{SHOTS_URL}/{shot['id']}", json={"narration": "偷改"})
    assert patched.status_code == 409
    assert patched.json()["error"]["code"] == "SHOT_LOCKED"

    deleted = client.delete(f"{SHOTS_URL}/{shot['id']}")
    assert deleted.status_code == 409
    assert deleted.json()["error"]["code"] == "SHOT_LOCKED"

    assembled = client.post(f"{SHOTS_URL}/{shot['id']}/prompt:assemble")
    assert assembled.status_code == 409
    assert assembled.json()["error"]["code"] == "SHOT_LOCKED"

    rewritten = client.post(f"{SHOTS_URL}/{shot['id']}/narration:rewrite", json={})
    assert rewritten.status_code == 409
    assert rewritten.json()["error"]["code"] == "SHOT_LOCKED"


def test_patch_with_empty_body_on_locked_shot_is_allowed(client: TestClient) -> None:
    """空 PATCH 不改任何内容，不该被锁挡住——挡了会让前端探测状态时误报。"""
    project_id, node_id = _project_with_root(client)
    shot = _manual_shot(client, project_id, node_id=node_id)
    client.post(f"{SHOTS_URL}/{shot['id']}/lock")

    response = client.patch(f"{SHOTS_URL}/{shot['id']}", json={})
    assert response.status_code == 200, response.text


def test_batch_lock_skips_shots_with_blocking_errors(client: TestClient) -> None:
    """批量锁定跳过无旁白或带阻断错误的镜头。

    把带 ERROR 的镜头一起锁掉，等于把问题钉死在库里：
    后续重生成不再修它，人也不会再看到它。
    """
    project_id, node_id = _project_with_root(client)
    good = _manual_shot(client, project_id, node_id=node_id, narration="有旁白")
    # 无旁白 → 跳过
    client.post(
        f"{PROJECTS_URL}/{project_id}/shots",
        json={"node_id": node_id, "visual_description": "只有画面"},
    )

    result = client.post(f"{PROJECTS_URL}/{project_id}/shots:lock", json={})
    assert result.status_code == 200, result.text
    body = result.json()
    assert body["locked"] == 1
    assert len(body["skipped"]) == 1
    assert [shot["id"] for shot in body["shots"]] == [good["id"]]

    # 已锁的不重复计入
    second = client.post(f"{PROJECTS_URL}/{project_id}/shots:lock", json={}).json()
    assert second["locked"] == 0


def test_regenerate_keeps_locked_shots(client: TestClient) -> None:
    """替换式重生成保留已锁镜头，并在响应里报 skipped_locked。"""
    project_id, node_id = _project_with_root(client)
    keep = _manual_shot(client, project_id, node_id=node_id, narration="已审过的镜")
    client.post(f"{SHOTS_URL}/{keep['id']}/lock")

    generated = client.post(
        f"{PROJECTS_URL}/{project_id}/shots:generate",
        json={"mode": "handoff", "replace_existing": True},
    )
    # 单节点路径 + fake provider，正常生成
    assert generated.status_code == 200, generated.text
    assert keep["id"] in generated.json()["skipped_locked"]

    after = client.get(f"{PROJECTS_URL}/{project_id}/shots").json()["items"]
    assert any(shot["id"] == keep["id"] for shot in after), "锁定镜头被替换删掉了"
    assert any(shot["id"] != keep["id"] for shot in after), "没有生成新镜头"
    # 序号不能重复
    orders = [shot["order_index"] for shot in after]
    assert len(orders) == len(set(orders))


# ---------- 阶段 5：参考图绑定 ----------


def _character_with_reference(client: TestClient, project_id: str) -> dict[str, Any]:
    response = client.post(
        f"{PROJECTS_URL}/{project_id}/setting-items",
        json={
            "type": "character",
            "name": "林默",
            "lock_words": [
                {
                    "id": "LOCK-LINMO-COAT",
                    "label": "林默·藏青呢大衣",
                    "words": "navy wool overcoat",
                    "controls": ["服装", "体态"],
                }
            ],
            "reference_images": [
                {
                    "path": "/uploads/demo/front.png",
                    "name": "front.png",
                    "uploaded_at": "2026-12-01T00:00:00Z",
                }
            ],
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


def test_reference_images_persist_on_create_and_patch(client: TestClient) -> None:
    """参考图必须能随卡一起建、也能 PATCH 更新。

    回归点：创建路由曾把 `reference_images_json` 硬编码成 `"[]"`，
    传进来的图被静默丢弃 —— 后面所有参考图绑定因此永远是空的。
    """
    project_id, _ = _project_with_root(client)
    character = _character_with_reference(client, project_id)
    assert len(character["reference_images"]) == 1

    patched = client.patch(
        f"/api/v1/setting-items/{character['id']}",
        json={
            "reference_images": [
                {
                    "path": "/uploads/demo/side.png",
                    "name": "side.png",
                    "uploaded_at": "2026-12-01T01:00:00Z",
                }
            ]
        },
    )
    assert patched.status_code == 200, patched.text
    assert [image["name"] for image in patched.json()["reference_images"]] == ["side.png"]


def test_assemble_derives_reference_bindings(client: TestClient) -> None:
    """装配时按引用推导绑定，控制职责取自锁定词。"""
    project_id, node_id = _project_with_root(client)
    character = _character_with_reference(client, project_id)
    shot = _manual_shot(client, project_id, node_id=node_id)

    client.patch(f"{SHOTS_URL}/{shot['id']}", json={"character_ids": [character["id"]]})
    assembled = client.post(f"{SHOTS_URL}/{shot['id']}/prompt:assemble")
    assert assembled.status_code == 200, assembled.text

    bindings = assembled.json()["reference_bindings"]
    assert len(bindings) == 1
    assert bindings[0]["image"] == "/uploads/demo/front.png"
    assert bindings[0]["controls"] == ["服装", "体态"]
    assert bindings[0]["source"] == "derived"


def test_manual_binding_survives_reassemble(client: TestClient) -> None:
    """手工加的绑定在重装配时不被覆盖——否则这个功能等于不可用。"""
    project_id, node_id = _project_with_root(client)
    character = _character_with_reference(client, project_id)
    shot = _manual_shot(client, project_id, node_id=node_id)
    client.patch(f"{SHOTS_URL}/{shot['id']}", json={"character_ids": [character["id"]]})
    client.post(f"{SHOTS_URL}/{shot['id']}/prompt:assemble")

    added = client.post(
        f"{SHOTS_URL}/{shot['id']}/bindings",
        json={
            "setting_item_id": character["id"],
            "image": "/uploads/demo/extra.png",
            "controls": ["表情"],
        },
    )
    assert added.status_code == 200, added.text
    manual = [b for b in added.json()["reference_bindings"] if b["source"] == "manual"]
    assert len(manual) == 1

    client.post(f"{SHOTS_URL}/{shot['id']}/prompt:assemble")
    after = client.get(f"{PROJECTS_URL}/{project_id}/shots").json()["items"][0]
    assert any(b["source"] == "manual" for b in after["reference_bindings"])


def test_remove_binding_reorders(client: TestClient) -> None:
    """删掉中间的绑定后，`order` 要补齐，不能留空洞。"""
    project_id, node_id = _project_with_root(client)
    character = _character_with_reference(client, project_id)
    shot = _manual_shot(client, project_id, node_id=node_id)
    client.patch(f"{SHOTS_URL}/{shot['id']}", json={"character_ids": [character["id"]]})
    client.post(f"{SHOTS_URL}/{shot['id']}/prompt:assemble")

    for index, image in enumerate(["/uploads/a.png", "/uploads/b.png"], start=1):
        client.post(
            f"{SHOTS_URL}/{shot['id']}/bindings",
            json={"setting_item_id": character["id"], "image": image, "controls": ["服装"]},
        )

    before = client.get(f"{PROJECTS_URL}/{project_id}/shots").json()["items"][0]
    assert len(before["reference_bindings"]) == 3

    removed = client.delete(f"{SHOTS_URL}/{shot['id']}/bindings/1")
    assert removed.status_code == 200, removed.text
    orders = [b["order"] for b in removed.json()["reference_bindings"]]
    assert orders == [1, 2], orders


def test_binding_rejects_foreign_setting(client: TestClient) -> None:
    project_id, node_id = _project_with_root(client)
    other_project_id, _ = _project_with_root(client)
    foreign = _character_with_reference(client, other_project_id)
    shot = _manual_shot(client, project_id, node_id=node_id)

    response = client.post(
        f"{SHOTS_URL}/{shot['id']}/bindings",
        json={"setting_item_id": foreign["id"], "image": "/uploads/x.png"},
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "INVALID_SETTING"


def test_narration_does_not_overwrite_manual_edit_during_model_call(client, session_factory, monkeypatch):
    from app.models import Shot
    from app.routers import shots
    project_id, node_id = _project_with_root(client)
    shot = _manual_shot(client, project_id, node_id=node_id, narration="改写前旁白")
    original = shots._generate_json

    def generate_then_edit(**kwargs):
        result = original(**kwargs)
        with session_factory() as session:
            item = session.get(Shot, shot["id"])
            item.narration = "等待过程中作者修改"
            session.commit()
        return result
    monkeypatch.setattr(shots, "_generate_json", generate_then_edit)
    response = client.post(f"{SHOTS_URL}/{shot['id']}/narration:rewrite", json={})
    assert response.status_code == 409, response.text
    assert response.json()["error"]["code"] == "SHOT_CHANGED"
    with session_factory() as session:
        assert session.get(Shot, shot["id"]).narration == "等待过程中作者修改"


def test_narration_preview_adopt_undo_no_stale_overwrite(client):
    p=client.post('/api/v1/projects',json={'title':'anonymous narration fixture'}).json()['id']
    n=client.post(f'/api/v1/projects/{p}/nodes',json={'title':'chapter','summary':'scene','content':'anonymous source'}).json()['id']
    row=client.post(f'/api/v1/projects/{p}/shots',json={'node_id':n,'narration':'original narration'}).json()
    url=f"/api/v1/shots/{row['id']}"
    preview=client.post(url+'/narration:rewrite',json={'preview':True})
    assert preview.status_code==200,preview.text
    proposed=preview.json();assert proposed['narration_revision'] and proposed['narration']!='original narration'
    read=lambda:next(x for x in client.get(f'/api/v1/projects/{p}/shots').json()['items'] if x['id']==row['id'])
    assert read()['narration']=='original narration'
    adopted=client.post(url+'/narration:apply',json={'base_revision':proposed['narration_revision'],'narration':'author edited preview'})
    assert adopted.status_code==200,adopted.text
    assert read()['narration']=='author edited preview'
    stale=client.post(url+'/narration:apply',json={'base_revision':proposed['narration_revision'],'narration':'stale overwrite'})
    assert stale.status_code==409 and read()['narration']=='author edited preview'
    undone=client.post(url+'/narration:apply',json={'base_revision':adopted.json()['narration_revision'],'narration':row['narration']})
    assert undone.status_code==200 and read()['narration']==row['narration']
    new=client.post(url+'/narration:rewrite',json={'preview':True}).json()
    client.patch(f'/api/v1/nodes/{n}',json={'content':'modified anonymous source'})
    assert client.post(url+'/narration:apply',json={'base_revision':new['narration_revision'],'narration':'not allowed'}).status_code==409
    assert read()['narration']==row['narration']
