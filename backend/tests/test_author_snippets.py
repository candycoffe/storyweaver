"""Private author-owned snippets: no model, no automatic prompt or archive injection."""
import io
import zipfile

from fastapi.testclient import TestClient

from app.config import get_settings
from app.llm.context_pack import build_content_context
from app.main import app
from app.models import Node, Project
from app.services import author_preferences as prefs

URL = "/api/v1/author-preferences/snippets"


def project_node(client):
    project = client.post("/api/v1/projects",json={"title":"anonymous book"}).json()
    node = client.post(f"/api/v1/projects/{project['id']}/nodes",json={
        "title":"Chapter 1","summary":"Synthetic summary","content":"Synthetic chapter."
    }).json()
    return project["id"], node["id"]


def payload(text, project_id=None, **kwargs):
    return {"title":"synthetic fragment","text":text,
            "scope":"project" if project_id else "global","project_id":project_id,
            "own_work":True,**kwargs}


def collect(client, text, project_id=None):
    response=client.post(URL,json=payload(text,project_id))
    assert response.status_code==201,response.text
    return response.json()


def test_scopes_confirmation_duplicate_delete_and_no_auto_prompt_or_archive(client,db_session):
    p1,n1=project_node(client)
    p2,n2=project_node(client)
    assert client.post(URL,json=payload("no consent",own_work=False)).status_code==422
    assert client.post(URL,json=payload("missing scope",scope="project")).status_code==404
    assert client.post(URL,json=payload("invalid global",p1,scope="global")).status_code==422
    local=collect(client,"PRIVATE_PROJECT_FRAGMENT",p1)
    global_=collect(client,"PRIVATE_GLOBAL_FRAGMENT")
    assert client.post(URL,json=payload("PRIVATE_PROJECT_FRAGMENT",p1)).status_code==409
    assert {item["id"] for item in client.get(URL).json()}=={local["id"],global_["id"]}
    assert client.get("/api/v1/author-preferences").json()==[]
    token=prefs.actor.set("local")
    try:
        for p,n in [(p1,n1),(p2,n2)]:
            project,node=db_session.get(Project,p),db_session.get(Node,n)
            for mode in ["generate","polish"]:
                context=build_content_context(session=db_session,project=project,node=node,active_path=[node],mode=mode,use_author_preferences=True)
                assert "PRIVATE_PROJECT_FRAGMENT" not in context.user and "PRIVATE_GLOBAL_FRAGMENT" not in context.user
    finally:
        prefs.actor.reset(token)
    backup=client.get(f"/api/v1/projects/{p1}/backup")
    assert backup.status_code==200
    with zipfile.ZipFile(io.BytesIO(backup.content)) as archive:
        for name in archive.namelist():
            assert b"PRIVATE_PROJECT_FRAGMENT" not in archive.read(name)
            assert b"PRIVATE_GLOBAL_FRAGMENT" not in archive.read(name)
    assert client.delete(f"{URL}/{local['id']}").status_code==204
    assert [x["id"] for x in client.get(URL).json()]==[global_["id"]]


def test_cross_account_private_and_project_binding(client,monkeypatch,session_factory):
    monkeypatch.setenv("STORYWEAVER_AUTH_MODE","multi_user")
    get_settings.cache_clear()
    import app.auth_guard as guard
    monkeypatch.setattr(guard,"session_factory",session_factory)
    try:
        alice,bob=TestClient(app),TestClient(app)
        for who,name in [(alice,"snippet-alice"),(bob,"snippet-bob")]:
            assert who.post("/api/v1/auth/register",json={"username":name,"password":"secret123"}).status_code==201
        p1,_=project_node(alice)
        p2,_=project_node(bob)
        a=collect(alice,"ALICE_PRIVATE_GLOBAL")
        b=collect(bob,"BOB_PRIVATE_PROJECT",p2)
        assert bob.post(URL,json=payload("foreign",p1)).status_code==404
        assert [item["id"] for item in alice.get(URL).json()]==[a["id"]]
        assert [item["id"] for item in bob.get(URL).json()]==[b["id"]]
        assert bob.delete(f"{URL}/{a['id']}").status_code==404
        assert TestClient(app).get(URL).status_code==401
    finally:
        get_settings.cache_clear()


def test_account_purge_snippet_isolated(db_session):
    for identity in ["account:gone","account:keep","local"]:
        prefs.save_snippet(db_session,identity,prefs.SnippetInput(**payload(identity)))
    prefs.purge_account(db_session,"gone")
    db_session.commit()
    assert prefs.snippets(db_session,"account:gone")==[]
    assert [item.text for item in prefs.snippets(db_session,"account:keep")]==["account:keep"]
    assert [item.text for item in prefs.snippets(db_session,"local")]==["local"]