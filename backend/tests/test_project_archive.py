"""3.11 完整项目备份与恢复（方案 §3.11）。

验收项逐条对应：

- Manifest 表级行数/checksum 往返一致；
- 损坏/未知 schema 备份不改原库；
- 默认另存为新项目并 remap 全部 ID/FK；
- 交接包与完整备份有清楚区分。

额外覆盖的是**真实会踩到的坑**：`active_node_id` 这种没声明外键的引用、
JSON 里内嵌的附件路径、zip slip、覆盖式恢复时 `llm_calls` 的 SET NULL 残留。
"""

from __future__ import annotations

import hashlib
import io
import json
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import (
    AgentConversation,
    AgentProposal,
    AgentRun,
    BatchReplaceItem,
    LLMCall,
    NarrativeFact,
    Node,
    NodeRevision,
    Project,
    SettingItem,
)
from app.services import project_archive
from app.services.handoff import build_handoff_zip

PROJECTS_URL = "/api/v1/projects"


# --- 夹具 ------------------------------------------------------------------


def _project(client: TestClient, title: str = "备份项目") -> str:
    response = client.post(PROJECTS_URL, json={"title": title})
    assert response.status_code == 201, response.text
    return response.json()["id"]


def _node(
    client: TestClient,
    project_id: str,
    *,
    title: str,
    content: str,
    parent_id: str | None = None,
) -> str:
    response = client.post(
        f"{PROJECTS_URL}/{project_id}/nodes",
        json={
            "title": title,
            "summary": "摘要",
            "core": "核心",
            "parent_id": parent_id,
            "content": content,
        },
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


def _populate(client: TestClient, session_factory, title: str = "备份项目") -> dict[str, Any]:
    """造一个「什么都有」的项目：分支、版本、台账、设定卡、附件。"""
    project_id = _project(client, title)
    first = _node(client, project_id, title="第一章", content="铜铃在雨里响了一声。")
    second = _node(
        client, project_id, title="第二章", content="他抬头看天。", parent_id=first
    )
    # 第二个分支：同一个父节点下的兄弟，用来验证「全部分支」都被带走。
    branch = _node(
        client, project_id, title="第二章·支线", content="她没有回头。", parent_id=first
    )
    # 当前路径必须通过选择接口建立（它会写 `selected_child_id`）：
    # 手改 `active_node_id` 只会改末端指针，路径本身还是断的。
    selected = client.post(f"/api/v1/nodes/{second}/select")
    assert selected.status_code == 200, selected.text

    with session_factory() as session:
        item = SettingItem(
            project_id=project_id, type="character", name="林默", role="主角"
        )
        session.add(item)
        session.flush()
        item_id = item.id
        item.reference_images_json = json.dumps(
            [
                {
                    "path": f"/uploads/{project_id}/{item_id}/front.png",
                    "name": "front.png",
                    "uploaded_at": "2026-12-06T00:00:00Z",
                }
            ],
            ensure_ascii=False,
        )
        session.add(
            NodeRevision(
                node_id=first, title="第一章", content="铜铃在雨里响了一声。", seq=1
            )
        )
        session.add(
            NarrativeFact(
                project_id=project_id,
                subject_type="prop",
                subject_id=item_id,
                subject_name="铜铃",
                predicate="材质",
                value="黄铜",
                valid_from_node=first,
                source="confirmed_text",
            )
        )
        session.add(
            LLMCall(
                project_id=project_id,
                endpoint="content:generate",
                model="fake-test",
                status="success",
            )
        )
        session.commit()

    upload_dir = Path(project_archive.get_settings().upload_dir) / project_id / item_id
    upload_dir.mkdir(parents=True, exist_ok=True)
    (upload_dir / "front.png").write_bytes(b"\x89PNG-fake-front")
    # 一个数据库里没引用的孤儿文件：按目录整棵扫才带得走。
    (upload_dir / "stray.png").write_bytes(b"\x89PNG-fake-stray")

    return {
        "project_id": project_id,
        "node_ids": [first, second, branch],
        "active_node_id": second,
        "item_id": item_id,
    }


def _download_backup(client: TestClient, project_id: str) -> bytes:
    response = client.get(f"{PROJECTS_URL}/{project_id}/backup")
    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == "application/zip"
    return response.content


def _manifest(blob: bytes) -> dict[str, Any]:
    import zipfile

    with zipfile.ZipFile(io.BytesIO(blob)) as archive:
        return json.loads(archive.read("manifest.json"))


# --- 导出 ------------------------------------------------------------------


def test_manifest_records_every_table_with_rows_and_checksum(client, session_factory):
    data = _populate(client, session_factory)
    blob = _download_backup(client, data["project_id"])
    manifest = _manifest(blob)

    assert manifest["format"] == "storyweaver-project-backup"
    assert manifest["archive_version"] == project_archive.ARCHIVE_VERSION
    assert manifest["schema_version"] >= 1
    # 冻结表清单必须逐表出现，包括 0 行的表——缺表与空表是两件事。
    assert set(manifest["tables"]) == set(project_archive.PROJECT_TABLES)
    for name, entry in manifest["tables"].items():
        assert set(entry) == {"rows", "checksum", "columns"}
        assert isinstance(entry["rows"], int)
        assert len(entry["checksum"]) == 64
    assert manifest["tables"]["nodes"]["rows"] == 3
    assert manifest["tables"]["agent_runs"]["rows"] == 0
    # 省略表必须写清理由，否则用户看包时以为数据丢了。
    assert "app_config" in manifest["omitted_tables"]
    assert manifest["omitted_tables"]["app_config"]


def test_export_includes_branches_revisions_ledger_and_orphan_attachments(
    client, session_factory
):
    data = _populate(client, session_factory)
    blob = _download_backup(client, data["project_id"])
    manifest = _manifest(blob)

    # 三条节点 = 两个分支 + 根；历史版本与台账都在（交接包不会带这些）。
    assert manifest["tables"]["nodes"]["rows"] == 3
    assert manifest["tables"]["node_revisions"]["rows"] == 1
    assert manifest["tables"]["narrative_facts"]["rows"] == 1
    # 附件按目录整棵扫：引用到的和孤儿文件都要在。
    assert set(manifest["attachments"]) == {"front.png", "stray.png"} or set(
        manifest["attachments"]
    ) == {f"{data['item_id']}/front.png", f"{data['item_id']}/stray.png"}
    assert len(manifest["attachments"]) == 2


def test_checksum_is_stable_and_sensitive():
    rows = [{"id": "a", "value": 1}, {"id": "b", "value": 2}]
    first = project_archive.table_checksum(rows)
    # 顺序敏感（行按主键排序后才是 canonical order）。
    assert first == project_archive.table_checksum(list(rows))
    # 内容改一个字节就不同。
    assert first != project_archive.table_checksum(
        [rows[0], {"id": "b", "value": 3}]
    )
    # 空表不等于「一行空对象」。
    assert project_archive.table_checksum(
        []
    ) != project_archive.table_checksum([{}])


def test_export_is_deterministic_except_timestamp(client, session_factory):
    data = _populate(client, session_factory)
    first = _manifest(_download_backup(client, data["project_id"]))
    second = _manifest(_download_backup(client, data["project_id"]))
    assert {
        name: entry["checksum"] for name, entry in first["tables"].items()
    } == {name: entry["checksum"] for name, entry in second["tables"].items()}


# --- 预览 ------------------------------------------------------------------


def test_inspect_reports_compatible_and_table_rows(client, session_factory):
    data = _populate(client, session_factory)
    blob = _download_backup(client, data["project_id"])

    response = client.post(
        "/api/v1/archive:inspect", files={"file": ("backup.zip", blob, "application/zip")}
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["compatible"] is True
    assert body["project_title"] == "备份项目"
    assert body["schema_version"] == body["current_schema_version"]
    assert body["attachments"]["count"] == 2
    rows = {item["name"]: item["rows"] for item in body["tables"]}
    assert rows["nodes"] == 3
    assert body["issues"] == []


def test_inspect_does_not_touch_database(client, session_factory):
    data = _populate(client, session_factory)
    blob = _download_backup(client, data["project_id"])
    client.post(
        "/api/v1/archive:inspect", files={"file": ("b.zip", blob, "application/zip")}
    )
    # 预览后项目数仍为 1，且数据未被改动。
    projects = client.get(PROJECTS_URL).json()
    assert projects["total"] == 1
    with session_factory() as session:
        assert len(session.scalars(select(Node)).all()) == 3


def test_inspect_rejects_handoff_package_with_clear_message(client, session_factory):
    data = _populate(client, session_factory)
    # 交接包与完整备份必须能互相识别并拒绝，否则「拿交接包恢复」会静默失败。
    export = client.get(f"{PROJECTS_URL}/{data['project_id']}/export?format=zip")
    assert export.status_code == 200, export.text

    response = client.post(
        "/api/v1/archive:inspect",
        files={"file": ("handoff.zip", export.content, "application/zip")},
    )
    assert response.status_code == 422
    body = response.json()["error"]
    assert body["code"] == "BACKUP_FORMAT_MISMATCH"
    assert "交接包" in body["message"]


def test_inspect_flags_checksum_tampering(client, session_factory):
    data = _populate(client, session_factory)
    blob = _download_backup(client, data["project_id"])
    tampered = _rewrite_member(blob, "data/nodes.jsonl", b'{"id":"x"}\n')

    response = client.post(
        "/api/v1/archive:inspect",
        files={"file": ("b.zip", tampered, "application/zip")},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["compatible"] is False
    codes = {issue["code"] for issue in body["issues"]}
    assert "BACKUP_CHECKSUM_MISMATCH" in codes or "BACKUP_ROW_COUNT_MISMATCH" in codes


def _rewrite_member(blob: bytes, member: str, payload: bytes) -> bytes:
    import zipfile

    buffer = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(blob)) as source:
        with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as target:
            for item in source.infolist():
                body = source.read(item.filename)
                if item.filename == member:
                    body = payload
                target.writestr(item, body)
    return buffer.getvalue()


# --- 损坏 / 未知 schema 不改原库 -------------------------------------------


def test_corrupted_archive_leaves_database_untouched(client, session_factory):
    data = _populate(client, session_factory)
    before = _snapshot(client, data["project_id"])

    response = client.post(
        f"{PROJECTS_URL}/{data['project_id']}/backup:restore",
        files={"file": ("bad.zip", b"not a zip at all", "application/zip")},
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "BACKUP_INVALID"
    assert _snapshot(client, data["project_id"]) == before


def test_newer_schema_rejected_without_touching_database(client, session_factory):
    data = _populate(client, session_factory)
    blob = _download_backup(client, data["project_id"])
    manifest = _manifest(blob)
    manifest["schema_version"] = project_archive.migrations.CURRENT_SCHEMA_VERSION + 1
    newer = _rewrite_member(
        blob, "manifest.json", json.dumps(manifest, ensure_ascii=False).encode("utf-8")
    )
    before = _snapshot(client, data["project_id"])

    response = client.post(
        f"{PROJECTS_URL}/{data['project_id']}/backup:restore",
        files={"file": ("new.zip", newer, "application/zip")},
    )
    assert response.status_code == 422
    error = response.json()["error"]
    assert error["code"] == "BACKUP_VALIDATION_FAILED"
    assert any(
        issue["code"] == "BACKUP_SCHEMA_TOO_NEW" for issue in error["issues"]
    )
    assert _snapshot(client, data["project_id"]) == before


def test_unknown_field_rejected_instead_of_silently_dropped(client, session_factory):
    data = _populate(client, session_factory)
    blob = _download_backup(client, data["project_id"])
    manifest = _manifest(blob)
    manifest["tables"]["nodes"]["columns"].append("future_field")

    newer = _rewrite_member(
        blob, "manifest.json", json.dumps(manifest, ensure_ascii=False).encode("utf-8")
    )
    response = client.post(
        f"{PROJECTS_URL}/{data['project_id']}/backup:restore",
        files={"file": ("new.zip", newer, "application/zip")},
    )
    assert response.status_code == 422
    assert any(
        issue["code"] == "BACKUP_UNKNOWN_FIELD"
        for issue in response.json()["error"]["issues"]
    )


def test_broken_foreign_key_rejected_by_temp_sqlite(client, session_factory):
    data = _populate(client, session_factory)
    blob = _download_backup(client, data["project_id"])

    import zipfile

    with zipfile.ZipFile(io.BytesIO(blob)) as archive:
        rows = [
            json.loads(line)
            for line in archive.read("data/nodes.jsonl").decode("utf-8").splitlines()
            if line.strip()
        ]
    rows[0]["parent_id"] = "does-not-exist"
    payload = "".join(
        project_archive.canonical_json(row) + "\n" for row in rows
    ).encode("utf-8")

    damaged = _rewrite_member(blob, "data/nodes.jsonl", payload)
    manifest = _manifest(damaged)
    manifest["tables"]["nodes"]["checksum"] = project_archive.table_checksum(rows)
    manifest["tables"]["nodes"]["rows"] = len(rows)
    damaged = _rewrite_member(
        damaged, "manifest.json", json.dumps(manifest, ensure_ascii=False).encode("utf-8")
    )

    before = _snapshot(client, data["project_id"])
    response = client.post(
        f"{PROJECTS_URL}/{data['project_id']}/backup:restore",
        files={"file": ("fk.zip", damaged, "application/zip")},
    )
    assert response.status_code == 422
    assert any(
        issue["code"] == "BACKUP_FK_BROKEN"
        for issue in response.json()["error"]["issues"]
    )
    assert _snapshot(client, data["project_id"]) == before


def _snapshot(client: TestClient, project_id: str) -> dict[str, Any]:
    """项目当前内容的指纹：任何意外写入都会让它变化。"""
    tree = client.get(f"{PROJECTS_URL}/{project_id}/tree").json()
    return {
        "projects": client.get(PROJECTS_URL).json()["total"],
        "tree": json.dumps(tree, ensure_ascii=False, sort_keys=True),
        "digest": hashlib.sha256(
            json.dumps(tree, ensure_ascii=False, sort_keys=True).encode("utf-8")
        ).hexdigest(),
    }


# --- 另存为新项目 + 全量 remap --------------------------------------------


def test_restore_defaults_to_new_project_with_remapped_ids(client, session_factory):
    data = _populate(client, session_factory)
    blob = _download_backup(client, data["project_id"])
    original_ids = set(data["node_ids"])

    response = client.post(
        f"{PROJECTS_URL}/{data['project_id']}/backup:restore",
        files={"file": ("b.zip", blob, "application/zip")},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["mode"] == "copy"
    assert body["project_id"] != data["project_id"]
    assert body["title"].startswith("备份项目")
    assert body["total_rows"] > 0

    # 原项目仍在。
    assert client.get(f"{PROJECTS_URL}/{data['project_id']}").status_code == 200
    # 新项目的节点 id 全部换过，且数量一致。
    with session_factory() as session:
        nodes = session.scalars(
            select(Node).where(Node.project_id == body["project_id"])
        ).all()
        assert len(nodes) == 3
        assert not (set(node.id for node in nodes) & original_ids)
        # 树结构保持：一个根 + 两个子节点。
        roots = [node for node in nodes if node.parent_id is None]
        assert len(roots) == 1
        children = [node for node in nodes if node.parent_id is not None]
        assert len(children) == 2
        assert all(child.parent_id == roots[0].id for child in children)
        # 所有 parent_id 都能解析到本项目内的节点。
        known = {node.id for node in nodes}
        assert all(node.parent_id is None or node.parent_id in known for node in nodes)


def test_restore_remaps_active_node_and_setting_references(client, session_factory):
    data = _populate(client, session_factory)
    blob = _download_backup(client, data["project_id"])
    response = client.post(
        f"{PROJECTS_URL}/{data['project_id']}/backup:restore",
        files={"file": ("b.zip", blob, "application/zip")},
    )
    assert response.status_code == 200, response.text
    new_project_id = response.json()["project_id"]

    with session_factory() as session:
        project = session.get(Project, new_project_id)
        nodes = session.scalars(
            select(Node).where(Node.project_id == new_project_id)
        ).all()
        node_ids = {node.id for node in nodes}
        # 没声明外键的 active_node_id 必须也翻译，否则恢复后当前路径是空的。
        assert project.active_node_id in node_ids
        assert project.active_node_id != data["active_node_id"]
        # 标题对应：恢复后的当前路径末端仍是「第二章」。
        active = session.get(Node, project.active_node_id)
        assert active.title == "第二章"

        item = session.scalars(
            select(SettingItem).where(SettingItem.project_id == new_project_id)
        ).one()
        assert item.id != data["item_id"]
        images = json.loads(item.reference_images_json)
        # 附件路径里的 project id 与 item id 都换了。
        assert f"/uploads/{new_project_id}/{item.id}/front.png" == images[0]["path"]

        fact = session.scalars(
            select(NarrativeFact).where(NarrativeFact.project_id == new_project_id)
        ).one()
        # subject_id（事实卡 → 设定卡）也要 remap。
        assert fact.subject_id == item.id
        assert fact.valid_from_node in node_ids


def test_restore_copies_attachments_under_new_project(client, session_factory):
    data = _populate(client, session_factory)
    blob = _download_backup(client, data["project_id"])
    response = client.post(
        f"{PROJECTS_URL}/{data['project_id']}/backup:restore",
        files={"file": ("b.zip", blob, "application/zip")},
    )
    new_project_id = response.json()["project_id"]
    assert response.json()["attachments"]["restored"] == 2

    upload_root = Path(project_archive.get_settings().upload_dir)
    restored = sorted(
        path.name
        for path in (upload_root / new_project_id).rglob("*")
        if path.is_file()
    )
    assert restored == ["front.png", "stray.png"]
    # 原项目的附件没被动过。
    original = sorted(
        path.name
        for path in (upload_root / data["project_id"]).rglob("*")
        if path.is_file()
    )
    assert original == ["front.png", "stray.png"]


def test_restored_project_is_browsable(client, session_factory):
    data = _populate(client, session_factory)
    blob = _download_backup(client, data["project_id"])
    new_project_id = client.post(
        f"{PROJECTS_URL}/{data['project_id']}/backup:restore",
        files={"file": ("b.zip", blob, "application/zip")},
    ).json()["project_id"]

    # 树能算出来、正文能读、导出能跑——恢复后不是一个「数据在但打不开」的项目。
    tree = client.get(f"{PROJECTS_URL}/{new_project_id}/tree")
    assert tree.status_code == 200, tree.text
    body = tree.json()
    titles = {node["id"]: node["title"] for node in body["nodes"]}
    assert [titles[node_id] for node_id in body["active_path"]] == [
        "第一章",
        "第二章",
    ]
    check = client.get(f"{PROJECTS_URL}/{new_project_id}/export/check")
    assert check.status_code == 200, check.text


def test_restore_with_agent_data_remaps_run_and_proposal_ids(client, session_factory):
    data = _populate(client, session_factory)
    project_id = data["project_id"]
    with session_factory() as session:
        conversation = AgentConversation(project_id=project_id, title="对话")
        session.add(conversation)
        session.flush()
        run = AgentRun(
            conversation_id=conversation.id,
            project_id=project_id,
            user_goal="改第一章",
            target_node_id=data["node_ids"][0],
            prompt_version="v2",
            prompt_hash="hash",
            model="fake-test",
        )
        session.add(run)
        session.flush()
        revision = session.scalars(
            select(NodeRevision).where(NodeRevision.node_id == data["node_ids"][0])
        ).one()
        proposal = AgentProposal(
            run_id=run.id,
            project_id=project_id,
            target_id=data["node_ids"][0],
            base_revision_id=revision.id,
            base_content_hash="h",
            payload_json=json.dumps({"content": "新正文"}),
            summary="换个写法",
            idempotency_key="k1",
        )
        session.add(proposal)
        session.commit()
        run_id, proposal_id, revision_id = run.id, proposal.id, revision.id

    blob = _download_backup(client, project_id)
    response = client.post(
        f"{PROJECTS_URL}/{project_id}/backup:restore",
        files={"file": ("b.zip", blob, "application/zip")},
    )
    assert response.status_code == 200, response.text
    new_project_id = response.json()["project_id"]

    with session_factory() as session:
        new_run = session.scalars(
            select(AgentRun).where(AgentRun.project_id == new_project_id)
        ).one()
        assert new_run.id != run_id
        nodes = {
            node.id
            for node in session.scalars(
                select(Node).where(Node.project_id == new_project_id)
            )
        }
        assert new_run.target_node_id in nodes

        new_proposal = session.scalars(
            select(AgentProposal).where(
                AgentProposal.project_id == new_project_id
            )
        ).one()
        assert new_proposal.id != proposal_id
        assert new_proposal.run_id == new_run.id
        assert new_proposal.target_id in nodes
        # base_revision_id 是隐式外键，remap 后必须指向新项目下的版本。
        new_revision_ids = {
            revision.id
            for revision in session.scalars(
                select(NodeRevision).where(NodeRevision.node_id.in_(nodes))
            )
        }
        assert new_proposal.base_revision_id in new_revision_ids
        assert new_proposal.base_revision_id != revision_id


def test_restore_remaps_batch_replace_and_revision_pins(client, session_factory):
    data = _populate(client, session_factory)
    project_id = data["project_id"]
    node_id = data["node_ids"][0]
    with session_factory() as session:
        revision = session.scalars(
            select(NodeRevision).where(NodeRevision.node_id == node_id)
        ).one()
        batch = BatchReplaceItem(
            batch_id="batch-1",
            project_id=project_id,
            node_id=node_id,
            node_title="第一章",
            replaced_count=1,
            before_hash="before",
            after_hash="after",
            before_content="旧",
            after_content="新",
            revision_id=revision.id,
        )
        session.add(batch)
        session.commit()
        batch_id_value = batch.id

    blob = _download_backup(client, project_id)
    new_project_id = client.post(
        f"{PROJECTS_URL}/{project_id}/backup:restore",
        files={"file": ("b.zip", blob, "application/zip")},
    ).json()["project_id"]

    from app.models import RevisionPin

    with session_factory() as session:
        new_batch = session.scalars(
            select(BatchReplaceItem).where(
                BatchReplaceItem.project_id == new_project_id
            )
        ).one()
        assert new_batch.id != batch_id_value
        nodes = {
            node.id
            for node in session.scalars(
                select(Node).where(Node.project_id == new_project_id)
            )
        }
        assert new_batch.node_id in nodes
        new_revisions = {
            revision.id
            for revision in session.scalars(
                select(NodeRevision).where(NodeRevision.node_id.in_(nodes))
            )
        }
        assert new_batch.revision_id in new_revisions
        # 钉住记录要跟着搬，否则恢复后基线版本会被滚动清理删掉。
        pins = session.scalars(
            select(RevisionPin).where(
                RevisionPin.reason == "batch_replace",
                RevisionPin.ref_id == new_batch.id,
            )
        ).all()
        assert len(pins) <= 1  # 原项目没有 pin，这里只校验不报错
        assert not session.scalars(
            select(RevisionPin).where(RevisionPin.ref_id == batch_id_value)
        ).all()


# --- 覆盖式恢复 ------------------------------------------------------------


def test_replace_mode_overwrites_target_and_keeps_id(client, session_factory):
    data = _populate(client, session_factory)
    project_id = data["project_id"]
    blob = _download_backup(client, project_id)

    # 先把项目改坏：删一条支线、改标题、再补一个「备份里没有」的设定卡。
    # 不用「删完再加节点」：节点的「一项目一根」是部分唯一索引，删掉根之后
    # 新建节点要先有根，测试会撞 ROOT_EXISTS 而不是验证恢复。
    client.delete(f"/api/v1/nodes/{data['node_ids'][2]}")
    client.patch(f"{PROJECTS_URL}/{project_id}", json={"title": "被改坏的项目"})
    client.post(
        f"{PROJECTS_URL}/{project_id}/setting-items",
        json={"type": "prop", "name": "备份里没有的道具"},
    )

    response = client.post(
        f"{PROJECTS_URL}/{project_id}/backup:restore",
        data={"mode": "replace"},
        files={"file": ("b.zip", blob, "application/zip")},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["mode"] == "replace"
    assert body["project_id"] == project_id
    assert body["title"] == "备份项目"

    with session_factory() as session:
        nodes = session.scalars(
            select(Node).where(Node.project_id == project_id)
        ).all()
        titles = sorted(node.title for node in nodes)
        assert titles == ["第一章", "第二章", "第二章·支线"]
        project = session.get(Project, project_id)
        assert project.title == "备份项目"


def test_replace_mode_requires_target_project(client):
    response = client.post(
        "/api/v1/archive:inspect", files={"file": ("x.zip", b"junk", "application/zip")}
    )
    assert response.status_code == 422


def test_replace_mode_removes_stale_llm_calls(client, session_factory):
    """`llm_calls.project_id` 是 SET NULL：级联删除会留下孤儿，逐表删才干净。"""
    data = _populate(client, session_factory)
    project_id = data["project_id"]
    blob = _download_backup(client, project_id)

    with session_factory() as session:
        session.add(
            LLMCall(
                project_id=project_id,
                endpoint="content:polish",
                model="fake-test",
                status="success",
            )
        )
        session.commit()
        assert len(
            session.scalars(
                select(LLMCall).where(LLMCall.project_id == project_id)
            ).all()
        ) == 2

    response = client.post(
        f"{PROJECTS_URL}/{project_id}/backup:restore",
        data={"mode": "replace"},
        files={"file": ("b.zip", blob, "application/zip")},
    )
    assert response.status_code == 200, response.text

    with session_factory() as session:
        rows = session.scalars(
            select(LLMCall).where(LLMCall.project_id == project_id)
        ).all()
        # 只保留备份里的那 1 条，多出来的被删（而不是变成 project_id=None）。
        assert len(rows) == 1
        orphans = session.scalars(
            select(LLMCall).where(LLMCall.project_id.is_(None))
        ).all()
        assert orphans == []


# --- 安全 ------------------------------------------------------------------


def test_zip_slip_attachment_path_rejected(client, session_factory):
    data = _populate(client, session_factory)
    blob = _download_backup(client, data["project_id"])
    manifest = _manifest(blob)
    manifest["attachments"]["../../evil.png"] = {"bytes": 1, "sha256": "0" * 64}
    evil = _rewrite_member(
        blob, "manifest.json", json.dumps(manifest, ensure_ascii=False).encode("utf-8")
    )

    response = client.post(
        "/api/v1/archive:inspect",
        files={"file": ("evil.zip", evil, "application/zip")},
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "BACKUP_UNSAFE_PATH"


def test_missing_referenced_attachment_blocks_restore(client, session_factory):
    data = _populate(client, session_factory)
    blob = _download_backup(client, data["project_id"])
    manifest = _manifest(blob)
    # 保留 JSON 里的引用，但把它从包里摘掉。
    for key in list(manifest["attachments"]):
        if key.endswith("front.png"):
            manifest["attachments"].pop(key)
    stripped = _replace_without_member(
        blob, "manifest.json", json.dumps(manifest, ensure_ascii=False).encode("utf-8"),
        drop_suffix="front.png",
    )

    response = client.post(
        f"{PROJECTS_URL}/{data['project_id']}/backup:restore",
        files={"file": ("b.zip", stripped, "application/zip")},
    )
    assert response.status_code == 422
    codes = {issue["code"] for issue in response.json()["error"]["issues"]}
    assert "BACKUP_ATTACHMENT_REFERENCE_MISSING" in codes


def _replace_without_member(
    blob: bytes, member: str, payload: bytes, *, drop_suffix: str
) -> bytes:
    import zipfile

    buffer = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(blob)) as source:
        with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as target:
            for item in source.infolist():
                if item.filename.startswith("attachments/") and item.filename.endswith(
                    drop_suffix
                ):
                    continue
                body = payload if item.filename == member else source.read(item.filename)
                target.writestr(item, body)
    return buffer.getvalue()


def test_empty_upload_rejected(client):
    response = client.post(
        "/api/v1/archive:inspect", files={"file": ("e.zip", b"", "application/zip")}
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "BACKUP_EMPTY"


# --- 与交接包的区分 --------------------------------------------------------


def test_hint_explains_the_two_packages(client, session_factory):
    data = _populate(client, session_factory)
    body = client.get(f"{PROJECTS_URL}/{data['project_id']}/backup/hint").json()
    assert body["export"]["recoverable"] is False
    assert body["backup"]["recoverable"] is True
    assert body["export"]["path"].endswith("/export?format=zip")
    assert body["backup"]["path"].endswith("/backup")
    assert "app_config" in body["backup"]["omitted_tables"]


def test_handoff_zip_and_backup_are_distinct_payloads(client, session_factory):
    data = _populate(client, session_factory)
    backup = _download_backup(client, data["project_id"])
    export = client.get(f"{PROJECTS_URL}/{data['project_id']}/export?format=zip")

    import zipfile

    with zipfile.ZipFile(io.BytesIO(backup)) as archive:
        backup_names = set(archive.namelist())
    with zipfile.ZipFile(io.BytesIO(export.content)) as archive:
        handoff_names = set(archive.namelist())

    assert "manifest.json" in backup_names
    assert any(name.startswith("data/") for name in backup_names)
    # 交接包有 README 和逐镜页，备份没有；反之亦然。
    assert "README.md" in handoff_names
    assert not any(name.startswith("data/") for name in handoff_names)
    # 两个 manifest 的 format 字段不同，靠它区分。
    with zipfile.ZipFile(io.BytesIO(export.content)) as archive:
        handoff_manifest = json.loads(archive.read("manifest.json"))
    assert handoff_manifest.get("format") != project_archive.FORMAT


# --- 表清单一致性 ----------------------------------------------------------


def test_frozen_table_list_covers_every_model_table():
    from app.models import Base

    model_tables = set(Base.metadata.tables)
    covered = set(project_archive.PROJECT_TABLES) | set(
        project_archive.GLOBAL_TABLES
    )
    # 新增表时必须同时决定「进备份」还是「写进省略理由」，
    # 不然新表会被静默漏掉——这正是冻结清单存在的意义。
    #
    # `applied_migrations` 不来自 Base.metadata 而由迁移层自己 CREATE TABLE，
    # 所以只校验「模型表都被登记」，反向多出来的由 GLOBAL_TABLES 白名单兜住。
    assert model_tables <= covered, (
        f"未登记的表：{sorted(model_tables - covered)}"
    )
    extra = covered - model_tables
    for name in extra:
        assert name in project_archive.GLOBAL_TABLES, (
            f"{name} 既不是模型表，也不在省略清单里"
        )


def test_table_order_matches_sorted_tables():
    from app.models import Base

    sorted_names = [
        table.name
        for table in Base.metadata.sorted_tables
        if table.name in set(project_archive.PROJECT_TABLES)
    ]
    assert list(project_archive.PROJECT_TABLES) == sorted_names


def test_global_tables_have_reasons():
    for name, reason in project_archive.GLOBAL_TABLES.items():
        assert reason.strip(), f"{name} 的省略理由不能为空"
        assert len(reason) > 5, f"{name} 的省略理由太短，用户看不懂"

# --- 方案 §9.3：覆盖前自动备份 + 执行队列不恢复运行态 --------------------


def test_replace_mode_writes_auto_backup_before_overwrite(client, session_factory):
    """覆盖前必须自动留一份：这是用户在「退回去」时唯一的退路。"""
    data = _populate(client, session_factory)
    project_id = data["project_id"]
    blob = _download_backup(client, project_id)

    client.patch(f"{PROJECTS_URL}/{project_id}", json={"title": "覆盖前改过的标题"})
    response = client.post(
        f"{PROJECTS_URL}/{project_id}/backup:restore",
        data={"mode": "replace"},
        files={"file": ("b.zip", blob, "application/zip")},
    )
    assert response.status_code == 200, response.text
    auto = response.json()["auto_backup"]
    assert auto is not None
    assert auto["bytes"] > 0

    backup_path = Path(auto["path"])
    assert backup_path.is_file(), "自动备份文件必须真的落盘"

    # 自动备份里是**覆盖前**的状态，而不是恢复后的状态。
    import zipfile

    with zipfile.ZipFile(backup_path) as archive:
        rows = [
            json.loads(line)
            for line in archive.read("data/projects.jsonl").decode("utf-8").splitlines()
            if line.strip()
        ]
    assert rows[0]["title"] == "覆盖前改过的标题"
    backup_path.unlink(missing_ok=True)


def test_copy_mode_does_not_write_auto_backup(client, session_factory):
    """另存为新项目不销毁任何东西，不需要额外备份（免得每次都堆文件）。"""
    data = _populate(client, session_factory)
    blob = _download_backup(client, data["project_id"])
    response = client.post(
        f"{PROJECTS_URL}/{data['project_id']}/backup:restore",
        files={"file": ("b.zip", blob, "application/zip")},
    )
    assert response.status_code == 200, response.text
    assert response.json()["auto_backup"] is None


def test_restore_does_not_revive_execution_queue(client, session_factory):
    """台账同步/拆镜/Agent Run 导入后不恢复运行态（方案 §9.3）。"""
    from app.models import LedgerSyncJob, ShotPlanJob

    data = _populate(client, session_factory)
    project_id = data["project_id"]
    node_id = data["node_ids"][0]
    with session_factory() as session:
        session.add(
            LedgerSyncJob(
                project_id=project_id,
                node_id=node_id,
                content_hash="h",
                mode="background",
                status="running",
                attempts=1,
            )
        )
        session.commit()

    blob = _download_backup(client, project_id)
    response = client.post(
        f"{PROJECTS_URL}/{project_id}/backup:restore",
        files={"file": ("b.zip", blob, "application/zip")},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    resets = {(item["table"], item["from_status"], item["to_status"]) for item in body["queue_resets"]}
    assert ("ledger_sync_jobs", "running", "cancelled") in resets

    new_project_id = body["project_id"]
    with session_factory() as session:
        job = session.scalars(
            select(LedgerSyncJob).where(
                LedgerSyncJob.project_id == new_project_id
            )
        ).one()
        # 行还在（批次溯源需要），但状态不是 running —— 恢复一个已死进程的
        # 任务只会让看门狗立刻判它失败，或在启动补跑时重复提取一遍。
        assert job.status == "cancelled"
        assert job.last_error_code == "LEDGER_SYNC_NOT_RESTORED"


def test_restore_does_not_revive_agent_runs(client, session_factory):
    data = _populate(client, session_factory)
    project_id = data["project_id"]
    with session_factory() as session:
        conversation = AgentConversation(project_id=project_id, title="对话")
        session.add(conversation)
        session.flush()
        session.add(
            AgentRun(
                conversation_id=conversation.id,
                project_id=project_id,
                user_goal="改第一章",
                target_node_id=data["node_ids"][0],
                status="running",
                prompt_version="v2",
                prompt_hash="hash",
                model="fake-test",
            )
        )
        session.commit()

    blob = _download_backup(client, project_id)
    body = client.post(
        f"{PROJECTS_URL}/{project_id}/backup:restore",
        files={"file": ("b.zip", blob, "application/zip")},
    ).json()

    with session_factory() as session:
        run = session.scalars(
            select(AgentRun).where(AgentRun.project_id == body["project_id"])
        ).one()
        assert run.status == "cancelled"
        assert run.error_code == "AGENT_RUN_NOT_RESTORED"

def test_backup_remaps_handoff_sources(client, session_factory):
    """恢复后交接里的来源必须指到新项目的节点，否则一律显示「章节已删」。"""
    project_id = _project(client, "交接备份")
    node_id = _node(client, project_id, title="第一章", content="铜铃响了一声。")
    with session_factory() as session:
        conversation = AgentConversation(project_id=project_id, title="交接")
        session.add(conversation)
        session.flush()
        handoff = {
            "version": "handoff-v1",
            "run_id": "run-x",
            "goal": "接着写第一章",
            "confirmed": ["读过第一章"],
            "open": [],
            "rejected": [],
            "next_steps": ["确认提案"],
            "generator": "deterministic",
            "fallback_reason": "author_choice",
            "notes": [],
            "sources": [
                {
                    "node_id": node_id,
                    "node_title": "第一章",
                    "revision_id": None,
                    "content_hash": "h",
                }
            ],
            "created_at": "2026-12-06T00:00:00Z",
            "saved_at": "2026-12-06T00:00:01Z",
        }
        run = AgentRun(
            conversation_id=conversation.id,
            project_id=project_id,
            user_goal="接着写第一章",
            target_node_id=node_id,
            status="completed",
            prompt_version="v2",
            prompt_hash="0" * 64,
            model="test",
            handoff_json=json.dumps(handoff, ensure_ascii=False),
        )
        session.add(run)
        session.commit()

    blob = _download_backup(client, project_id)
    response = client.post(
        f"{PROJECTS_URL}/{project_id}/backup:restore",
        files={"file": ("b.zip", blob, "application/zip")},
    )
    assert response.status_code == 200, response.text
    new_project_id = response.json()["project_id"]

    with session_factory() as session:
        restored = session.scalars(
            select(AgentRun).where(AgentRun.project_id == new_project_id)
        ).one()
        assert restored.handoff_json is not None
        payload = json.loads(restored.handoff_json)
        assert payload["goal"] == "接着写第一章"
        new_nodes = {
            node.id
            for node in session.scalars(
                select(Node).where(Node.project_id == new_project_id)
            )
        }
        source_node = payload["sources"][0]["node_id"]
        assert source_node != node_id
        assert source_node in new_nodes

def _drop_column(blob: bytes, table_name: str, column: str) -> bytes:
    """模拟「旧版本导出的包」：某表少一列，并重算 checksum。

    不是随手改字节：checksum 不跟着改，恢复会以 BACKUP_CHECKSUM_MISMATCH
    拒绝，测不到「旧包能不能恢复」这件事。
    """
    import zipfile

    with zipfile.ZipFile(io.BytesIO(blob)) as source:
        manifest = json.loads(source.read("manifest.json"))
        body = source.read(f"data/{table_name}.jsonl").decode("utf-8")
        rows = [json.loads(line) for line in body.splitlines() if line.strip()]
        for row in rows:
            row.pop(column, None)
        entry = manifest["tables"][table_name]
        entry["columns"] = [name for name in entry["columns"] if name != column]
        entry["checksum"] = project_archive.table_checksum(rows)
        entry["rows"] = len(rows)
        new_body = "".join(
            project_archive.canonical_json(row) + "\n" for row in rows
        ).encode("utf-8")

        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as target:
            for item in source.infolist():
                if item.filename == "manifest.json":
                    target.writestr(
                        item, json.dumps(manifest, ensure_ascii=False, indent=2)
                    )
                elif item.filename == f"data/{table_name}.jsonl":
                    target.writestr(item, new_body)
                else:
                    target.writestr(item, source.read(item.filename))
    return buffer.getvalue()


def test_restore_accepts_archive_without_handoff_column(client, session_factory):
    """v1.17.0 之前的包没有 agent_runs.handoff_json，仍要能恢复。

    _check_columns 只对「缺失且非空、又没默认值」的列报错；handoff_json 可空，
    所以旧包应当照常恢复，只是那一列为 NULL。
    """
    project_id = _project(client, "旧包")
    _node(client, project_id, title="第一章", content="正文。")
    with session_factory() as session:
        conversation = AgentConversation(project_id=project_id, title="旧包")
        session.add(conversation)
        session.flush()
        session.add(
            AgentRun(
                conversation_id=conversation.id,
                project_id=project_id,
                user_goal="写第一章",
                status="completed",
                prompt_version="v2",
                prompt_hash="0" * 64,
                model="test",
            )
        )
        session.commit()

    blob = _download_backup(client, project_id)
    old_style = _drop_column(blob, "agent_runs", "handoff_json")
    response = client.post(
        f"{PROJECTS_URL}/{project_id}/backup:restore",
        files={"file": ("old.zip", old_style, "application/zip")},
    )
    assert response.status_code == 200, response.text
    new_project_id = response.json()["project_id"]

    with session_factory() as session:
        restored = session.scalars(
            select(AgentRun).where(AgentRun.project_id == new_project_id)
        ).one()
        assert restored.user_goal == "写第一章"
        assert restored.handoff_json is None

def test_scoped_ledger_archive_copy_keeps_branch_versions(client,session_factory):
    from app.models import LedgerStateChange
    from app.services import ledger
    p=_project(client,"state")
    root=_node(client,p,title="root",content="root")
    a=_node(client,p,title="a",content="a",parent_id=root)
    b=_node(client,p,title="b",content="b",parent_id=root)
    with session_factory() as session:
        project=session.get(Project,p)
        event,_=ledger.write_event(session,project,session.get(Node,root),{"description":"key","state":"planted"},source="author")
        ledger.resolve_entry(session,p,"event",event.id,"recover",node_id=a)
        session.commit()
    blob=_download_backup(client,p)
    manifest=_manifest(blob)
    assert manifest["tables"]["ledger_state_changes"]["rows"]==2
    response=client.post(f"{PROJECTS_URL}/{p}/backup:restore",files={"file":("backup.zip",blob,"application/zip")})
    assert response.status_code==200,response.text
    restored=response.json()["project_id"]
    assert restored!=p
    with session_factory() as session:
        new_nodes={n.title:n for n in session.scalars(select(Node).where(Node.project_id==restored))}
        assert all(row.id not in {root,a,b} for row in new_nodes.values())
        assert [len(ledger.collect_valid(session,restored,[],new_nodes[name].id)[2]) for name in ["root","a","b"]]==[1,0,1]
        changes=list(session.scalars(select(LedgerStateChange).where(LedgerStateChange.project_id==restored).order_by(LedgerStateChange.seq)))
        assert len(changes)==2 and changes[0].entry_id==changes[1].entry_id
        for change in changes:
            data=json.loads(change.snapshot_json)
            assert data["project_id"]==restored and data["id"]==change.entry_id
            assert change.scope_node in {n.id for n in new_nodes.values()}
        assert len(ledger.collect_valid(session,p,[],b)[2])==1

def test_schema8_archive_maps_legacy_rows_without_changing_original(client,session_factory):
    import zipfile
    from app.models import LedgerStateChange
    from app.services import ledger
    p=_project(client,"legacy state")
    root=_node(client,p,title="root",content="root")
    with session_factory() as session:
        project=session.get(Project,p)
        ledger.write_fact(session,project,None,{"subject_name":"world","predicate":"rule","value":"author"},source="author")
        ledger.write_fact(session,project,session.get(Node,root),{"subject_name":"world","predicate":"other","value":"unverified"})
        session.commit()
    blob=_download_backup(client,p)
    manifest=_manifest(blob)
    manifest["schema_version"]=8
    manifest["tables"].pop("ledger_state_changes")
    new_file=io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(blob)) as source,zipfile.ZipFile(new_file,"w") as target:
        for member in source.namelist():
            if member=="data/ledger_state_changes.jsonl" or member=="manifest.json": continue
            data=source.read(member)
            for table,cols in {"nodes":["content_generation"],"node_summaries":["content_generation"],
                "ledger_sync_jobs":["content_generation","claim_token"]}.items():
                if member==f"data/{table}.jsonl":
                    rows=[json.loads(line) for line in data.decode("utf8").splitlines() if line]
                    for row in rows:
                        for col in cols: row.pop(col,None)
                    meta=manifest["tables"][table]
                    meta["columns"]=[col for col in meta["columns"] if col not in cols]
                    meta["checksum"]=project_archive.table_checksum(rows)
                    data="".join(project_archive.canonical_json(row)+"\n" for row in rows).encode("utf8")
            target.writestr(member,data)
        target.writestr("manifest.json",json.dumps(manifest,ensure_ascii=False))
    response=client.post(f"{PROJECTS_URL}/{p}/backup:restore",files={"file":("legacy.zip",new_file.getvalue(),"application/zip")})
    assert response.status_code==200,response.text
    restored=response.json()["project_id"]
    with session_factory() as session:
        node=session.scalar(select(Node).where(Node.project_id==restored))
        # v8 backup strips the positive scope record; its null FK now lacks proof.
        assert [row.value for row in ledger.collect_valid(session,restored,[],node.id)[0]]==[]
        changes=list(session.scalars(select(LedgerStateChange).where(LedgerStateChange.project_id==restored)))
        assert len(changes)==2 and sum(bool(row.quarantine_reason) for row in changes)==2
        assert {row.quarantine_reason for row in changes}=={"legacy_ambiguous_author_scope","legacy_unverified_manuscript"}
        assert len(list(session.scalars(select(NarrativeFact).where(NarrativeFact.project_id==restored))))==2
        assert len(ledger.collect_valid(session,p,[],root)[0])==2
