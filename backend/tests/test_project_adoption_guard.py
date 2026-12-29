"""Project preview adoption requires a content revision, not second-level timestamps."""
from app.models import Project

def test_story_fact_adoption_and_revert_reject_same_second_change(client, db_session):
    p=client.post("/api/v1/projects",json={"title":"anonymous fixture"}).json()
    url=f"/api/v1/projects/{p['id']}"
    base=p["revision"]
    first=client.patch(url,params={"expected_revision":base},json={"story_bible":{"characters":"manual detail"}})
    assert first.status_code==200,first.text
    current=first.json()
    assert current["revision"] != base
    stored=db_session.get(Project,p["id"])
    stored.updated_at=p["updated_at"]
    db_session.commit()
    before=client.get(url).json()
    assert before["updated_at"]==p["updated_at"] and before["revision"]!=base
    stale=client.patch(url,params={"expected_revision":base},json={"story_bible":{"characters":"AI overwrite"}})
    assert stale.status_code==409,stale.text
    assert client.get(url).json()["story_bible"]==before["story_bible"]
    ok=client.patch(url,params={"expected_revision":before["revision"]},json={"story_bible":p["story_bible"]})
    assert ok.status_code==200 and ok.json()["story_bible"]==p["story_bible"]
