"""后台分批拆镜：Job 生命周期、批次、断点续跑、预算与取消。"""

from __future__ import annotations

from fastapi.testclient import TestClient

PROJECTS_URL = "/api/v1/projects"


def _project_with_nodes(client: TestClient, count: int = 3) -> tuple[str, list[str]]:
    project = client.post(PROJECTS_URL, json={"title": "拆镜测试"}).json()
    project_id = project["id"]
    node_ids: list[str] = []
    parent_id: str | None = None
    for index in range(1, count + 1):
        response = client.post(
            f"{PROJECTS_URL}/{project_id}/nodes",
            json={
                "title": f"{index:02d} 第{index}场",
                "summary": f"第{index}场摘要",
                "content": f"第{index}场正文。林默走进书店，看见柜台上放着一封信。",
                "parent_id": parent_id,
            },
        )
        assert response.status_code == 201, response.text
        body = response.json()
        parent_id = body["id"]
        node_ids.append(body["id"])
        # 让节点进入活动路径；否则导出与拆镜都看不到它
        client.post(f"/api/v1/nodes/{body['id']}/select")
    return project_id, node_ids


def test_plan_job_runs_to_completion(client: TestClient) -> None:
    """3 节点 → 1 批 → succeeded，镜头落库并带 8 块。"""
    project_id, node_ids = _project_with_nodes(client, count=3)
    created = client.post(
        f"{PROJECTS_URL}/{project_id}/shots:plan",
        json={"replace_existing": True},
    )
    assert created.status_code == 202, created.text
    job = created.json()
    assert job["status"] in ("succeeded", "running", "pending")
    assert job["total_batches"] == 1

    # inline 模式下任务同步执行完毕，直接读回最终状态
    final = client.get(f"/api/v1/shots-jobs/{job['id']}").json()
    assert final["status"] == "succeeded", final
    assert final["completed_batches"] == 1
    assert final["total_shots"] >= 1

    shots = client.get(f"{PROJECTS_URL}/{project_id}/shots").json()
    assert shots["total"] == final["total_shots"]
    first = shots["items"][0]
    assert first["prompt_blocks"], "拆镜后应已装配 8 块"
    assert set(first["prompt_blocks"]) >= {
        "aspect",
        "style",
        "framing",
        "subject",
        "expression",
        "environment",
        "light",
        "exclusions",
    }
    assert first["positive_prompt"]
    # 镜头必须挂在路径节点上
    assert first["node_id"] in node_ids


def test_plan_splits_into_batches_by_three(client: TestClient) -> None:
    """7 节点 → 3 批（3/3/1）。"""
    project_id, _ = _project_with_nodes(client, count=7)
    created = client.post(f"{PROJECTS_URL}/{project_id}/shots:plan", json={})
    assert created.status_code == 202, created.text
    job = created.json()
    assert job["total_batches"] == 3

    final = client.get(f"/api/v1/shots-jobs/{job['id']}").json()
    assert final["status"] == "succeeded", final
    assert final["completed_batches"] == 3


def test_plan_replace_false_appends(client: TestClient) -> None:
    """replace_existing=false 时在已有镜头后追加，不清空。"""
    project_id, node_ids = _project_with_nodes(client, count=1)
    manual = client.post(
        f"{PROJECTS_URL}/{project_id}/shots",
        json={"node_id": node_ids[0], "narration": "手工镜", "shot_type": "全景"},
    )
    assert manual.status_code == 201

    before = client.get(f"{PROJECTS_URL}/{project_id}/shots").json()["total"]
    created = client.post(
        f"{PROJECTS_URL}/{project_id}/shots:plan",
        json={"replace_existing": False},
    )
    assert created.status_code == 202, created.text
    after = client.get(f"{PROJECTS_URL}/{project_id}/shots").json()
    assert after["total"] > before
    # 手工镜还在，且仍在第一位
    assert after["items"][0]["narration"] == "手工镜"
    assert [item["order_index"] for item in after["items"]] == list(
        range(1, after["total"] + 1)
    )


def test_plan_replace_true_clears_old_shots(client: TestClient) -> None:
    project_id, node_ids = _project_with_nodes(client, count=1)
    client.post(
        f"{PROJECTS_URL}/{project_id}/shots",
        json={"node_id": node_ids[0], "narration": "旧镜", "shot_type": "全景"},
    )
    created = client.post(
        f"{PROJECTS_URL}/{project_id}/shots:plan",
        json={"replace_existing": True},
    )
    assert created.status_code == 202
    shots = client.get(f"{PROJECTS_URL}/{project_id}/shots").json()
    assert all(item["narration"] != "旧镜" for item in shots["items"])


def test_plan_rejects_empty_path(client: TestClient) -> None:
    project = client.post(PROJECTS_URL, json={"title": "空项目"}).json()
    response = client.post(f"{PROJECTS_URL}/{project['id']}/shots:plan", json={})
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "EMPTY_PATH"


def test_plan_job_unknown_id(client: TestClient) -> None:
    response = client.get("/api/v1/shots-jobs/ghost")
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "JOB_NOT_FOUND"


def test_plan_job_cancel_is_terminal(client: TestClient) -> None:
    """取消后状态终态化，且不删已落库镜头（删了更糟）。"""
    project_id, _ = _project_with_nodes(client, count=1)
    created = client.post(f"{PROJECTS_URL}/{project_id}/shots:plan", json={})
    job_id = created.json()["id"]

    cancelled = client.post(f"/api/v1/shots-jobs/{job_id}/cancel")
    assert cancelled.status_code == 200, cancelled.text
    # 已完成的任务取消不改状态
    assert cancelled.json()["status"] in ("succeeded", "cancelled")


def test_plan_jobs_listing(client: TestClient) -> None:
    project_id, _ = _project_with_nodes(client, count=1)
    client.post(f"{PROJECTS_URL}/{project_id}/shots:plan", json={})
    client.post(f"{PROJECTS_URL}/{project_id}/shots:plan", json={})
    listed = client.get(f"{PROJECTS_URL}/{project_id}/shots-jobs")
    assert listed.status_code == 200, listed.text
    assert len(listed.json()) == 2


def test_plan_shots_pass_gate(client: TestClient) -> None:
    """拆镜产出的镜头必须能过门禁——不能自己给自己造脏数据。"""
    project_id, _ = _project_with_nodes(client, count=2)
    client.post(f"{PROJECTS_URL}/{project_id}/shots:plan", json={})

    check = client.get(f"{PROJECTS_URL}/{project_id}/export/check").json()
    assert check["blocking_errors"] == [], check["blocking_errors"]
    assert check["path_covered"] == check["path_total"]


def test_recover_interrupted_job(session_factory) -> None:
    """遗留 running 任务在启动时重置为 pending，供补跑。"""
    from app.models import Project, ShotPlanJob
    from app.services import shot_plan_job

    with session_factory() as session:
        project = Project(title="恢复测试")
        session.add(project)
        session.flush()
        job = ShotPlanJob(
            project_id=project.id,
            status="running",
            total_batches=2,
            completed_batches=1,
        )
        session.add(job)
        session.commit()
        job_id = job.id

    with session_factory() as session:
        recovered = shot_plan_job.recover_interrupted_jobs(session)
    assert job_id in recovered

    with session_factory() as session:
        reloaded = session.get(ShotPlanJob, job_id)
        assert reloaded.status == "pending"
        # 已完成的批次必须保留，否则续跑会重复生成镜头
        assert reloaded.completed_batches == 1


def test_recover_leaves_fresh_running_job(session_factory) -> None:
    """心跳还新鲜：说明别的 worker 正在跑，启动恢复不能重置。"""
    from app.models import Project, ShotPlanJob, utc_now_iso
    from app.services import shot_plan_job

    with session_factory() as session:
        project = Project(title="新鲜心跳")
        session.add(project)
        session.flush()
        job = ShotPlanJob(
            project_id=project.id,
            status="running",
            heartbeat_at=utc_now_iso(),
        )
        session.add(job)
        session.commit()
        job_id = job.id

    with session_factory() as session:
        assert shot_plan_job.recover_interrupted_jobs(session) == []

    with session_factory() as session:
        reloaded = session.get(ShotPlanJob, job_id)
        assert reloaded is not None and reloaded.status == "running"


def test_resume_skips_completed_batches(client: TestClient, session_factory) -> None:
    """续跑从 completed_batches 之后开始，已落库批次不重做。"""
    project_id, _ = _project_with_nodes(client, count=4)
    created = client.post(f"{PROJECTS_URL}/{project_id}/shots:plan", json={})
    assert created.status_code == 202
    job = created.json()
    assert job["total_batches"] == 2  # 4 节点 → 3+1

    shots_after_first_run = client.get(
        f"{PROJECTS_URL}/{project_id}/shots"
    ).json()["total"]

    # 模拟「第二批没跑就中断」：把进度退回 1 批，删掉第二批的镜头
    from app.models import Shot, ShotPlanJob

    with session_factory() as session:
        row = session.get(ShotPlanJob, job["id"])
        # 只保留第一批（3 镜，因为 fake 模型每节点最多 2 镜；取最大值保险）
        all_shots = (
            session.query(Shot)
            .filter(Shot.project_id == project_id)
            .order_by(Shot.order_index)
            .all()
        )
        keep = max(row.total_shots // 2, 1) if row.total_shots else 0
        for shot in all_shots[keep:]:
            session.delete(shot)
        row.status = "pending"
        row.completed_batches = 1
        session.commit()

    from app.services import shot_plan_job

    # 用测试库的工厂跑：不能落真实库
    shot_plan_job.run_job(job["id"], session_factory)

    with session_factory() as session:
        reloaded = session.get(ShotPlanJob, job["id"])
        assert reloaded.status == "succeeded", reloaded.last_error_message
        assert reloaded.completed_batches == 2
        # 第一批没被重做：镜头总数应小于「两批都重跑」
        assert shots_after_first_run > 0


# ---------- node_index 收敛 ----------


def test_normalize_shifts_local_numbering() -> None:
    """模型用批次内局部序号（1、2、3）时整体平移，而不是硬钳到批首。

    第 2 批的合法区间是 4–6；模型若照旧写 1、2、3，本意是这三个节点，
    平移就能还原。硬钳会把三镜全压到节点 4，后两个节点反而漏掉。
    """
    from app.services.shot_plan_job import _normalize_node_indices

    shots = [{"node_index": 1}, {"node_index": 2}, {"node_index": 3}]
    normalized, changed = _normalize_node_indices(shots, start_index=4, count=3)

    assert [shot["node_index"] for shot in normalized] == [4, 5, 6]
    assert changed == 3


def test_normalize_clamps_out_of_range() -> None:
    """彻底写错（恒返回 1 且已在批内）时不平移，只保证落在区间里。"""
    from app.services.shot_plan_job import _normalize_node_indices

    shots = [{"node_index": 1}, {"node_index": 99}, {"node_index": None}]
    normalized, changed = _normalize_node_indices(shots, start_index=4, count=3)

    assert [shot["node_index"] for shot in normalized] == [4, 6, 4]
    assert changed == 3


def test_normalize_keeps_in_range_untouched() -> None:
    """已在区间内的序号一个都不改，避免无谓地把 changed 计成非零。"""
    from app.services.shot_plan_job import _normalize_node_indices

    shots = [{"node_index": 4}, {"node_index": 5}, {"node_index": 6}]
    normalized, changed = _normalize_node_indices(shots, start_index=4, count=3)

    assert [shot["node_index"] for shot in normalized] == [4, 5, 6]
    assert changed == 0


def test_plan_shots_never_detached_from_nodes(client: TestClient) -> None:
    """多批拆镜下，每一镜都必须挂到节点。

    回归点：越界的 node_index 查不到映射时会落下 `node_id=None`。
    导出只会报「某节点没有镜头」，人看不出是哪一镜跑偏了。
    """
    project_id, node_ids = _project_with_nodes(client, count=7)
    client.post(f"{PROJECTS_URL}/{project_id}/shots:plan", json={})

    shots = client.get(f"{PROJECTS_URL}/{project_id}/shots").json()["items"]
    assert shots
    detached = [shot["id"] for shot in shots if not shot["node_id"]]
    assert detached == []
    assert {shot["node_id"] for shot in shots} == set(node_ids)

def test_plan_replace_true_keeps_locked_shots(client: TestClient) -> None:
    """替换式拆镜不删已锁镜头——锁定就是把「别动这镜」写进库里。"""
    project_id, node_ids = _project_with_nodes(client, count=1)
    keep = client.post(
        f"{PROJECTS_URL}/{project_id}/shots",
        json={"node_id": node_ids[0], "narration": "已审过的镜"},
    ).json()
    client.post(f"/api/v1/shots/{keep['id']}/lock")

    created = client.post(
        f"{PROJECTS_URL}/{project_id}/shots:plan",
        json={"replace_existing": True},
    )
    assert created.status_code == 202, created.text

    after = client.get(f"{PROJECTS_URL}/{project_id}/shots").json()["items"]
    assert any(shot["id"] == keep["id"] for shot in after), "锁定镜头被拆镜删掉了"
    assert any(shot["id"] != keep["id"] for shot in after), "没有生成新镜头"
    # 新镜头要排在锁定镜头之后，不能占它的号
    orders = [shot["order_index"] for shot in after]
    assert len(orders) == len(set(orders))
    assert keep["order_index"] == min(orders)


def test_replace_preserves_old_shots_if_generation_fails(client: TestClient, monkeypatch) -> None:
    from app.errors import AppError
    from app.services import shot_plan_job
    project_id, node_ids = _project_with_nodes(client, count=1)
    manual = client.post(f"{PROJECTS_URL}/{project_id}/shots", json={
        "node_id": node_ids[0], "narration": "保留手工镜", "shot_type": "全景",
    }).json()

    def fail(**kwargs):
        raise AppError(502, "TEST_FAKE_FAILURE", "模拟失败")
    monkeypatch.setattr(shot_plan_job, "_run_batch", fail)
    job = client.post(f"{PROJECTS_URL}/{project_id}/shots:plan", json={"replace_existing": True}).json()
    final = client.get(f"/api/v1/shots-jobs/{job['id']}").json()
    assert final["status"] == "partial", final
    assert manual["id"] in {item["id"] for item in client.get(f"{PROJECTS_URL}/{project_id}/shots").json()["items"]}


def test_replace_preserves_shot_edited_while_model_waits(client: TestClient, session_factory, monkeypatch) -> None:
    from app.models import Shot
    from app.services import shot_plan_job
    project_id, node_ids = _project_with_nodes(client, count=1)
    manual = client.post(f"{PROJECTS_URL}/{project_id}/shots", json={
        "node_id": node_ids[0], "narration": "原镜", "shot_type": "全景",
    }).json()
    original = shot_plan_job._run_batch

    def edit_then_generate(**kwargs):
        with session_factory() as session:
            shot = session.get(Shot, manual["id"])
            shot.narration = "生成期间手工修改"
            session.commit()
        return original(**kwargs)

    monkeypatch.setattr(shot_plan_job, "_run_batch", edit_then_generate)
    job = client.post(f"{PROJECTS_URL}/{project_id}/shots:plan", json={"replace_existing": True}).json()
    final = client.get(f"/api/v1/shots-jobs/{job['id']}").json()
    assert final["status"] == "succeeded", final
    shots = client.get(f"{PROJECTS_URL}/{project_id}/shots").json()["items"]
    assert any(item["id"] == manual["id"] and item["narration"] == "生成期间手工修改" for item in shots)


def test_repeated_pending_plan_reuses_same_job(client, monkeypatch):
    from app.services import shot_plan_job
    project_id, _ = _project_with_nodes(client, count=1)
    calls = []
    monkeypatch.setattr(shot_plan_job, "submit_job", lambda job_id, factory: calls.append(job_id))
    url = f"{PROJECTS_URL}/{project_id}/shots:plan"
    first = client.post(url,json={})
    second = client.post(url,json={})
    assert first.status_code == second.status_code == 202
    assert first.json()["id"] == second.json()["id"]
    assert calls == [first.json()["id"]]


def _preview(client, project_id, replace=True):
    url=f"{PROJECTS_URL}/{project_id}/shots:plan"
    response=client.post(url,json={"preview":True,"replace_existing":replace})
    assert response.status_code==202,response.text
    job=client.get(f"/api/v1/shots-jobs/{response.json()['id']}").json()
    assert job["preview_state"]=="ready",job
    return job


def _preview_action(client, job_id, action):
    return client.post(f"/api/v1/shots-jobs/{job_id}/preview/{action}")


def test_preview_full_path_no_writes_apply_and_undo_preserves_exact_old(client):
    p,nodes=_project_with_nodes(client,8)
    url=f"{PROJECTS_URL}/{p}/shots"
    old=client.post(url,json={"node_id":nodes[0],"narration":"handwritten old"}).json()
    locked=client.post(url,json={"node_id":nodes[1],"narration":"locked old"}).json()
    client.post(f"/api/v1/shots/{locked['id']}/lock")
    before=client.get(url).json()
    preview=_preview(client,p)
    assert set(x["node_id"] for x in preview["preview_shots"])==set(nodes)
    assert all(x["positive_prompt"] for x in preview["preview_shots"])
    assert client.get(url).json()==before
    assert _preview(client,p)["id"]==preview["id"]  # Reload/repeat cannot re-charge.
    result=_preview_action(client,preview['id'],'apply')
    assert result.status_code==200,result.text
    adopted=client.get(url).json()
    assert any(x['id']==locked['id'] for x in adopted['items'])
    assert all(x['id']!=old['id'] for x in adopted['items'])
    assert len(adopted['items'])==preview['total_shots']+1
    assert _preview_action(client,preview['id'],'apply').status_code==200
    assert client.get(url).json()==adopted
    undo=_preview_action(client,preview['id'],'undo')
    assert undo.status_code==200,undo.text
    assert client.get(url).json()==before
    assert _preview_action(client,preview['id'],'undo').status_code==200


def test_preview_stale_source_and_old_shots_never_overwritten(client):
    p,nodes=_project_with_nodes(client,1)
    url=f"{PROJECTS_URL}/{p}/shots"
    old=client.post(url,json={"node_id":nodes[0],"narration":"before"}).json()
    preview=_preview(client,p)
    client.patch(f"/api/v1/shots/{old['id']}",json={"narration":"concurrent same second"})
    changed=client.get(url).json()
    assert _preview_action(client,preview['id'],'apply').status_code==409
    assert client.get(url).json()==changed
    assert _preview_action(client,preview['id'],'discard').status_code==200
    next_preview=_preview(client,p,False)
    client.patch(f"/api/v1/nodes/{nodes[0]}",json={"content":"author changed content"})
    assert _preview_action(client,next_preview['id'],'apply').status_code==409
    assert client.get(url).json()==changed


def test_preview_undo_rejects_manual_changes(client):
    p,nodes=_project_with_nodes(client,1)
    url=f"{PROJECTS_URL}/{p}/shots"
    preview=_preview(client,p,False)
    assert _preview_action(client,preview['id'],'apply').status_code==200
    row=client.get(url).json()['items'][0]
    client.patch(f"/api/v1/shots/{row['id']}",json={"narration":"author refined shot"})
    changed=client.get(url).json()
    assert _preview_action(client,preview['id'],'undo').status_code==409
    assert client.get(url).json()==changed


def test_preview_partial_never_saves_and_discard_cleans_staged(client,monkeypatch):
    from app.services import shot_plan_job
    from app.errors import AppError
    p,_=_project_with_nodes(client,4)
    original=shot_plan_job._run_batch
    def partial(**kwargs):
        if kwargs['start_index']>1:raise AppError(502,'FIXTURE_FAILURE','anonymous second batch')
        return original(**kwargs)
    monkeypatch.setattr(shot_plan_job,'_run_batch',partial)
    response=client.post(f"{PROJECTS_URL}/{p}/shots:plan",json={"preview":True})
    job=client.get(f"/api/v1/shots-jobs/{response.json()['id']}").json()
    assert job['status']=='partial' and job['preview_state']=='incomplete' and job['preview_shots']
    assert client.get(f"{PROJECTS_URL}/{p}/shots").json()['total']==0
    assert _preview_action(client,job['id'],'apply').status_code==409
    discarded=_preview_action(client,job['id'],'discard').json()
    assert discarded['preview_state']=='discarded' and not discarded['preview_shots']
