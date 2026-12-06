"""方案 §9.3 附件治理：参考图删除入口 + 孤儿附件「先预览、再确认」清理。

两组不变量是这批测试的重点：

1. **删一张图不能动到别的文件**——同卡其他参考图、别的卡、别的项目的文件
   都必须原样在磁盘上。
2. **清理必须先预览、再确认，并且只删预览里勾选的那几条**——预览之后重新
   被引用的文件一律跳过；没列到的孤儿不动。
"""

from __future__ import annotations

import json
from pathlib import Path, PurePosixPath
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.routers import settings as settings_router
from app.services import attachments, project_archive

PROJECTS_URL = "/api/v1/projects"
PNG = b"\x89PNG-fake-bytes"


@pytest.fixture()
def uploads(monkeypatch, tmp_path: Path) -> Path:
    """把上传目录指到临时目录：上传端点与附件服务必须指向同一处。"""

    def _settings() -> SimpleNamespace:
        return SimpleNamespace(upload_dir=str(tmp_path))

    monkeypatch.setattr(settings_router, "get_settings", _settings)
    monkeypatch.setattr(attachments, "get_settings", _settings)
    return tmp_path


def _project(client: TestClient, title: str = "附件治理") -> str:
    response = client.post(PROJECTS_URL, json={"title": title})
    assert response.status_code == 201, response.text
    return response.json()["id"]


def _item(client: TestClient, project_id: str, name: str = "林默") -> dict:
    response = client.post(
        f"{PROJECTS_URL}/{project_id}/setting-items",
        json={"type": "character", "name": name},
    )
    assert response.status_code == 201, response.text
    return response.json()


def _upload(client: TestClient, item_id: str, name: str = "front.png") -> dict:
    response = client.post(
        f"/api/v1/setting-items/{item_id}/references",
        files={"file": (name, PNG, "image/png")},
    )
    assert response.status_code == 201, response.text
    return response.json()


def _filename(reference: dict) -> str:
    return PurePosixPath(reference["path"]).name


def _disk_path(uploads: Path, project_id: str, reference: dict) -> Path:
    return uploads / project_id / PurePosixPath(reference["path"]).parts[-2] / _filename(reference)


def _add_shot(
    session: Session,
    project_id: str,
    order_index: int,
    bindings: list[dict],
    *,
    approved_at: str | None = None,
) -> str:
    from app.models import Shot

    shot = Shot(
        project_id=project_id,
        order_index=order_index,
        reference_bindings_json=json.dumps(bindings, ensure_ascii=False),
        approved_at=approved_at,
    )
    session.add(shot)
    session.commit()
    return shot.id


# --- 参考图删除 -----------------------------------------------------------


def test_delete_reference_removes_row_and_file_only(
    client: TestClient, uploads: Path
) -> None:
    """删一张图：JSON 引用与磁盘文件都消失，同卡另一张与别的卡都不受影响。"""
    project_id = _project(client)
    item = _item(client, project_id)
    other_item = _item(client, project_id, name="旧书店")
    with_a = _upload(client, item["id"], "a.png")
    with_b = _upload(client, item["id"], "b.png")
    other = _upload(client, other_item["id"], "scene.png")

    ref_a, ref_b = with_b["reference_images"][0], with_b["reference_images"][1]
    path_a = _disk_path(uploads, project_id, ref_a)
    path_b = _disk_path(uploads, project_id, ref_b)
    path_other = _disk_path(uploads, project_id, other["reference_images"][0])
    assert path_a.is_file() and path_b.is_file() and path_other.is_file()

    response = client.delete(
        f"/api/v1/setting-items/{item['id']}/references/{_filename(ref_a)}"
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["removed_file"] is True
    assert body["unbound_shots"] == []
    assert [image["path"] for image in body["item"]["reference_images"]] == [ref_b["path"]]

    assert not path_a.exists()
    assert path_b.is_file(), "同卡另一张参考图不能被顺手删掉"
    assert path_other.is_file(), "别的设定卡的参考图不能被删"
    # 落库结果与响应一致（不能只改响应）。
    listed = client.get(f"{PROJECTS_URL}/{project_id}/setting-items").json()["items"]
    stored = next(row for row in listed if row["id"] == item["id"])
    assert [image["path"] for image in stored["reference_images"]] == [ref_b["path"]]
    assert with_a["id"] == item["id"]


def test_delete_reference_rejects_unknown_and_illegal_filename(
    client: TestClient, uploads: Path
) -> None:
    project_id = _project(client)
    item = _item(client, project_id)
    uploaded = _upload(client, item["id"])
    reference = uploaded["reference_images"][0]

    missing = client.delete(
        f"/api/v1/setting-items/{item['id']}/references/not-there.png"
    )
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "REFERENCE_NOT_FOUND"

    # 端点自己的校验：路径分隔符与 `..` 一律拒绝，不给「拿文件名当路径」留口子。
    for bad in ("%2e%2e", "back\\slash.png"):
        response = client.delete(
            f"/api/v1/setting-items/{item['id']}/references/{bad}"
        )
        assert response.status_code == 422, (bad, response.status_code)
        assert response.json()["error"]["code"] == "INVALID_FILENAME"

    # 多一段路径匹配不到本端点；不在卡上的文件名是 404。两种都不该删任何东西。
    assert (
        client.delete(
            f"/api/v1/setting-items/{item['id']}/references/a/b.png"
        ).status_code
        >= 400
    )
    assert (
        client.delete(
            f"/api/v1/setting-items/{item['id']}/references/with space.png"
        ).status_code
        == 404
    )

    assert _disk_path(uploads, project_id, reference).is_file()
    listed = client.get(f"{PROJECTS_URL}/{project_id}/setting-items").json()["items"]
    assert len(listed[0]["reference_images"]) == 1


def test_dotdot_in_url_is_collapsed_before_it_reaches_the_endpoint(
    client: TestClient, uploads: Path
) -> None:
    """`..` 在请求发出前就被 HTTP 客户端折叠成「删除整张卡」。

    服务端收不到 `..`，端点自己的文件名校验拦不住这一条——它等价于调用
    `DELETE /setting-items/{id}`，不是提权，但很反直觉。前端因此必须对
    文件名做 `encodeURIComponent`；本站生成的文件名是 uuid+后缀，不含
    路径分隔符，正常流程碰不到。留这条断言是为了以后改路由时有人看得见。
    """
    project_id = _project(client)
    item = _item(client, project_id)
    reference = _upload(client, item["id"])["reference_images"][0]

    response = client.delete(f"/api/v1/setting-items/{item['id']}/references/..")
    assert response.status_code == 204
    assert client.get(f"{PROJECTS_URL}/{project_id}/setting-items").json()["items"] == []
    # 卡片没了，磁盘文件还在——它现在是一个孤儿，正好由清理流程接手。
    assert _disk_path(uploads, project_id, reference).is_file()


def test_delete_external_reference_keeps_disk_untouched(
    client: TestClient, uploads: Path
) -> None:
    """外部 URL 不是本站上传：只清引用，`removed_file` 为假，不碰磁盘。"""
    project_id = _project(client)
    response = client.post(
        f"{PROJECTS_URL}/{project_id}/setting-items",
        json={
            "type": "scene",
            "name": "码头",
            "reference_images": [
                {
                    "path": "https://example.com/harbor.png",
                    "name": "harbor.png",
                    "uploaded_at": "2026-12-06T00:00:00Z",
                }
            ],
        },
    )
    assert response.status_code == 201, response.text
    item = response.json()

    deleted = client.delete(
        f"/api/v1/setting-items/{item['id']}/references/harbor.png"
    )
    assert deleted.status_code == 200, deleted.text
    assert deleted.json()["removed_file"] is False
    assert deleted.json()["item"]["reference_images"] == []


def test_delete_reference_never_touches_another_items_file(
    client: TestClient, uploads: Path
) -> None:
    """卡上存着别的卡的路径时：只清这张卡的引用，不动那个文件。

    归一化只取后两段，脏数据下会指到本项目里同名的另一个文件；
    磁盘删除因此必须先确认路径落在本卡目录下。
    """
    project_id = _project(client)
    owner = _item(client, project_id, name="旧书店")
    holder = _item(client, project_id, name="林默")
    owned = _upload(client, owner["id"], "shared.png")["reference_images"][0]
    client.patch(
        f"/api/v1/setting-items/{holder['id']}",
        json={"reference_images": [owned]},
    )
    path = _disk_path(uploads, project_id, owned)
    assert path.is_file()

    response = client.delete(
        f"/api/v1/setting-items/{holder['id']}/references/{_filename(owned)}"
    )
    assert response.status_code == 200, response.text
    assert response.json()["removed_file"] is False
    assert response.json()["item"]["reference_images"] == []
    assert path.is_file(), "别的卡的参考图不能被这张卡的删除操作删掉"
    listed = client.get(f"{PROJECTS_URL}/{project_id}/setting-items").json()["items"]
    owner_row = next(row for row in listed if row["id"] == owner["id"])
    assert len(owner_row["reference_images"]) == 1


def test_delete_reference_blocked_while_shots_bind_it(
    client: TestClient, db_session: Session, uploads: Path
) -> None:
    """默认拒绝：分镜贴图顺序是交付内容，删图不能顺手改它。"""
    project_id = _project(client)
    item = _item(client, project_id)
    uploaded = _upload(client, item["id"])
    reference = uploaded["reference_images"][0]
    shot_id = _add_shot(
        db_session,
        project_id,
        0,
        [{"setting_item_id": item["id"], "image": reference["path"], "order": 1}],
    )

    response = client.delete(
        f"/api/v1/setting-items/{item['id']}/references/{_filename(reference)}"
    )
    assert response.status_code == 409, response.text
    error = response.json()["error"]
    assert error["code"] == "REFERENCE_IN_USE"
    assert error["shots"] == [{"id": shot_id, "order_index": 0}]
    # 拒绝时什么都不该改。
    assert _disk_path(uploads, project_id, reference).is_file()
    listed = client.get(f"{PROJECTS_URL}/{project_id}/setting-items").json()["items"]
    assert len(listed[0]["reference_images"]) == 1


def test_force_delete_unbinds_shots_and_renumbers_order(
    client: TestClient, db_session: Session, uploads: Path
) -> None:
    project_id = _project(client)
    item = _item(client, project_id)
    first = _upload(client, item["id"], "a.png")["reference_images"][0]
    second = _upload(client, item["id"], "b.png")["reference_images"][1]
    shot_id = _add_shot(
        db_session,
        project_id,
        0,
        [
            {"setting_item_id": item["id"], "image": first["path"], "order": 1},
            {"setting_item_id": item["id"], "image": second["path"], "order": 2},
        ],
    )

    response = client.delete(
        f"/api/v1/setting-items/{item['id']}/references/{_filename(first)}",
        params={"force": "true"},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["unbound_shots"] == [{"id": shot_id, "order_index": 0}]

    shot = client.get(f"{PROJECTS_URL}/{project_id}/shots").json()["items"][0]
    assert [binding["image"] for binding in shot["reference_bindings"]] == [second["path"]]
    # 贴图顺序不能留空洞：交接包按 1、2、3 贴。
    assert shot["reference_bindings"][0]["order"] == 1
    assert not _disk_path(uploads, project_id, first).exists()


def test_force_delete_refuses_locked_shot(
    client: TestClient, db_session: Session, uploads: Path
) -> None:
    project_id = _project(client)
    item = _item(client, project_id)
    reference = _upload(client, item["id"])["reference_images"][0]
    _add_shot(
        db_session,
        project_id,
        0,
        [{"setting_item_id": item["id"], "image": reference["path"], "order": 1}],
        approved_at="2026-12-06T00:00:00Z",
    )

    response = client.delete(
        f"/api/v1/setting-items/{item['id']}/references/{_filename(reference)}",
        params={"force": "true"},
    )
    assert response.status_code == 409, response.text
    assert response.json()["error"]["code"] == "SHOT_LOCKED"
    assert _disk_path(uploads, project_id, reference).is_file()


# --- 孤儿预览与确认清理 ---------------------------------------------------


def _seed_orphan(uploads: Path, project_id: str, item_id: str, name: str) -> str:
    directory = uploads / project_id / item_id
    directory.mkdir(parents=True, exist_ok=True)
    (directory / name).write_bytes(PNG)
    return f"{item_id}/{name}"


def test_preview_lists_orphans_and_changes_nothing(
    client: TestClient, uploads: Path
) -> None:
    project_id = _project(client)
    item = _item(client, project_id)
    reference = _upload(client, item["id"])["reference_images"][0]
    orphan = _seed_orphan(uploads, project_id, item["id"], "stray.png")
    # 引用还在、文件没了：这是数据缺口，不是垃圾。
    missing_relative = f"{item['id']}/gone.png"
    client.patch(
        f"/api/v1/setting-items/{item['id']}",
        json={
            "reference_images": [
                reference,
                {
                    "path": f"/uploads/{project_id}/{missing_relative}",
                    "name": "gone.png",
                    "uploaded_at": "2026-12-06T00:00:00Z",
                },
            ]
        },
    )

    response = client.get(f"{PROJECTS_URL}/{project_id}/attachments:orphans")
    assert response.status_code == 200, response.text
    body = response.json()
    assert [entry["path"] for entry in body["orphans"]] == [orphan]
    assert body["orphan_bytes"] == len(PNG)
    assert body["files"] == 2
    assert body["referenced"] == 1
    assert body["missing"] == [missing_relative]

    # 预览是只读的。
    assert (uploads / project_id / orphan).is_file()
    assert _disk_path(uploads, project_id, reference).is_file()


def test_cleanup_requires_confirmation(
    client: TestClient, uploads: Path
) -> None:
    project_id = _project(client)
    item = _item(client, project_id)
    orphan = _seed_orphan(uploads, project_id, item["id"], "stray.png")

    response = client.post(
        f"{PROJECTS_URL}/{project_id}/attachments:orphans:cleanup",
        json={"paths": [orphan]},
    )
    assert response.status_code == 400, response.text
    assert response.json()["error"]["code"] == "CONFIRMATION_REQUIRED"
    assert (uploads / project_id / orphan).is_file()


def test_cleanup_deletes_only_listed_paths(
    client: TestClient, uploads: Path
) -> None:
    project_id = _project(client)
    item = _item(client, project_id)
    reference = _upload(client, item["id"])["reference_images"][0]
    listed = _seed_orphan(uploads, project_id, item["id"], "listed.png")
    unlisted = _seed_orphan(uploads, project_id, item["id"], "unlisted.png")

    response = client.post(
        f"{PROJECTS_URL}/{project_id}/attachments:orphans:cleanup",
        json={"paths": [listed], "confirm": True},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["deleted"] == [listed]
    assert body["skipped"] == []
    assert body["freed_bytes"] == len(PNG)


# --- R7：删除项目要收掉磁盘附件（方案 §9.3） -------------------------------


@pytest.fixture()
def uploads_root(monkeypatch, tmp_path: Path) -> Path:
    """上传根目录固定在 `tmp_path/uploads`：备份目录因此落在 `tmp_path/backups`。

    和上面的 `uploads` 夹具分开，是为了让「自动备份目录」有确定位置，
    从而能断言删除项目不会把备份一起带走。
    """
    root = tmp_path / "uploads"
    root.mkdir()
    (tmp_path / "backups").mkdir()

    def _settings() -> SimpleNamespace:
        return SimpleNamespace(upload_dir=str(root))

    monkeypatch.setattr(settings_router, "get_settings", _settings)
    monkeypatch.setattr(attachments, "get_settings", _settings)
    return root


def test_delete_project_removes_upload_dir(
    client: TestClient, uploads_root: Path
) -> None:
    project_id = _project(client)
    item = _item(client, project_id)
    _upload(client, item["id"])
    project_dir = uploads_root / project_id
    assert project_dir.is_dir()
    assert any(path.is_file() for path in project_dir.rglob("*"))

    response = client.delete(f"{PROJECTS_URL}/{project_id}")
    assert response.status_code == 204, response.text
    # 数据库与磁盘两边都要干净：项目删了却留一整棵附件目录，就是没人认领的孤儿。
    assert client.get(f"{PROJECTS_URL}/{project_id}").status_code == 404
    assert not project_dir.exists()


def test_delete_project_keeps_other_projects_and_backups(
    client: TestClient, uploads_root: Path, tmp_path: Path
) -> None:
    kept = _project(client, "保留")
    dropped = _project(client, "删除")
    _upload(client, _item(client, kept)["id"], "keep.png")
    _upload(client, _item(client, dropped)["id"], "drop.png")
    backup_dir = tmp_path / "backups" / dropped
    backup_dir.mkdir(parents=True)
    (backup_dir / "auto.zip").write_bytes(b"PK\x03\x04")

    response = client.delete(f"{PROJECTS_URL}/{dropped}")
    assert response.status_code == 204, response.text
    assert (uploads_root / kept).is_dir()
    assert not (uploads_root / dropped).exists()
    # 自动备份是删掉项目后唯一的找回途径，不能跟着项目一起没。
    assert (backup_dir / "auto.zip").is_file()


def test_delete_project_survives_disk_cleanup_failure(
    client: TestClient, uploads_root: Path, monkeypatch
) -> None:
    project_id = _project(client)
    _upload(client, _item(client, project_id)["id"])
    project_dir = uploads_root / project_id

    def _boom(*args, **kwargs):
        raise OSError("磁盘忙")

    monkeypatch.setattr(attachments, "shutil", SimpleNamespace(rmtree=_boom))
    response = client.delete(f"{PROJECTS_URL}/{project_id}")
    # 项目在数据库里已经删掉了：磁盘清理失败不该把删除卡住。
    assert response.status_code == 204, response.text
    assert client.get(f"{PROJECTS_URL}/{project_id}").status_code == 404
    # 文件留在磁盘上：它现在是孤儿，由孤儿清理兜底。
    assert project_dir.is_dir()


def test_remove_project_dir_refuses_unsafe_targets(
    client: TestClient, uploads_root: Path, tmp_path: Path
) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "keep.txt").write_text("x", encoding="utf-8")

    # 越界路径、嵌套路径、空 id 一律拒绝。
    assert attachments.remove_project_dir("..") is False
    assert attachments.remove_project_dir("a/b") is False
    assert attachments.remove_project_dir("a\\b") is False
    assert attachments.remove_project_dir("") is False
    assert attachments.remove_project_dir("没有这个项目") is False
    assert (outside / "keep.txt").is_file()


def test_remove_project_dir_refuses_symlink(
    client: TestClient, uploads_root: Path, tmp_path: Path
) -> None:
    target = tmp_path / "outside"
    target.mkdir()
    (target / "keep.txt").write_text("x", encoding="utf-8")
    link = uploads_root / "linked"
    try:
        link.symlink_to(target, target_is_directory=True)
    except OSError:
        pytest.skip("当前环境不允许创建软链接")

    assert attachments.remove_project_dir("linked") is False
    assert (target / "keep.txt").is_file()

    assert not (uploads / project_id / listed).exists()
    assert (uploads / project_id / unlisted).is_file(), "没勾选的孤儿不能顺手删"
    assert _disk_path(uploads, project_id, reference).is_file()


def test_cleanup_skips_file_referenced_after_preview(
    client: TestClient, uploads: Path
) -> None:
    """预览到执行之间被重新引用：执行时重算引用集，跳过它。"""
    project_id = _project(client)
    item = _item(client, project_id)
    orphan = _seed_orphan(uploads, project_id, item["id"], "rebound.png")
    preview = client.get(f"{PROJECTS_URL}/{project_id}/attachments:orphans").json()
    assert [entry["path"] for entry in preview["orphans"]] == [orphan]

    client.patch(
        f"/api/v1/setting-items/{item['id']}",
        json={
            "reference_images": [
                {
                    "path": f"/uploads/{project_id}/{orphan}",
                    "name": "rebound.png",
                    "uploaded_at": "2026-12-06T00:00:00Z",
                }
            ]
        },
    )

    response = client.post(
        f"{PROJECTS_URL}/{project_id}/attachments:orphans:cleanup",
        json={"paths": [orphan], "confirm": True},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["deleted"] == []
    assert body["skipped"] == [{"path": orphan, "reason": "NOW_REFERENCED"}]
    assert (uploads / project_id / orphan).is_file()


def test_cleanup_rejects_paths_outside_project(
    client: TestClient, uploads: Path
) -> None:
    project_id = _project(client)
    other_id = _project(client, title="别的项目")
    item = _item(client, project_id)
    _seed_orphan(uploads, project_id, item["id"], "stray.png")
    outside = uploads / other_id / "someone-else"
    outside.mkdir(parents=True, exist_ok=True)
    (outside / "keep.png").write_bytes(PNG)
    sibling = uploads / "sibling.png"
    sibling.write_bytes(PNG)

    response = client.post(
        f"{PROJECTS_URL}/{project_id}/attachments:orphans:cleanup",
        json={
            "paths": [
                f"../{other_id}/someone-else/keep.png",
                "../sibling.png",
                str(sibling),
                "no-such-file.png",
            ],
            "confirm": True,
        },
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["deleted"] == []
    reasons = {entry["path"]: entry["reason"] for entry in body["skipped"]}
    assert reasons[f"../{other_id}/someone-else/keep.png"] == "OUTSIDE_PROJECT"
    assert reasons["../sibling.png"] == "OUTSIDE_PROJECT"
    assert reasons[str(sibling)] == "OUTSIDE_PROJECT"
    assert reasons["no-such-file.png"] == "NOT_FOUND"
    assert (outside / "keep.png").is_file()
    assert sibling.is_file()


def test_cleanup_prunes_empty_directories(
    client: TestClient, uploads: Path
) -> None:
    project_id = _project(client)
    item = _item(client, project_id)
    orphan = _seed_orphan(uploads, project_id, item["id"], "only.png")

    response = client.post(
        f"{PROJECTS_URL}/{project_id}/attachments:orphans:cleanup",
        json={"paths": [orphan], "confirm": True},
    )
    assert response.status_code == 200, response.text
    assert not (uploads / project_id / item["id"]).exists()
    assert uploads.is_dir(), "上传根目录本身不能被收掉"


def test_orphan_endpoints_404_for_unknown_project(client: TestClient) -> None:
    assert client.get("/api/v1/projects/nope/attachments:orphans").status_code == 404
    cleanup = client.post(
        "/api/v1/projects/nope/attachments:orphans:cleanup",
        json={"paths": [], "confirm": True},
    )
    assert cleanup.status_code == 404


# --- 与备份的引用判定必须一致 ---------------------------------------------


def test_reference_normalization_matches_archive() -> None:
    """清理与备份对「什么算被引用」的判断必须一模一样。

    两边漂移的后果很具体：备份按引用打包、清理按引用删除，一边多认一条，
    另一边的文件就会被静默删掉或静默漏备份。
    """
    samples = [
        "/uploads/p1/i1/a.png",
        "uploads/p1/i1/b.png",
        "/uploads/p1/i1/nested/c.png",
        "/uploads/p1/only.png",
        "https://example.com/x.png",
        "",
    ]
    tables = {
        "setting_items": [
            {"reference_images_json": json.dumps([{"path": value} for value in samples])}
        ],
        "shots": [],
    }
    expected = project_archive._referenced_attachment_paths(tables)
    mine = {
        value
        for value in (attachments.normalize_reference(sample) for sample in samples)
        if value
    }
    assert mine == expected
    assert mine == {"i1/a.png", "i1/b.png", "nested/c.png"}
