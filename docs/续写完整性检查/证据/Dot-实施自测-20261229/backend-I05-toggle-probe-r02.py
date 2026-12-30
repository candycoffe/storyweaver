"""I05: off/on/off same project/DB and direct save; all materials synthetic."""
from app.config import get_settings
from app.models import Node
from test_completeness_pipeline import capture
from test_remediation_selection import chain

def test_off_on_off_same_author_project_and_save(client, db_session, monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "continuation_strategy", "candidate")
    monkeypatch.setattr(settings, "continuation_checks", False)
    assert settings.llm_provider == "fake"
    old = "陶伊答应父亲，此生不再走进鹿水村。"
    _, path = chain(db_session, ["陶伊的故乡在鹿水村。", old] + ["远树在风里摇动。"] * 6, "陶伊登上归家的车。")
    target = path[-1].id
    node = db_session.get(Node, target)
    original = (node.content, node.content_generation)
    calls = capture(monkeypatch, ("她摸出车票。", "她凝望车窗。", "她把车票折好。"))
    url = f"/api/v1/nodes/{target}/content:generate"
    request = {"instruction": "继续本章的下一幕。"}
    initial = client.post(url, json={**request, "preview": True})
    assert initial.status_code == 200, initial.text
    assert [c[0] for c in calls] == ["W", "V"]
    first_writer = calls[0][1:3]
    db_session.expire_all()
    node = db_session.get(Node, target)
    assert (node.content, node.content_generation) == original
    monkeypatch.setattr(settings, "continuation_checks", True)
    enhanced = client.post(url, json={**request, "preview": True})
    assert enhanced.status_code == 200, enhanced.text
    assert [c[0] for c in calls] == ["W", "V", "W", "V"]
    assert any(r.get("history_coverage") for x in enhanced.json()["context_manifest"] for r in x.get("source_refs", []) if r.get("type") == "input_budget")
    db_session.expire_all()
    node = db_session.get(Node, target)
    assert (node.content, node.content_generation) == original
    monkeypatch.setattr(settings, "continuation_checks", False)
    saved = client.post(url, json={**request, "preview": False})
    assert saved.status_code == 200, saved.text
    assert [c[0] for c in calls] == ["W", "V", "W", "V", "W", "V"]
    assert calls[4][1:3] == first_writer
    assert not any(r.get("history_coverage") for x in saved.json()["context_manifest"] for r in x.get("source_refs", []) if r.get("type") == "input_budget")
    db_session.expire_all()
    node = db_session.get(Node, target)
    assert node.content == "她把车票折好。"
    assert node.content_generation == original[1] + 1
    assert not saved.json()["quality"]["blocked"]
