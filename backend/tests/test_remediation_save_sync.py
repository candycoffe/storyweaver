"""S04/V03/V04/V05 regression: HTTP and independent confirmed-state readback."""
from sqlalchemy import select

from app.errors import AppError
from app.llm.ledger_extraction import ExtractionOutcome
from app.models import LedgerSyncJob, LedgerStateChange, NarrativeEvent, NarrativeFact, Node, NodeRevision, Project
from app.services import content_save, ledger, ledger_sync
from app.services.ledger_patch import load_committed_patch

OLD = "海面平静。"
TEXT = "林诚把玉牌放回口袋。"


def make_nodes(client, count=2, text=OLD):
    pid = client.post("/api/v1/projects", json={"title": "Synthetic save regression"}).json()["id"]
    ids = []
    for i in range(count):
        r = client.post(f"/api/v1/projects/{pid}/nodes", json={
            "title": f"场景{i}", "summary": "海上",
            "parent_id": ids[-1] if ids else None, "content": text,
        })
        assert r.status_code == 201, r.text
        ids.append(r.json()["id"])
    return pid, ids


def event_patch(description="玉牌来历的伏笔"):
    return {"operations": [{"type": "add_event", "kind": "foreshadow",
            "description": description, "keywords": ["玉牌"], "related": ["林诚"],
            "state": "planned", "evidence": {"direction_quote": "玉牌", "ledger_entry": "暂无台账"}}]}


def no_changes(**kwargs):
    return ExtractionOutcome({"facts": [], "relations": [], "events": []},
                             attempts=1, no_changes=True, reason="none")


def test_patch_only_receipt_and_conflicting_key(client, session_factory, monkeypatch):
    pid, ids = make_nodes(client, 1, TEXT)
    with session_factory() as db:
        generation_before = db.get(Node, ids[-1]).content_generation
    calls = []
    def model(**kwargs):
        calls.append(kwargs)
        return no_changes(**kwargs)
    monkeypatch.setattr(ledger_sync, "run_ledger_extraction", model)
    url = f"/api/v1/nodes/{ids[-1]}"
    payload = {"content": TEXT, "ledger_sync": "background",
               "ledger_patch": event_patch(), "idempotency_key": "same-content"}
    first = client.patch(url, json=payload)
    second = client.patch(url, json=payload)
    assert first.status_code == second.status_code == 200
    assert first.json()["ledger_sync"] is not None
    assert first.json()["ledger_sync"]["id"] == second.json()["ledger_sync"]["id"]
    changed = client.patch(url, json={**payload, "ledger_patch": event_patch("另一不同伏笔")})
    assert changed.status_code == 409, changed.text
    wrong = client.patch(url, json={**payload, "patch_hash": "invalid"})
    assert wrong.status_code == 422, wrong.text
    with session_factory() as db:
        events = list(db.scalars(select(NarrativeEvent)))
        jobs = list(db.scalars(select(LedgerSyncJob)))
        assert [row.description for row in events] == ["玉牌来历的伏笔"]
        assert len(jobs) == 1 and jobs[0].status == "succeeded" and jobs[0].attempts == 0
        assert not list(db.scalars(select(NodeRevision)))
        assert db.get(Node, ids[-1]).content_generation == generation_before
    assert calls == []


def test_mixed_invalid_batch_rolls_back_gate(client, session_factory, monkeypatch):
    pid, ids = make_nodes(client)
    sibling = client.post(f"/api/v1/projects/{pid}/nodes", json={
        "title": "旁支", "summary": "另一支", "parent_id": ids[0]}).json()["id"]
    monkeypatch.setattr(content_save, "run_ledger_extraction", lambda **kw: ExtractionOutcome({
        "facts": [{"subject_type": "character", "subject_name": "林诚", "predicate": "owns",
                   "value": "玉牌", "confidence": "fact", "evidence": TEXT}],
        "relations": [], "events": [{"kind": "foreshadow", "state": "planted",
            "description": "玉牌来历", "evidence": TEXT, "planned_reveal_node": sibling}]}, attempts=1))
    response = client.patch(f"/api/v1/nodes/{ids[1]}", json={
        "content": TEXT, "ledger_sync": "gate", "idempotency_key": "bad-batch",
        "ledger_patch": event_patch()})
    assert response.status_code >= 400, response.text
    with session_factory() as db:
        assert db.get(Node, ids[1]).content == OLD
        for model in (NarrativeFact, NarrativeEvent, LedgerStateChange, LedgerSyncJob, NodeRevision):
            assert not list(db.scalars(select(model)))
        assert load_committed_patch(db, ids[1]) is None


def test_committed_supersede_retry_reloads_state_without_reapplying(client, session_factory, monkeypatch):
    pid, ids = make_nodes(client)
    with session_factory() as db:
        fact = ledger.write_fact(db, db.get(Project, pid), db.get(Node, ids[0]), {
            "subject_type": "character", "subject_name": "老周", "predicate": "location",
            "value": "渡口"}, source="author")[0]
        fid = fact.id
        db.commit()
    patch = {"operations": [{"type": "supersede_fact", "target_fact_id": fid,
             "evidence": {"direction_quote": "老周离开渡口", "ledger_entry": "旧位置"}}]}
    calls = []
    def fail_then_succeed(**kwargs):
        calls.append(kwargs["existing_summary"])
        if len(calls) == 1:
            raise AppError(502, "TEST_TRANSIENT", "retry this synthetic failure", True)
        return no_changes(**kwargs)
    monkeypatch.setattr(ledger_sync, "run_ledger_extraction", fail_then_succeed)
    r = client.patch(f"/api/v1/nodes/{ids[1]}", json={
        "content": "老周离开渡口。", "ledger_sync": "background",
        "ledger_patch": patch, "idempotency_key": "supersede-once"})
    assert r.status_code == 200, r.text
    with session_factory() as db:
        job = db.scalar(select(LedgerSyncJob))
        assert job.status == "failed" and job.last_error_code == "TEST_TRANSIENT"
        assert load_committed_patch(db, ids[1]) is not None
        jid = job.id
        count = len(list(db.scalars(select(LedgerStateChange))))
        ledger_sync.retry_job(db, job)
    # Repeated startup/worker calls may claim this receipt only once.
    with session_factory() as db:
        assert jid in ledger_sync.recover_interrupted_jobs(db)
    ledger_sync.run_job(jid, session_factory)
    ledger_sync.run_job(jid, session_factory)
    with session_factory() as db:
        assert db.get(LedgerSyncJob, jid).status == "succeeded"
        assert load_committed_patch(db, ids[1]) is None
        assert len(list(db.scalars(select(LedgerStateChange)))) == count
        assert ledger.collect_valid(db, pid, [], ids[1], phase="after")[0] == []
    assert len(calls) == 2
    assert all("已覆盖事实" in message for message in calls)
def test_retention_keeps_patch_receipt_after_new_same_manuscript_save(client, session_factory):
    pid, ids = make_nodes(client, 1, TEXT)
    url = f"/api/v1/nodes/{ids[0]}"
    a = {"content": TEXT, "ledger_sync": "background",
         "ledger_patch": event_patch("玉牌来历"), "idempotency_key": "first-patch"}
    b = {**a, "ledger_patch": event_patch("玉牌去向"), "idempotency_key": "second-patch"}
    assert client.patch(url, json=a).status_code == 200
    assert client.patch(url, json=b).status_code == 200
    with session_factory() as db:
        first = db.scalar(select(LedgerSyncJob).where(LedgerSyncJob.idempotency_key == "first-patch"))
        first.created_at = "2001-01-01T00:00:00Z"
        first_id = first.id
        db.commit()
        ledger_sync.cleanup_old_jobs(db, retention_days=1)
    replay = client.patch(url, json=a)
    assert replay.status_code == 200 and replay.json()["ledger_sync"]["id"] == first_id
    with session_factory() as db:
        assert len(list(db.scalars(select(NarrativeEvent)))) == 2
        assert len(list(db.scalars(select(LedgerSyncJob)))) == 2


def test_import_queue_uses_current_committed_patch_snapshot(client, session_factory, monkeypatch):
    pid, ids = make_nodes(client, 1, TEXT)
    url = f"/api/v1/nodes/{ids[-1]}"
    saved = client.patch(url, json={"content": TEXT, "ledger_sync": "background",
        "ledger_patch": event_patch(), "idempotency_key": "record-patch"})
    assert saved.status_code == 200, saved.text
    captures = []
    def model(**kw):
        captures.append(kw["existing_summary"])
        return no_changes(**kw)
    monkeypatch.setattr(ledger_sync, "run_ledger_extraction", model)
    response = client.post(f"/api/v1/projects/{pid}/import:text:ledger", json={"node_ids": ids})
    assert response.status_code == 202 and response.json()["queued"] == 1, response.text
    with session_factory() as db:
        job = ledger_sync.latest_job_for_node(db, ids[-1])
        assert job.status == "succeeded" and job.patch_hash
        assert load_committed_patch(db, ids[-1]) is None
        assert len(list(db.scalars(select(NarrativeEvent)))) == 1
    assert len(captures) == 1 and "已提交的方向补丁" in captures[0]
    second = client.post(f"/api/v1/projects/{pid}/import:text:ledger", json={"node_ids": ids})
    assert second.status_code == 202 and second.json()["queued"] == 0


def test_patch_only_while_unfinished_job_cannot_replace_retry_snapshot(client, session_factory, monkeypatch):
    pid, ids = make_nodes(client, 1, OLD)
    url = f"/api/v1/nodes/{ids[-1]}"
    monkeypatch.setattr(ledger_sync, "submit_job", lambda *args: None)
    first = client.patch(url, json={"content": TEXT, "ledger_sync": "background",
        "ledger_patch": event_patch(), "idempotency_key": "save-and-sync"})
    assert first.status_code == 200, first.text
    blocked = client.patch(url, json={"content": TEXT, "ledger_sync": "background",
        "ledger_patch": event_patch("另一作者伏笔"), "idempotency_key": "another-patch"})
    assert blocked.status_code == 409 and blocked.json()["error"]["code"] == "LEDGER_SYNC_PENDING"
    with session_factory() as db:
        job = db.scalar(select(LedgerSyncJob))
        assert job.idempotency_key == "save-and-sync" and job.status == "pending"
        assert len(list(db.scalars(select(NarrativeEvent)))) == 1
        assert load_committed_patch(db, ids[-1]).operations[0].description == "玉牌来历的伏笔"


def test_partial_retry_preserves_patch_filter_until_complete(client, session_factory, monkeypatch):
    pid, ids = make_nodes(client, 1, OLD)
    captures = []
    def model(**kw):
        captures.append(kw["existing_summary"])
        if len(captures) == 1:
            return ExtractionOutcome({"facts": [{"subject_name": "林诚", "subject_type": "character",
                "predicate": "owns", "value": "玉牌", "evidence": "不存在的证据"}],
                "relations": [], "events": []}, attempts=1)
        return no_changes(**kw)
    monkeypatch.setattr(ledger_sync, "run_ledger_extraction", model)
    url = f"/api/v1/nodes/{ids[-1]}"
    saved = client.patch(url, json={"content": TEXT, "ledger_sync": "background",
        "ledger_patch": event_patch(), "idempotency_key": "partial-once"})
    assert saved.status_code == 200
    with session_factory() as db:
        job = db.scalar(select(LedgerSyncJob))
        assert job.status == "partial" and job.skipped == 1
        assert load_committed_patch(db, ids[-1]) is not None
        jid = job.id
        ledger_sync.retry_job(db, job)
    ledger_sync.run_job(jid, session_factory)
    with session_factory() as db:
        assert db.get(LedgerSyncJob, jid).status == "succeeded"
        assert load_committed_patch(db, ids[-1]) is None
        assert len(list(db.scalars(select(NarrativeEvent)))) == 1
        assert not list(db.scalars(select(NarrativeFact)))
    assert len(captures) == 2 and all("已提交的方向补丁" in m for m in captures)
def test_repeated_claim_and_late_failure_cannot_overwrite_new_owner(client, session_factory, monkeypatch):
    pid, ids = make_nodes(client, 1, OLD)
    monkeypatch.setattr(ledger_sync, "submit_job", lambda *args: None)
    saved = client.patch(f"/api/v1/nodes/{ids[-1]}", json={"content": TEXT,
        "ledger_sync": "background", "idempotency_key": "old-worker"})
    assert saved.status_code == 200
    with session_factory() as db:
        jid = db.scalar(select(LedgerSyncJob)).id
    calls = []
    def model(**kw):
        calls.append(kw["text"])
        # Deterministically change the ownership in a different transaction while
        # the first worker has released the DB lock for its Fake model call.
        with session_factory() as db:
            job = db.get(LedgerSyncJob, jid)
            job.claim_token = "new-owner"
            db.commit()
        assert not kw["should_continue"]()
        raise AppError(502, "OLD_WORKER_ERROR", "late worker failure", True)
    monkeypatch.setattr(ledger_sync, "run_ledger_extraction", model)
    ledger_sync.run_job(jid, session_factory)
    ledger_sync.run_job(jid, session_factory)
    with session_factory() as db:
        job = db.get(LedgerSyncJob, jid)
        assert job.status == "running" and job.claim_token == "new-owner"
        assert job.last_error_code is None and job.attempts == 0
        assert not list(db.scalars(select(NarrativeFact)))
    assert calls == [TEXT]


def test_patch_revocation_cannot_be_recreated_by_confirmed_extraction(client, session_factory, monkeypatch):
    # Combined real save entry and evidence check, for both gate and background.
    for mode in ("gate", "background"):
        pid, ids = make_nodes(client)
        with session_factory() as db:
            original = ledger.write_fact(db, db.get(Project, pid), db.get(Node, ids[0]), {
                "subject_type": "character", "subject_name": "林诚", "predicate": "location",
                "value": "旧码头"}, source="author")[0]
            fid = original.id
            db.commit()
        body = "林诚站在旧码头。"
        patch = {"operations": [{"type": "supersede_fact", "target_fact_id": fid,
                 "evidence": {"direction_quote": "取消旧地点状态", "ledger_entry": "旧码头"}}]}
        def extract(**kwargs):
            assert kwargs["text"] == body
            return ExtractionOutcome({"facts": [{"subject_type": "character",
                "subject_name": "林诚", "predicate": "location", "value": "旧码头",
                "confidence": "fact", "evidence": body}], "relations": [], "events": []},
                attempts=1)
        monkeypatch.setattr(content_save, "run_ledger_extraction", extract)
        monkeypatch.setattr(ledger_sync, "run_ledger_extraction", extract)
        response = client.patch(f"/api/v1/nodes/{ids[1]}", json={"content": body,
            "ledger_sync": mode, "ledger_patch": patch, "idempotency_key": "revoke"})
        assert response.status_code == 200, response.text
        with session_factory() as db:
            job = ledger_sync.latest_job_for_node(db, ids[1])
            assert job.status == "succeeded", (job.status, job.last_error_code)
            assert not ledger.collect_valid(db, pid, [], ids[1], phase="after")[0]
            assert len(list(db.scalars(select(NarrativeFact).where(NarrativeFact.project_id == pid)))) == 1


def test_concurrent_patch_only_same_key_commits_once(client, session_factory, monkeypatch):
    import threading
    from concurrent.futures import ThreadPoolExecutor
    from app.schemas import LedgerPatch
    pid, ids = make_nodes(client, 1, TEXT)
    barrier = threading.Barrier(2)
    original = content_save._guard_write
    def guard(*args, **kwargs):
        barrier.wait(timeout=10)
        return original(*args, **kwargs)
    monkeypatch.setattr(content_save, "_guard_write", guard)
    def save():
        with session_factory() as db:
            result = content_save.save_content(db, content_save.ContentSaveCommand(
                node_id=ids[-1], data={"content": TEXT},
                ledger_patch=LedgerPatch.model_validate(event_patch()),
                idempotency_key="concurrent"))
            return result.job.id, result.duplicate
    with ThreadPoolExecutor(max_workers=2) as executor:
        fa, fb = executor.submit(save), executor.submit(save)
        a, b = fa.result(timeout=20), fb.result(timeout=20)
    assert a[0] == b[0] and {a[1], b[1]} == {False, True}
    with session_factory() as db:
        assert len(list(db.scalars(select(NarrativeEvent)))) == 1
        assert len(list(db.scalars(select(LedgerSyncJob)))) == 1
def test_old_marker_binding_requires_latest_exact_confirmed_job(client, session_factory, monkeypatch):
    import json
    from app.models import AppConfig
    from app.services.ledger_patch import PATCH_COMMIT_KEY_PREFIX

    for trustworthy in (True, False):
        pid, ids = make_nodes(client, 1, OLD)
        monkeypatch.setattr(ledger_sync, "submit_job", lambda *args: None)
        saved = client.patch(f"/api/v1/nodes/{ids[-1]}", json={
            "content": TEXT, "ledger_sync": "background", "ledger_patch": event_patch(),
            "idempotency_key": "legacy-marker"})
        assert saved.status_code == 200, saved.text
        with session_factory() as db:
            marker = db.get(AppConfig, PATCH_COMMIT_KEY_PREFIX + ids[-1])
            data = json.loads(marker.value)
            data.pop("generation")
            data.pop("content_hash")
            marker.value = json.dumps(data)
            job = ledger_sync.latest_job_for_node(db, ids[-1])
            if not trustworthy:
                job.patch_hash = "another-digest"
            jid = job.id
            db.commit()
        calls = []
        def model(**kw):
            calls.append(kw["existing_summary"])
            return no_changes(**kw)
        monkeypatch.setattr(ledger_sync, "run_ledger_extraction", model)
        ledger_sync.run_job(jid, session_factory)
        with session_factory() as db:
            job = db.get(LedgerSyncJob, jid)
            if trustworthy:
                assert job.status == "succeeded" and len(calls) == 1
                assert load_committed_patch(db, ids[-1]) is None
                assert "已提交的方向补丁" in calls[0]
            else:
                assert job.status == "failed" and job.last_error_code == "LEDGER_PATCH_SNAPSHOT_STALE"
                assert calls == []
                # Uncertain old data is not silently removed or reinterpreted.
                assert load_committed_patch(db, ids[-1]) is not None
                assert db.get(AppConfig, PATCH_COMMIT_KEY_PREFIX + ids[-1]) is not None
def test_metadata_only_key_receipt_does_not_mask_pending_sync(client, session_factory, monkeypatch):
    pid, ids = make_nodes(client, 1, OLD)
    monkeypatch.setattr(ledger_sync, "submit_job", lambda *args: None)
    url = f"/api/v1/nodes/{ids[-1]}"
    saved = client.patch(url, json={"content": TEXT, "ledger_sync": "background", "idempotency_key": "content-pending"})
    assert saved.status_code == 200
    first = client.patch(url, json={"title": "修改后标题", "ledger_sync": "background", "idempotency_key": "metadata-only"})
    assert first.status_code == 200 and first.json()["ledger_sync"]["status"] == "succeeded"
    second = client.patch(url, json={"title": "修改后标题", "ledger_sync": "background", "idempotency_key": "metadata-only"})
    assert second.status_code == 200 and second.json()["ledger_sync"]["id"] == first.json()["ledger_sync"]["id"]
    changed = client.patch(url, json={"title": "另一个标题", "ledger_sync": "background", "idempotency_key": "metadata-only"})
    assert changed.status_code == 409
    with session_factory() as db:
        latest = ledger_sync.latest_job_for_node(db, ids[-1])
        assert latest.idempotency_key == "content-pending" and latest.status == "pending"
        assert ledger_sync.latest_jobs_by_node(db, pid)[0].id == latest.id
        assert len(list(db.scalars(select(LedgerSyncJob)))) == 2
        assert db.get(Node, ids[-1]).title == "修改后标题"


def test_same_generation_multiple_author_patch_history_keeps_latest_fact(client, session_factory, monkeypatch):
    body = "林诚先在北岸等候，随后走到南岸。"
    pid, ids = make_nodes(client, 1, body)
    url = f"/api/v1/nodes/{ids[-1]}"
    def patch(value):
        return {"operations": [{"type": "add_fact", "subject_type": "character",
            "subject_name": "林诚", "predicate": "location", "value": value,
            "confidence": "fact", "evidence": {"direction_quote": "作者纠正地点", "ledger_entry": "地点修改"}}]}
    captures = []
    def model(**kw):
        captures.append(kw["text"])
        return ExtractionOutcome({"facts": [{"subject_type": "character", "subject_name": "林诚",
            "predicate": "location", "value": value, "confidence": "fact", "evidence": body}
            for value in ("北岸", "南岸")], "relations": [], "events": []}, attempts=1)
    monkeypatch.setattr(ledger_sync, "run_ledger_extraction", model)
    for value in ("北岸", "南岸"):
        saved = client.patch(url, json={"content": body, "ledger_sync": "background",
            "ledger_patch": patch(value), "idempotency_key": f"author-{value}"})
        assert saved.status_code == 200, saved.text
    # Consume active marker and then use a fresh explicit extraction. Old author
    # correction must not revive, but neither may it swallow the current value.
    for _ in range(2):
        result = client.post(f"/api/v1/projects/{pid}/ledger:extract", json={"node_id": ids[-1]})
        assert result.status_code == 200, result.text
        assert result.json()["counts"]["facts"]["skipped"] == 1
    with session_factory() as db:
        assert load_committed_patch(db, ids[-1]) is None
        assert [row.value for row in ledger.collect_valid(db, pid, [], ids[-1])[0]] == ["南岸"]
    assert len(captures) == 2
