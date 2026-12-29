"""二验 V03–V05 / P06。以 HTTP 响应与新会话状态同时核对保存结果。"""
import pytest
from sqlalchemy import select

from app.errors import AppError
from app.llm.base import LLMResult
from app.llm.ledger_extraction import ExtractionOutcome
from app.llm.providers import FakeProvider
from app.models import LedgerSyncJob, NarrativeEvent, Node
from app.services import content_save, ledger_sync
from test_remediation_save_sync import TEXT, event_patch, make_nodes, no_changes


@pytest.mark.parametrize("mode", ["gate", "background"])
@pytest.mark.parametrize("field,value,status", [
    ("base_content_hash", ledger_sync.content_hash("另一个旧稿"), 409),
    ("patch_hash", "", 422),
    ("idempotency_key", "", 422),
])
def test_patch_without_content_checks_supplied_identity(
    client, session_factory, monkeypatch, mode, field, value, status,
):
    """仅提交补丁也要核对原稿，显式传来的空指纹不能当成未提供。"""
    _, (nid,) = make_nodes(client, 1, TEXT)
    calls = []

    def extract(**kwargs):
        calls.append(kwargs)
        return no_changes(**kwargs)

    monkeypatch.setattr(content_save, "run_ledger_extraction", extract)
    result = client.patch(f"/api/v1/nodes/{nid}", json={
        "ledger_sync": mode, "ledger_patch": event_patch(), field: value,
    })
    assert result.status_code == status, result.text
    assert not calls
    with session_factory() as db:
        assert db.get(Node, nid).content == TEXT
        assert db.scalar(select(LedgerSyncJob)) is None
        assert db.scalar(select(NarrativeEvent)) is None


def test_clearing_text_hides_old_failure_without_model_call(client, session_factory, monkeypatch):
    pid, (nid,) = make_nodes(client, 1)
    calls = []

    def fail(**kwargs):
        calls.append(kwargs)
        raise AppError(502, "SYNTHETIC_FAILURE", "模拟提取失败", True)

    monkeypatch.setattr(ledger_sync, "run_ledger_extraction", fail)
    url = f"/api/v1/nodes/{nid}"
    jobs = f"/api/v1/projects/{pid}/ledger:sync-jobs"
    assert client.patch(url, json={"content": TEXT}).status_code == 200
    failed, = client.get(jobs).json()["jobs"]
    assert failed["status"] == "failed"
    assert client.patch(url, json={"content": ""}).status_code == 200
    assert client.get(jobs).json()["jobs"] == []
    assert len(calls) == 1
    with session_factory() as db:
        assert db.get(LedgerSyncJob, failed["id"]).status == "failed"
        assert db.get(Node, nid).content == ""


def test_extraction_reason_cannot_disguise_partial_as_metadata(client, session_factory, monkeypatch):
    pid, (nid,) = make_nodes(client, 1)
    monkeypatch.setattr(ledger_sync, "run_ledger_extraction", lambda **kwargs: ExtractionOutcome(
        {"facts": [], "relations": [], "events": []}, attempts=1, accepted_empty=True,
        reason="metadata_only",
    ))
    assert client.patch(f"/api/v1/nodes/{nid}", json={"content": TEXT}).status_code == 200
    jobs = client.get(f"/api/v1/projects/{pid}/ledger:sync-jobs").json()["jobs"]
    assert [job["status"] for job in jobs] == ["partial"]
    with session_factory() as db:
        assert ledger_sync.latest_job_for_node(db, nid).id == jobs[0]["id"]


@pytest.mark.parametrize("finish", ["cancelled", "content_filter", "length", "stop"])
def test_semantic_cache_only_accepts_completed_reply(client, monkeypatch, finish):
    """可解析的 JSON 也可能是提供方中止前的半份结果。"""
    _, (nid,) = make_nodes(client, 1)
    calls = []

    def audit(self, *, task, **kwargs):
        calls.append(task)
        return LLMResult('{"findings":[]}', self.model, finish_reason=finish)

    monkeypatch.setattr(FakeProvider, "generate_json", audit)
    url = f"/api/v1/nodes/{nid}/content:audit"
    replies = [client.post(url, json={"content": TEXT}) for _ in range(2)]
    assert all(response.status_code == 200 for response in replies)
    assert calls == ["semantic_audit"] * (1 if finish == "stop" else 2)
    assert all(
        response.json()["quality"]["semantic"] == ("pass" if finish == "stop" else "error")
        for response in replies
    )
