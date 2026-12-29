"""Free-only synthetic HTTP review tests, no external providers."""
import hashlib
import json

from fastapi.testclient import TestClient
from sqlalchemy import select, func

from app.config import get_settings
from app.errors import AppError
from app.llm.base import LLMResult
from app.main import app
from app.models import LLMCall, NodeRevision
from app.services import literary_review, ai_cancel


def project(client):
    response = client.post("/api/v1/projects", json={"title": "anonymous fixture"})
    assert response.status_code == 201, response.text
    return response.json()["id"]


def node(client, project_id, text, parent=None):
    response = client.post(f"/api/v1/projects/{project_id}/nodes", json={
        "title": "synthetic chapter", "summary": "synthetic", "content": text, "parent_id": parent})
    assert response.status_code == 201, response.text
    return response.json()["id"]


def endpoint(node_id):
    return f"/api/v1/nodes/{node_id}/literary-review"


class SimulatedProvider:
    model = "simulated-local"
    def __init__(self, result):
        self.result = result
        self.calls = []
        self.closed = False

    def generate_text_stream(self, **kwargs):
        self.calls.append(kwargs)
        assert not kwargs["should_stop"]()
        data = json.dumps(self.result, ensure_ascii=False)
        kwargs["on_delta"](data)
        return LLMResult(data, self.model, prompt_tokens=100, completion_tokens=50)

    def close(self):
        self.closed = True


def recommendation(quote, category="emotion", replacement=None):
    return {"category": category, "quote": quote, "reason": "specific example", "replacement": replacement}


def test_model_review_actual_entry_context_evidence_and_read_only(client, db_session, monkeypatch):
    p = project(client)
    prior = node(client, p, "OLD_" * 300 + "PREVIOUS_TAIL")
    body = "😀first quote here. second quote here. third quote here. fourth quote here. DUPLICATE. DUPLICATE."
    chapter = node(client, p, body, prior)
    node(client, p, "FUTURE_MARKER", chapter)
    node(client, p, "BRANCH_MARKER", prior)
    node(client, project(client), "OTHER_PROJECT")
    fake = SimulatedProvider({"suggestions": [
        recommendation("HALLUCINATED"), recommendation("PREVIOUS_TAIL"), recommendation("DUPLICATE."),
        recommendation("first quote here.", "character", "New local sentence."),
        recommendation("second quote here.", "dialogue"), recommendation("third quote here.", "pace"),
        recommendation("fourth quote here.", "emotion"),
    ]})
    monkeypatch.setattr(literary_review, "build_provider", lambda _: fake)
    rev_count = db_session.scalar(select(func.count()).select_from(NodeRevision))
    response = client.post(endpoint(chapter), json={"mode": "model", "request_id": "review-fixture"})
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["mode"] == "model" and len(result["suggestions"]) == 3
    assert result["content_hash"] == hashlib.sha256(body.encode()).hexdigest()
    for entry in result["suggestions"]:
        assert body.encode("utf-16-le")[entry["start"]*2:entry["end"]*2].decode("utf-16-le") == entry["quote"]
    assert result["suggestions"][0]["start"] == 2
    assert fake.closed and len(fake.calls) == 1
    user = json.loads(fake.calls[0]["user"])
    assert user["current_chapter"] == body
    assert user["previous_chapter_tail"].endswith("PREVIOUS_TAIL")
    assert len(user["previous_chapter_tail"]) == literary_review.PARENT_TAIL
    assert not any(marker in fake.calls[0]["user"] for marker in ["FUTURE_MARKER","BRANCH_MARKER","OTHER_PROJECT"])
    for category in ["character", "pace", "dialogue", "emotion"]:
        assert category in fake.calls[0]["system"]
    assert client.get(f"/api/v1/nodes/{chapter}").json()["content"] == body
    assert db_session.scalar(select(func.count()).select_from(NodeRevision)) == rev_count
    log = db_session.scalar(select(LLMCall).where(LLMCall.endpoint=="node:literary-review"))
    assert log and log.prompt_tokens == 100 and log.completion_tokens == 50


def test_rule_default_fake_and_content_limits(client, monkeypatch):
    p = project(client)
    chapter = node(client, p, "这句话重复了。这句话重复了。")
    def forbidden(_):
        raise AssertionError("rule mode must never call a provider")
    with monkeypatch.context() as patch:
        patch.setattr(literary_review, "build_provider", forbidden)
        result = client.post(endpoint(chapter), json={})
        assert result.status_code == 200, result.text
        assert result.json()["mode"] == "rules"
        assert len(result.json()["suggestions"]) == 1
        assert result.json()["suggestions"][0]["replacement"] is None
    result = client.post(endpoint(chapter), json={"mode":"model"})
    assert result.status_code == 200 and result.json()["mode"] == "rules"
    p2 = project(client)
    empty = node(client, p2, "")
    oversized = node(client, p2, "abcde" * 4000, empty)
    assert client.post(endpoint(empty), json={}).status_code == 422
    with monkeypatch.context() as patch:
        patch.setattr(literary_review, "build_provider", forbidden)
        assert client.post(endpoint(oversized), json={"mode":"rules"}).status_code == 200


def test_invalid_response_and_cancel_do_not_write(client, monkeypatch):
    chapter = node(client, project(client), "synthetic text")
    provider = SimulatedProvider({"wrong": []})
    monkeypatch.setattr(literary_review, "build_provider", lambda _: provider)
    assert client.post(endpoint(chapter), json={"mode":"model"}).status_code == 502
    assert provider.closed
    ai_cancel.cancel("pre-cancel-review")
    response = client.post(endpoint(chapter), json={"mode":"model","request_id":"pre-cancel-review"})
    assert response.status_code == 499
    assert len(provider.calls) == 1
    assert client.get(f"/api/v1/nodes/{chapter}").json()["content"] == "synthetic text"


def test_other_user_cannot_review(client, monkeypatch, session_factory):
    monkeypatch.setenv("STORYWEAVER_AUTH_MODE","multi_user")
    get_settings.cache_clear()
    import app.auth_guard as guard
    monkeypatch.setattr(guard,"session_factory",session_factory)
    try:
        alice, bob = TestClient(app), TestClient(app)
        for who, name in [(alice, "reader-a"),(bob,"reader-b")]:
            assert who.post("/api/v1/auth/register",json={"username":name,"password":"secret123"}).status_code==201
        chapter = node(alice, project(alice), "private synthetic prose")
        assert alice.post(endpoint(chapter), json={}).status_code == 200
        assert bob.post(endpoint(chapter), json={"mode":"model"}).status_code == 404
        assert TestClient(app).post(endpoint(chapter), json={}).status_code == 401
    finally:
        get_settings.cache_clear()

def test_long_review_segments_global_positions_rank_and_coverage(client, monkeypatch):
    p = project(client)
    body = "😀" + "甲" * 15980 + "首段唯一标记。\n" + "乙" * 15980 + "二段唯一标记。\n" + "丙" * 200 + "末段唯一标记。"
    chapter = node(client, p, body)
    class MultiProvider(SimulatedProvider):
        def generate_text_stream(self, **kwargs):
            self.calls.append(kwargs)
            data = json.loads(kwargs["user"])
            part = data["current_chapter"]
            found = []
            for marker, rank in [("首段唯一标记。",1),("二段唯一标记。",3),("末段唯一标记。",5)]:
                if marker in part:
                    found.append({**recommendation(marker), "priority":rank})
            # A real quote from another segment must still be rejected.
            if "首段唯一标记。" not in part:
                found.append({**recommendation("首段唯一标记。"), "priority":5})
            return LLMResult(json.dumps({"suggestions":found},ensure_ascii=False),self.model)
    provider=MultiProvider({})
    monkeypatch.setattr(literary_review,"build_provider",lambda _:provider)
    response=client.post(endpoint(chapter),json={"mode":"model"})
    assert response.status_code==200,response.text
    result=response.json()
    assert len(provider.calls)==3
    assert "".join(json.loads(call["user"])["current_chapter"] for call in provider.calls)==body
    assert [entry["quote"] for entry in result["suggestions"]]==["末段唯一标记。","二段唯一标记。","首段唯一标记。"]
    for entry in result["suggestions"]:
        assert body.encode("utf-16-le")[entry["start"]*2:entry["end"]*2].decode("utf-16-le")==entry["quote"]
    assert any("3" in notice for notice in result["notices"])
    assert client.get(f"/api/v1/nodes/{chapter}").json()["content"]==body


def test_long_review_cancel_midway_failure_and_budget(client,monkeypatch):
    p=project(client)
    chapter=node(client,p,"甲"*17000)
    class CancelProvider(SimulatedProvider):
        def generate_text_stream(self, **kwargs):
            self.calls.append(kwargs)
            ai_cancel.cancel("cancel-segment")
            return LLMResult('{"suggestions":[]}',self.model)
    fake=CancelProvider({})
    monkeypatch.setattr(literary_review,"build_provider",lambda _:fake)
    response=client.post(endpoint(chapter),json={"mode":"model","request_id":"cancel-segment"})
    assert response.status_code==499 and len(fake.calls)==1
    class FailingProvider(SimulatedProvider):
        def generate_text_stream(self, **kwargs):
            self.calls.append(kwargs)
            if len(self.calls)>1:
                raise AppError(502,"SIM_TEST","synthetic failure",False)
            return LLMResult('{"suggestions":[]}',self.model)
    fake=FailingProvider({})
    monkeypatch.setattr(literary_review,"build_provider",lambda _:fake)
    assert client.post(endpoint(chapter),json={"mode":"model"}).status_code==502
    assert len(fake.calls)==2
    huge=node(client,p,"乙"*(literary_review.MAX_CHARS*literary_review.MAX_SEGMENTS+1),chapter)
    before=len(fake.calls)
    assert client.post(endpoint(huge),json={"mode":"model"}).status_code==422
    assert len(fake.calls)==before
    assert client.post(endpoint(huge),json={"mode":"rules"}).status_code==200