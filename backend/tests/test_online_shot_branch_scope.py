"""Real SW14 sibling-path regression. All storage/model calls are isolated."""
import pytest

from app.models import Node
from app.services import shot_plan_job
from test_remediation_selection import chain


def _branches(client, db_session, *, b_shots=True):
    project, path = chain(db_session, ["共同根：青禾由南门走向渡口。"], "A线")
    root, a = path
    a.content = "青禾在记录本写下北门位置。"
    b = Node(project_id=project.id, parent_id=root.id, title="B线",
             summary="南门赤钥", content="B线独占桐木赤钥。青禾到南门找到赤色桐木钥匙。")
    db_session.add(b)
    db_session.commit()
    url = f"/api/v1/projects/{project.id}/shots"
    rows = {}
    def add(key, node, narration, **kwargs):
        response = client.post(url, json={"node_id": node.id if node else None, "narration": narration,
                                          "end_state": narration, **kwargs})
        assert response.status_code == 201, response.text
        rows[key] = response.json()["id"]
    add("root", root, "共同根末镜：青禾在渡口")
    add("a1", a, "A线独占北门第一镜")
    add("a2", a, "A线独占北门末镜：青禾执笔记录北门位置")
    if b_shots:
        add("b1", b, "B线独占南门第一镜")
        add("b2", b, "B线独占南门锁定镜")
        assert client.post(f"/api/v1/shots/{rows['b2']}/lock").status_code == 200
    assert client.post(f"/api/v1/nodes/{b.id}/select").status_code == 200
    return project.id, root.id, a.id, b.id, url, rows


def _list(client, url, current=False):
    result = client.get(url, params={"current_path": str(current).lower()})
    assert result.status_code == 200, result.text
    return result.json()["items"]


def _start_plan(client, project_id, *, preview, replace):
    result = client.post(f"/api/v1/projects/{project_id}/shots:plan",
                         json={"preview": preview, "replace_existing": replace})
    assert result.status_code == 202, result.text
    job = client.get(f"/api/v1/shots-jobs/{result.json()['id']}").json()
    assert job["status"] == "succeeded", job
    return job


def _issues(client, url):
    result = client.get(f"{url}/checks")
    assert result.status_code == 200, result.text
    return result.json()["checks"]["issues"]


def _no_off_path_or_order(issues):
    assert all("路径之外" not in i["message"] and i["code"] != "E09_ORDER" for i in issues), issues


def test_initial_append_uses_current_shared_root_not_other_branch_tail(client, db_session, monkeypatch):
    project, root, a, b, url, ids = _branches(client, db_session, b_shots=False)
    # Match the online report exactly: root and A have formal shots, B is empty.
    previous = []
    original = shot_plan_job.build_plan_prompt
    def capture(**kwargs):
        previous.append(kwargs["previous_end_state"])
        return original(**kwargs)
    monkeypatch.setattr(shot_plan_job, "build_plan_prompt", capture)
    issues = _issues(client, url)
    # Still honestly report the missing B chapter. Never ask to delete A.
    assert any("路径第 2 个节点没有任何镜头" in i["message"] for i in issues)
    _no_off_path_or_order(issues)
    assert {row["id"] for row in _list(client, url, True)} == {ids["root"]}
    assert len(_list(client, url)) == 3
    before = _list(client, url)
    job = _start_plan(client, project, preview=True, replace=False)
    assert previous == ["共同根末镜：青禾在渡口"]
    assert {r["node_id"] for r in job["preview_shots"]} == {root, b}
    assert _list(client, url) == before
    assert client.post(f"/api/v1/shots-jobs/{job['id']}/preview/apply").status_code == 200
    after = _list(client, url)
    assert all(any(row["id"] == old and "北门" in row["narration"] for row in after)
               for old in (ids["a1"], ids["a2"]))
    _no_off_path_or_order(_issues(client, url))
    assert client.post(f"/api/v1/nodes/{a}/select").status_code == 200
    _no_off_path_or_order(_issues(client, url))
    assert {row["id"] for row in _list(client, url, True)} >= {ids["a1"], ids["a2"]}


@pytest.mark.parametrize("entrypoint", ["preview", "background", "sync"])
def test_replace_only_current_path_keeps_sibling_content_locked_and_relative_order(
    client, db_session, entrypoint
):
    project, root, a, b, url, ids = _branches(client, db_session)
    # Sibling retains both unlocked and locked originals.
    assert client.post(f"/api/v1/shots/{ids['a2']}/lock").status_code == 200
    before = _list(client, url)
    old_a = [r for r in before if r["node_id"] == a]
    if entrypoint == "preview":
        job = _start_plan(client, project, preview=True, replace=True)
        assert _list(client, url) == before
        response = client.post(f"/api/v1/shots-jobs/{job['id']}/preview/apply")
        assert response.status_code == 200, response.text
    elif entrypoint == "background":
        _start_plan(client, project, preview=False, replace=True)
    else:
        response = client.post(f"{url}:generate", json={"replace_existing": True})
        assert response.status_code == 200, response.text
    after = _list(client, url)
    sibling = [r for r in after if r["node_id"] == a]
    # Content/association/lock and relative order are unchanged; a shared-root
    # insertion can shift absolute order-index slots.
    comparable = lambda rows: [{k: r[k] for k in ("id", "narration", "node_id", "approved_at", "end_state")}
                               for r in rows]
    assert comparable(sibling) == comparable(old_a)
    assert ids["b2"] in {r["id"] for r in after}
    assert ids["b1"] not in {r["id"] for r in after}
    assert ids["root"] not in {r["id"] for r in after}
    assert all(r["node_id"] != a for r in _list(client, url, True))
    _no_off_path_or_order(_issues(client, url))
    if entrypoint == "preview":
        assert client.post(f"/api/v1/shots-jobs/{job['id']}/preview/undo").status_code == 200
        assert _list(client, url) == before
    assert client.post(f"/api/v1/nodes/{a}/select").status_code == 200
    _no_off_path_or_order(_issues(client, url))


def test_same_project_ready_preview_isolated_by_path(client, db_session):
    project, root, a, b, url, ids = _branches(client, db_session)
    assert client.post(f"/api/v1/nodes/{a}/select").status_code == 200
    job_a = _start_plan(client, project, preview=True, replace=True)
    before = _list(client, url)
    assert client.post(f"/api/v1/nodes/{b}/select").status_code == 200
    stale = client.post(f"/api/v1/shots-jobs/{job_a['id']}/preview/apply")
    assert stale.status_code == 409, stale.text
    assert _list(client, url) == before
    job_b = _start_plan(client, project, preview=True, replace=True)
    assert job_b["id"] != job_a["id"]
    assert {r["node_id"] for r in job_b["preview_shots"]} == {root, b}
    scoped = client.get(f"/api/v1/projects/{project}/shots-jobs", params={"current_path": True}).json()
    assert {r["id"] for r in scoped} == {job_b["id"]}
    assert len(client.get(f"/api/v1/projects/{project}/shots-jobs").json()) == 2
    assert _list(client, url) == before


def test_scoped_list_reorder_and_batch_lock_preserve_legacy_all_list(client, db_session):
    project, root, a, b, url, ids = _branches(client, db_session)
    # Historically permitted node-less manual shots are visible in all scopes.
    manual = client.post(url, json={"narration": "共享未绑定手工镜"}).json()
    current = _list(client, url, True)
    assert {r["id"] for r in current} == {ids["root"], ids["b1"], ids["b2"], manual["id"]}
    old_a = [r for r in _list(client, url) if r["node_id"] == a]
    order = [ids["root"], ids["b2"], ids["b1"], manual["id"]]
    assert client.post(f"{url}/reorder", json={"order": order}).status_code == 422
    reordered = client.post(f"{url}/reorder", params={"current_path": True},
                            json={"order": order})
    assert reordered.status_code == 200, reordered.text
    assert [r["id"] for r in reordered.json()["items"]] == order
    assert [r for r in _list(client, url) if r["node_id"] == a] == old_a
    lock = client.post(f"{url}:lock", params={"current_path": True}, json={})
    assert lock.status_code == 200
    assert {r["id"] for r in lock.json()["shots"]} == {ids["root"], ids["b1"], manual["id"]}
    assert [r for r in _list(client, url) if r["node_id"] == a] == old_a


def test_append_first_root_never_inherits_a_later_node_on_same_path(client, db_session, monkeypatch):
    project, root, a, b, url, ids = _branches(client, db_session)
    previous = []
    original = shot_plan_job.build_plan_prompt
    def capture(**kwargs):
        previous.append(kwargs["previous_end_state"])
        return original(**kwargs)
    monkeypatch.setattr(shot_plan_job, "build_plan_prompt", capture)
    _start_plan(client, project, preview=True, replace=False)
    assert previous == ["共同根末镜：青禾在渡口"]


@pytest.mark.parametrize("preview", [True, False])
def test_path_switch_during_background_generation_preserves_both_branches(
    client, db_session, session_factory, monkeypatch, preview,
):
    from app.models import Project
    from app.path_service import select_node
    project, root, a, b, url, ids = _branches(client, db_session)
    before = _list(client, url)
    original = shot_plan_job._run_batch
    def switch_after_model(**kwargs):
        result = original(**kwargs)
        with session_factory() as session:
            select_node(session, session.get(Project, project), session.get(Node, a))
            session.commit()
        return result
    monkeypatch.setattr(shot_plan_job, "_run_batch", switch_after_model)
    response = client.post(f"/api/v1/projects/{project}/shots:plan",
                           json={"preview": preview, "replace_existing": True})
    assert response.status_code == 202, response.text
    result = client.get(f"/api/v1/shots-jobs/{response.json()['id']}").json()
    assert result["status"] == "cancelled", result
    assert result["last_error_code"] == "PLAN_SOURCE_CHANGED"
    assert _list(client, url) == before


def test_path_switch_during_sync_generation_preserves_both_branches(client, db_session, monkeypatch):
    from app.models import Project
    from app.path_service import select_node
    from app.routers import shots
    project, root, a, b, url, ids = _branches(client, db_session)
    before = _list(client, url)
    original = shots._generate_json
    def switch_after_model(**kwargs):
        result = original(**kwargs)
        session = kwargs["session"]
        select_node(session, session.get(Project, project), session.get(Node, a))
        session.commit()
        return result
    monkeypatch.setattr(shots, "_generate_json", switch_after_model)
    result = client.post(f"{url}:generate",json={"replace_existing": True})
    assert result.status_code == 409, result.text
    assert result.json()["error"]["code"] == "PLAN_SOURCE_CHANGED"
    assert _list(client, url) == before


def test_pending_other_path_not_reused_or_charged(client, db_session, monkeypatch):
    project, root, a, b, url, ids = _branches(client, db_session)
    before = _list(client, url)
    calls = []
    monkeypatch.setattr(shot_plan_job, "submit_job", lambda job_id, factory: calls.append(job_id))
    plan_url = f"/api/v1/projects/{project}/shots:plan"
    first = client.post(plan_url, json={"preview": True})
    assert first.status_code == 202, first.text
    assert client.post(f"/api/v1/nodes/{a}/select").status_code == 200
    second = client.post(plan_url, json={"preview": True})
    assert second.status_code == 409, second.text
    assert second.json()["error"]["code"] == "PLAN_PATH_CHANGED"
    assert calls == [first.json()["id"]]
    assert client.get(f"/api/v1/projects/{project}/shots-jobs",params={"current_path":True}).json() == []
    assert _list(client, url) == before


def test_old_ready_preview_with_possible_other_branch_tail_is_never_adoptable(client, db_session):
    from app.models import ShotPlanJob
    from app.schemas import dump_json_value
    project, root, a, b, url, ids = _branches(client, db_session)
    job = _start_plan(client, project, preview=True, replace=True)
    old = db_session.get(ShotPlanJob, job["id"])
    snapshot = shot_plan_job._snapshot(old)
    snapshot.pop("branch_scope_version")
    old.result_json = dump_json_value(snapshot)
    db_session.commit()
    before = _list(client,url)
    result = client.post(f"/api/v1/shots-jobs/{job['id']}/preview/apply")
    assert result.status_code == 409, result.text
    assert result.json()["error"]["code"] == "PLAN_PREVIEW_STALE"
    assert _list(client,url) == before
    assert client.post(f"/api/v1/shots-jobs/{job['id']}/preview/discard").status_code == 200


def test_undo_after_sibling_branch_edit_refuses_without_overwrite(client, db_session):
    project, root, a, b, url, ids = _branches(client, db_session)
    job = _start_plan(client, project, preview=True, replace=True)
    assert client.post(f"/api/v1/shots-jobs/{job['id']}/preview/apply").status_code == 200
    assert client.post(f"/api/v1/nodes/{a}/select").status_code == 200
    changed = client.patch(f"/api/v1/shots/{ids['a1']}", json={"narration": "A线作者新增明确修改"})
    assert changed.status_code == 200, changed.text
    exact_after = _list(client,url)
    # While A is active and after returning to B, the stale undo must reject.
    stale = client.post(f"/api/v1/shots-jobs/{job['id']}/preview/undo")
    assert stale.status_code == 409
    assert _list(client,url) == exact_after
    assert client.post(f"/api/v1/nodes/{b}/select").status_code == 200
    stale = client.post(f"/api/v1/shots-jobs/{job['id']}/preview/undo")
    assert stale.status_code == 409
    assert _list(client,url) == exact_after
    assert any(r["id"]==ids["a1"] and r["narration"]=="A线作者新增明确修改" for r in exact_after)




def test_valid_first_batch_remains_on_frozen_path_when_second_batch_switches(client, db_session, session_factory, monkeypatch):
    from app.models import Project
    from app.path_service import select_node
    project, root, a, b, url, ids = _branches(client, db_session)
    parent = b
    extra = []
    for number in (3,4):
        response = client.post(f"/api/v1/projects/{project}/nodes", json={
            "parent_id": parent, "title": f"B{number}", "summary": "独立B后章",
            "content": f"独立B后章第{number}章。",
        })
        assert response.status_code == 201, response.text
        parent = response.json()["id"]
        extra.append(parent)
    assert client.post(f"/api/v1/nodes/{parent}/select").status_code == 200
    before = _list(client,url)
    original = shot_plan_job._run_batch
    def switch_second_batch(**kwargs):
        result = original(**kwargs)
        if kwargs["start_index"] > 1:
            with session_factory() as session:
                select_node(session, session.get(Project,project), session.get(Node,a))
                session.commit()
        return result
    monkeypatch.setattr(shot_plan_job, "_run_batch", switch_second_batch)
    response = client.post(f"/api/v1/projects/{project}/shots:plan",
                           json={"preview":False,"replace_existing":True})
    assert response.status_code == 202, response.text
    result = client.get(f"/api/v1/shots-jobs/{response.json()['id']}").json()
    assert result["status"] == "cancelled" and result["completed_batches"] == 1
    after = _list(client,url)
    old_by_id = {row["id"]:row for row in before}
    after_by_id = {row["id"]:row for row in after}
    assert set(old_by_id) <= set(after_by_id)
    for sid,row in old_by_id.items():
        assert {k:after_by_id[sid][k] for k in ("id","node_id","narration","approved_at","end_state")} == {
            k:row[k] for k in ("id","node_id","narration","approved_at","end_state")}
    added = [row for row in after if row["id"] not in old_by_id]
    assert added and {row["node_id"] for row in added} == {root,b,extra[0]}
    assert a not in {row["node_id"] for row in added} and extra[1] not in {row["node_id"] for row in added}
    _no_off_path_or_order(_issues(client,url))


@pytest.mark.parametrize("operation", ["lock", "reorder", "plan", "sync", "delete", "checks", "list", "jobs"])
def test_stale_expected_leaf_is_rejected_before_any_wrong_branch_effect(client, db_session, monkeypatch, operation):
    from app.routers import shots
    project, root, a, b, url, ids = _branches(client, db_session)
    # B UI retained the prior leaf, another device/normal tab selects A.
    assert client.post(f"/api/v1/nodes/{a}/select").status_code == 200
    before = _list(client,url)
    params = {"current_path": True, "expected_active_leaf": b}
    calls = []
    old_submit = shot_plan_job.submit_job
    old_generate = shots._generate_json
    monkeypatch.setattr(shot_plan_job, "submit_job", lambda *args: calls.append("plan"))
    monkeypatch.setattr(shots, "_generate_json", lambda **kwargs: (calls.append("sync"), old_generate(**kwargs))[1])
    if operation == "lock":
        response=client.post(f"{url}:lock",params=params,json={})
    elif operation == "reorder":
        response=client.post(f"{url}/reorder",params=params,json={"order":[ids["root"],ids["b1"],ids["b2"]]})
    elif operation == "plan":
        response=client.post(f"{url}:plan",params=params,json={"preview":True})
    elif operation == "sync":
        response=client.post(f"{url}:generate",params=params,json={"replace_existing":True})
    elif operation == "delete":
        response=client.delete(f"/api/v1/shots/{ids['b1']}",params=params)
    elif operation == "checks":
        response=client.get(f"{url}/checks",params=params)
    elif operation == "list":
        response=client.get(url,params=params)
    else:
        response=client.get(f"/api/v1/projects/{project}/shots-jobs",params=params)
    assert response.status_code == 409,response.text
    assert response.json()["error"]["code"] == "PLAN_PATH_CHANGED"
    assert _list(client,url)==before
    assert calls == []
    assert client.get(f"/api/v1/projects/{project}/shots-jobs").json() == []


def test_expected_leaf_success_and_legacy_current_path_compatibility(client, db_session):
    project, root, a, b, url, ids = _branches(client, db_session)
    params={"current_path":True, "expected_active_leaf":b}
    scoped=client.get(url,params=params)
    assert scoped.status_code==200,scoped.text
    assert {r["id"] for r in scoped.json()["items"]} == {ids["root"],ids["b1"],ids["b2"]}
    assert client.get(url).json()["total"]==5
    assert client.get(f"{url}/checks",params=params).status_code==200
    locked=client.post(f"{url}:lock",params=params,json={})
    assert locked.status_code==200,locked.text
    assert set(r["id"] for r in locked.json()["shots"])=={ids["root"],ids["b1"]}
    wrong=client.delete(f"/api/v1/shots/{ids['a1']}",params=params)
    assert wrong.status_code==409
    assert ids["a1"] in {r["id"] for r in _list(client,url)}


@pytest.mark.parametrize("action", ["apply","undo"])
def test_expected_leaf_guard_applies_to_preview_decision(client,db_session,action):
    project,root,a,b,url,ids=_branches(client,db_session)
    job=_start_plan(client,project,preview=True,replace=True)
    if action=="undo":
        assert client.post(f"/api/v1/shots-jobs/{job['id']}/preview/apply").status_code==200
    before=_list(client,url)
    # Caller supplied wrong visible leaf even though job matches current one.
    response=client.post(f"/api/v1/shots-jobs/{job['id']}/preview/{action}",
                         params={"expected_active_leaf":a})
    assert response.status_code==409,response.text
    assert response.json()["error"]["code"]=="PLAN_PATH_CHANGED"
    assert _list(client,url)==before
    good=client.post(f"/api/v1/shots-jobs/{job['id']}/preview/{action}",
                     params={"expected_active_leaf":b})
    assert good.status_code==200,good.text


def test_empty_leaf_expected_can_lock_shared_unbound_without_touching_other_projects(client):
    p=client.post("/api/v1/projects",json={"title":"空路径手工镜"}).json()
    url=f"/api/v1/projects/{p['id']}/shots"
    manual=client.post(url,json={"narration":"共用未绑定"}).json()
    params={"current_path":True,"expected_active_leaf":""}
    assert client.get(url,params=params).status_code==200
    response=client.post(f"{url}:lock",params=params,json={})
    assert response.status_code==200,response.text
    assert [row["id"] for row in response.json()["shots"]]==[manual["id"]]
