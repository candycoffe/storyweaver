"""Author preference confirmation, scope, authorization and actual streaming entry."""
from fastapi.testclient import TestClient

from app.config import get_settings
from app.llm.context_pack import build_content_context
from app.main import app
from app.models import Node, Project
from app.services import author_preferences as prefs

URL = "/api/v1/author-preferences"


def project_node(client, title="synthetic"):
    project = client.post("/api/v1/projects", json={"title": title}).json()
    node = client.post(f"/api/v1/projects/{project['id']}/nodes", json={
        "title": "第一章", "summary": "虚构故事", "content": "她走到门口。",
    }).json()
    return project["id"], node["id"]


def candidate(client, text, **kwargs):
    response = client.post(URL, json={"text": text, **kwargs})
    assert response.status_code == 201, response.text
    assert response.json()["status"] == "pending"
    return response.json()["id"]


def confirm(client, pid):
    response = client.patch(f"{URL}/{pid}", json={"decision": "confirmed"})
    assert response.status_code == 200, response.text


def test_local_scopes_and_confirmation(client, db_session):
    p1,n1 = project_node(client)
    p2,n2 = project_node(client, "other")
    global_id = candidate(client, "global-marker", scope="global")
    project_id = candidate(client, "project-marker", scope="project", project_id=p1)
    scene_id = candidate(client, "scene-marker", scope="scene", project_id=p1, node_id=n1, task="polish")
    ignored = candidate(client, "ignored-marker", scope="global")
    assert client.patch(f"{URL}/{ignored}", json={"decision":"ignored"}).status_code == 200
    pending = candidate(client, "pending-marker", scope="global")
    for pid in [global_id, project_id, scene_id]:
        confirm(client,pid)
    marker=prefs.actor.set("local")
    try:
        p,node=db_session.get(Project,p1),db_session.get(Node,n1)
        ctx=build_content_context(session=db_session,project=p,node=node,active_path=[node],mode="generate", use_author_preferences=True)
        assert "global-marker" in ctx.user and "project-marker" in ctx.user
        assert all(x not in ctx.user for x in ["scene-marker","pending-marker","ignored-marker"])
        polish=build_content_context(session=db_session,project=p,node=node,active_path=[node],mode="polish", use_author_preferences=True)
        assert "scene-marker" in polish.user
        p_other,node_other=db_session.get(Project,p2),db_session.get(Node,n2)
        assert {r.text for r in prefs.for_writing(db_session,p_other,node_other,"polish")} == {"global-marker"}
        assert "global-marker" not in build_content_context(session=db_session,project=p,node=node,active_path=[node],mode="generate").user
    finally:
        prefs.actor.reset(marker)
    assert client.delete(f"{URL}/{global_id}").status_code == 204
    assert {r["id"] for r in client.get(URL).json()} == {project_id,scene_id,ignored,pending}


def test_multi_account_real_stream_and_no_cross_account(client, monkeypatch, session_factory):
    monkeypatch.setenv("STORYWEAVER_AUTH_MODE","multi_user")
    get_settings.cache_clear()
    import app.auth_guard as guard
    monkeypatch.setattr(guard,"session_factory",session_factory)
    try:
        alice=TestClient(app); bob=TestClient(app)
        assert alice.post("/api/v1/auth/register",json={"username":"alicep","password":"secret123"}).status_code==201
        assert bob.post("/api/v1/auth/register",json={"username":"bobp","password":"secret123"}).status_code==201
        p1,n1=project_node(alice); p2,n2=project_node(bob)
        aid=candidate(alice,"alice-private-marker",scope="global")
        confirm(alice,aid)
        assert bob.get(URL).json()==[]
        assert bob.patch(f"{URL}/{aid}",json={"decision":"ignored"}).status_code==404
        assert bob.delete(f"{URL}/{aid}").status_code==404
        assert bob.post(URL,json={"text":"foreign","scope":"project","project_id":p1}).status_code==404
        assert TestClient(app).get(URL).status_code==401
        # Capture actual assembly inside the HTTP streaming worker; fake provider only.
        import app.routers.tree as tree
        build=tree.build_content_context
        captured=[]
        def observe(**kwargs):
            context=build(**kwargs)
            captured.append(context.user)
            return context
        monkeypatch.setattr(tree,"build_content_context",observe)
        before=alice.get(f"/api/v1/nodes/{n1}").json()["content"]
        for who,node in [(alice,n1),(bob,n2)]:
            with who.stream("POST",f"/api/v1/nodes/{node}/content:generate:stream",json={"preview":True}) as r:
                assert r.status_code==200
                list(r.iter_lines())
        assert len(captured)>=2
        assert "alice-private-marker" in captured[0]
        assert all("alice-private-marker" not in text for text in captured[1:])
        assert alice.get(f"/api/v1/nodes/{n1}").json()["content"]==before
    finally:
        get_settings.cache_clear()


def test_account_deletion_private_memory_cleanup_and_local_isolation(db_session):
    from app.models import AppConfig
    for identity in ["account:removed", "account:kept", "local"]:
        row=prefs.Preference(id="test",text=identity,scope="global",status="confirmed")
        db_session.add(AppConfig(key=prefs.prefix(identity)+row.id,value=row.model_dump_json()))
    db_session.commit()
    prefs.purge_account(db_session,"removed")
    db_session.commit()
    assert prefs.records(db_session,"account:removed")==[]
    assert [item.text for item in prefs.records(db_session,"account:kept")]==["account:kept"]
    assert [item.text for item in prefs.records(db_session,"local")]==["local"]
