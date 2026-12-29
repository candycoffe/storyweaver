"""Storage service identity is durable and only exposed to verified users."""
from fastapi.testclient import TestClient
from app.config import get_settings
from app.main import app
from app.models import AppConfig


def test_local_storage_instance_stable(client,db_session):
    a=client.get("/api/v1/auth/me").json()
    b=client.get("/api/v1/auth/me").json()
    assert a["auth_mode"]=="local" and a["user"]["id"]=="local"
    assert a["storage_instance"]==b["storage_instance"]
    assert len(a["storage_instance"])==32
    assert db_session.get(AppConfig,"browser_storage_instance:v1").value==a["storage_instance"]


def test_verified_accounts_same_deployment_different_ids(client,session_factory,monkeypatch):
    monkeypatch.setenv("STORYWEAVER_AUTH_MODE","multi_user")
    get_settings.cache_clear()
    import app.auth_guard as guard
    monkeypatch.setattr(guard,"session_factory",session_factory)
    try:
        assert client.get("/api/v1/auth/me").json()["storage_instance"] is None
        alice,bob=TestClient(app),TestClient(app)
        for who,name in [(alice,"storage-a"),(bob,"storage-b")]:
            assert who.post("/api/v1/auth/register",json={"username":name,"password":"testpassword"}).status_code==201
        a=alice.get("/api/v1/auth/me").json(); b=bob.get("/api/v1/auth/me").json()
        assert a["storage_instance"]==b["storage_instance"]
        assert a["user"]["id"]!=b["user"]["id"]
        assert alice.post("/api/v1/auth/logout").status_code==204
        assert alice.get("/api/v1/auth/me").json()["storage_instance"] is None
    finally:
        get_settings.cache_clear()