"""Synthetic Fake-provider visual setting preview and compare-and-swap tests."""
from fastapi.testclient import TestClient
from app.config import get_settings
from app.main import app


def fixture(client):
    project = client.post("/api/v1/projects", json={"title":"anonymous fixture"}).json()["id"]
    response = client.post(f"/api/v1/projects/{project}/setting-items", json={
        "type":"character", "name":"anonymous", "description":"old", "appearance":"old look",
        "traits":{"aliases":["old alias"],"age":"20"}, "tags":["old tag"],
        "reference_images":[{"path":"/uploads/sample.png","name":"synthetic","uploaded_at":"2026-01-01T00:00:00Z"}],
        "lock_words":[{"id":"lock-test","label":"test","words":"red coat","controls":["clothing"]}],
    })
    assert response.status_code == 201, response.text
    return project, response.json()


def read(client, project):
    return client.get(f"/api/v1/projects/{project}/setting-items").json()["items"][0]


def url(item):
    return f"/api/v1/setting-items/{item['id']}"


def preview(client, item):
    result = client.post(url(item)+"/generate", json={"preview":True})
    assert result.status_code == 200, result.text
    return result.json()


def apply(client,item,fingerprint,fields,undo=False):
    return client.post(url(item)+"/apply-preview",json={"base_fingerprint":fingerprint,"fields":fields,"undo":undo})


def test_preview_cancel_selective_adoption_undo_and_invariants(client):
    project, old = fixture(client)
    first = preview(client, old)
    assert first["preview"] and first["base_item"] == old and read(client,project) == old
    assert first["item"]["description"] != old["description"]
    assert read(client,project) == old   # abandoning has no effect
    result = apply(client,old,first["base_fingerprint"],{
        key:first["item"][key] for key in ["description","traits","tags"]})
    assert result.status_code==200,result.text
    data=result.json()
    after=read(client,project)
    assert after["description"]!=old["description"] and after["appearance"]==old["appearance"]
    assert "old alias" in after["traits"]["aliases"] and "old tag" in after["tags"]
    for key in ["reference_images","lock_words","name","role"]:
        assert after[key]==old[key]
    undo=apply(client,old,data["fingerprint"],{
        key:data["previous_fields"][key] for key in ["description","traits","tags"]},True)
    assert undo.status_code==200,undo.text
    restored=read(client,project)
    # All original business fields still match exactly; revision is new
    # mutation metadata, like updated_at. Undo must never resurrect an old token.
    assert {k:v for k,v in restored.items() if k not in {"updated_at","revision"}} == {k:v for k,v in old.items() if k not in {"updated_at","revision"}}
    assert len({old["revision"],after["revision"],restored["revision"]})==3
    stale=client.patch(url(old),params={"expected_revision":old["revision"]},json={"description":"stale form"})
    assert stale.status_code==409 and stale.json()["error"]["code"]=="SETTING_STALE"
    assert read(client,project)==restored


def test_stale_preview_and_undo_rejected(client):
    project, item=fixture(client)
    first=preview(client,item)
    assert client.patch(url(item),json={"description":"concurrent manual edit"}).status_code==200
    assert apply(client,item,first["base_fingerprint"],{"description":"overwrite"}).status_code==409
    assert read(client,project)["description"]=="concurrent manual edit"
    second=preview(client,item)
    applied=apply(client,item,second["base_fingerprint"],{"description":second["item"]["description"]})
    assert applied.status_code==200,applied.text
    assert client.patch(url(item),json={"role":"new manual edit"}).status_code==200
    assert apply(client,item,applied.json()["fingerprint"],{"description":"old"},True).status_code==409
    assert read(client,project)["role"]=="new manual edit"


def test_cross_account_single_card_endpoints(client,session_factory,monkeypatch):
    monkeypatch.setenv("STORYWEAVER_AUTH_MODE","multi_user")
    get_settings.cache_clear()
    import app.auth_guard as guard
    monkeypatch.setattr(guard,"session_factory",session_factory)
    try:
        owner=TestClient(app); other=TestClient(app)
        for who,name in [(owner,"settingsowner"),(other,"settingsother")]:
            assert who.post("/api/v1/auth/register",json={"username":name,"password":"testpass123"}).status_code==201
        _,item=fixture(owner)
        p=preview(owner,item)
        assert other.post(url(item)+"/generate",json={"preview":True}).status_code==404
        assert apply(other,item,p["base_fingerprint"],{"description":"bad"}).status_code==404
        assert other.patch(url(item),json={"description":"bad"}).status_code==404
        assert other.delete(url(item)).status_code==404
        assert other.post(url(item)+"/references",files={"file":("fake.png",b"fake","image/png")}).status_code==404
        assert other.delete(url(item)+"/references/fake.png").status_code==404
    finally:
        get_settings.cache_clear()

def test_atomic_sql_predicate_rejects_interleaved_same_timestamp_edit(client,session_factory):
    import pytest
    from sqlalchemy import update
    from app.models import SettingItem
    from app.errors import AppError
    from app.routers import settings
    project,item=fixture(client)
    with session_factory() as first:
        snapshot=settings._snapshot(first.get(SettingItem,item["id"]))
        first.commit()
        with session_factory.begin() as second:
            # Keep timestamp exactly the same to exercise the value predicate.
            second.execute(update(SettingItem).where(SettingItem.id==item["id"]).values(
                description="interleaved",updated_at=snapshot["updated_at"]))
        with pytest.raises(AppError) as error:
            settings._cas_apply(first,snapshot,{"description":"stale"})
        assert error.value.code=="SETTING_PREVIEW_STALE"
    assert read(client,project)["description"]=="interleaved"