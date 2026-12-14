"""V2 多用户：注册 / 登录 / 游客 / 归属隔离 / 管理员端点 / 站点开关。"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

from app.config import get_settings
from app.main import app
from app.services import accounts


@pytest.fixture()
def multi_user(monkeypatch: pytest.MonkeyPatch, session_factory: sessionmaker):
    """把 auth_mode 切到 multi_user，并让守卫用临时库。"""
    monkeypatch.setenv("STORYWEAVER_AUTH_MODE", "multi_user")
    get_settings.cache_clear()
    import app.auth_guard as guard

    monkeypatch.setattr(guard, "session_factory", session_factory)
    try:
        yield
    finally:
        get_settings.cache_clear()


def _bootstrap_admin(session_factory: sessionmaker) -> None:
    with session_factory() as session:
        accounts.bootstrap(session)


def _login(client: TestClient, username: str = "admin", password: str = "admin123"):
    return client.post(
        "/api/v1/auth/login", json={"username": username, "password": password}
    )


def _register(client: TestClient, username: str, password: str = "secret123"):
    return client.post(
        "/api/v1/auth/register",
        json={"username": username, "password": password},
    )


def _new_client() -> TestClient:
    return TestClient(app)


def test_register_login_me_and_isolation(client, multi_user, session_factory):
    alice = _new_client()
    res = _register(alice, "Alice")
    assert res.status_code == 201, res.text
    assert res.json()["role"] == "member"

    me = alice.get("/api/v1/auth/me").json()
    assert me["auth_mode"] == "multi_user"
    assert me["user"]["username"] == "alice"

    created = alice.post("/api/v1/projects", json={"title": "爱丽丝的项目"})
    assert created.status_code == 201, created.text
    alice_project = created.json()["id"]
    assert alice.get("/api/v1/projects").json()["total"] == 1

    bob = _new_client()
    assert _register(bob, "bob").status_code == 201
    assert bob.get("/api/v1/projects").json()["total"] == 0
    # 知道 id 也读不到别人的项目（守卫返回 404，不泄露存在性）
    chapter = alice.post(f"/api/v1/projects/{alice_project}/nodes", json={
        "title": "开场", "summary": "事件", "content": "正文"
    }).json()["id"]
    assert alice.get(f"/api/v1/nodes/{chapter}").json()["content"] == "正文"
    assert bob.get(f"/api/v1/nodes/{chapter}").status_code == 404
    assert bob.get(f"/api/v1/projects/{alice_project}/tree?include_content=false").status_code == 404
    assert bob.get(f"/api/v1/projects/{alice_project}").status_code == 404
    assert bob.patch(
        f"/api/v1/projects/{alice_project}", json={"title": "改名"}
    ).status_code == 404
    assert bob.delete(f"/api/v1/projects/{alice_project}").status_code == 404


def test_anonymous_is_rejected(client, multi_user):
    anonymous = _new_client()
    assert anonymous.get("/api/v1/projects").status_code == 401
    assert anonymous.post("/api/v1/projects", json={"title": "x"}).status_code == 401


def test_guest_login_creates_separate_space(client, multi_user):
    guest = _new_client()
    res = guest.post("/api/v1/auth/guest")
    assert res.status_code == 200, res.text
    assert res.json()["role"] == "guest"
    assert guest.post("/api/v1/projects", json={"title": "游客项目"}).status_code == 201
    assert guest.get("/api/v1/projects").json()["total"] == 1

    owner = _new_client()
    assert _register(owner, "owner").status_code == 201
    assert owner.get("/api/v1/projects").json()["total"] == 0


def test_admin_manages_users_projects_and_site(client, multi_user, session_factory):
    _bootstrap_admin(session_factory)
    admin = _new_client()
    assert _login(admin).status_code == 200

    member = _new_client()
    assert _register(member, "carol").status_code == 201
    project_id = member.post(
        "/api/v1/projects", json={"title": "卡罗尔的书"}
    ).json()["id"]

    users = admin.get("/api/v1/admin/users").json()
    by_name = {user["username"]: user for user in users}
    assert by_name["admin"]["role"] == "admin"
    assert by_name["carol"]["project_count"] == 1

    projects = admin.get("/api/v1/admin/projects").json()
    assert any(item["id"] == project_id and item["owner_username"] == "carol" for item in projects)

    # 管理员可以看别人的项目（管理页点进去）
    assert admin.get(f"/api/v1/projects/{project_id}").status_code == 200

    # 停用账号：既有会话立即失效
    carol_id = by_name["carol"]["id"]
    assert admin.patch(
        f"/api/v1/admin/users/{carol_id}", json={"status": "disabled"}
    ).status_code == 200
    assert member.get("/api/v1/auth/me").json()["user"] is None
    assert member.get("/api/v1/projects").status_code == 401
    admin.patch(f"/api/v1/admin/users/{carol_id}", json={"status": "active"})

    # 重置密码：旧会话被撤销，新密码可登录
    admin.patch(f"/api/v1/admin/users/{carol_id}", json={"password": "newpass123"})
    assert member.get("/api/v1/projects").status_code == 401
    fresh = _new_client()
    assert _login(fresh, "carol", "newpass123").status_code == 200

    # 项目转交
    guest = _new_client()
    guest.post("/api/v1/auth/guest")
    guest_id = guest.get("/api/v1/auth/me").json()["user"]["id"]
    moved = admin.post(
        f"/api/v1/admin/projects/{project_id}/transfer", json={"user_id": guest_id}
    )
    assert moved.status_code == 200
    assert moved.json()["owner_username"].startswith("guest-")
    assert fresh.get(f"/api/v1/projects/{project_id}").status_code == 404
    assert guest.get(f"/api/v1/projects/{project_id}").status_code == 200

    # 站点开关
    site = admin.get("/api/v1/admin/site").json()
    assert site["registration_enabled"] is True
    assert admin.put(
        "/api/v1/admin/site",
        json={"registration_enabled": False, "guest_enabled": False},
    ).status_code == 200
    blocked = _new_client()
    assert _register(blocked, "dave").status_code == 403
    assert blocked.post("/api/v1/auth/guest").status_code == 403


def test_admin_cannot_delete_or_demote_self(client, multi_user, session_factory):
    _bootstrap_admin(session_factory)
    admin = _new_client()
    _login(admin)
    own_id = admin.get("/api/v1/auth/me").json()["user"]["id"]
    assert admin.delete(f"/api/v1/admin/users/{own_id}").status_code == 422
    assert admin.patch(
        f"/api/v1/admin/users/{own_id}", json={"role": "member"}
    ).status_code == 422


def test_delete_user_keeps_projects_under_admin(client, multi_user, session_factory):
    _bootstrap_admin(session_factory)
    admin = _new_client()
    _login(admin)

    member = _new_client()
    _register(member, "erin")
    project_id = member.post("/api/v1/projects", json={"title": "艾琳的书"}).json()["id"]
    member_id = member.get("/api/v1/auth/me").json()["user"]["id"]

    assert admin.delete(f"/api/v1/admin/users/{member_id}").status_code == 204
    assert member.get("/api/v1/projects").status_code == 401
    # 项目没有跟着消失，而是转给了管理员
    assert admin.get(f"/api/v1/projects/{project_id}").status_code == 200
    assert admin.get("/api/v1/projects").json()["total"] == 1


def test_local_mode_requires_no_login(client):
    """auth_mode=local（默认）：/auth/me 返回本地管理员，项目可直接使用。"""
    me = client.get("/api/v1/auth/me").json()
    assert me["auth_mode"] == "local"
    assert me["user"]["role"] == "admin"
    assert client.post("/api/v1/projects", json={"title": "本地项目"}).status_code == 201
    assert client.get("/api/v1/projects").json()["total"] == 1
