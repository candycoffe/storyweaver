# -*- coding: utf-8 -*-
"""长篇性能基准：合成「多章正文 + 未选中候选叶子」的临时库，测主要只读端点的耗时与 SQL 次数。

用法（在 backend 目录下）：

    uv run python scripts/perf_longform_bench.py
    uv run python scripts/perf_longform_bench.py --chapters 400 --leaves-per-chapter 1 --repeats 2

脚本只在临时目录建库、使用 fake provider，不触碰本地数据与真实模型。
"""
from __future__ import annotations

import argparse
import json
import os
import re
import statistics
import sys
import tempfile
import time
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chapters", type=int, default=1000)
    parser.add_argument("--paragraphs", type=int, default=40)
    parser.add_argument("--leaves-per-chapter", type=int, default=1)
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--json-out", type=Path, default=None)
    args = parser.parse_args()

    tmp = Path(tempfile.mkdtemp(prefix="sw-longform-"))
    db = tmp / "perf.db"
    os.environ.update(
        STORYWEAVER_LLM_PROVIDER="fake",
        STORYWEAVER_LLM_MODEL="fake-perf",
        STORYWEAVER_DEEPSEEK_API_KEY="",
        STORYWEAVER_MINIMAX_API_KEY="",
        STORYWEAVER_DATABASE_URL=f"sqlite:///{db.as_posix()}",
        STORYWEAVER_UPLOAD_DIR=str(tmp / "uploads"),
        STORYWEAVER_SUMMARY_REFRESH_ENABLED="false",
        STORYWEAVER_LEDGER_SYNC_INLINE="true",
        STORYWEAVER_AGENT_INLINE="true",
        STORYWEAVER_ACCESS_LOG_ENABLED="false",
        STORYWEAVER_CONTEXT_BUDGET_CHARS="20000",
        STORYWEAVER_CONTEXT_TOTAL_BUDGET_CHARS="30000",
    )

    from fastapi.testclient import TestClient
    from sqlalchemy import event, insert, update
    from sqlalchemy.orm import sessionmaker

    from app.db import create_engine_for, get_db, init_db
    from app.main import app
    from app.models import (
        CharacterRelation,
        NarrativeEvent,
        NarrativeFact,
        Node,
        NodeRevision,
        NodeSummary,
        OutlineItem,
        Project,
        SettingItem,
        new_id,
        utc_now_iso,
    )
    from app.services.ledger_sync import content_hash

    engine = create_engine_for(f"sqlite:///{db.as_posix()}")
    init_db(engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    sql_log: list[str] = []

    @event.listens_for(engine, "before_cursor_execute")
    def _capture(conn, cursor, statement, parameters, context, executemany):
        if statement.lstrip().upper().startswith("SELECT"):
            sql_log.append(statement)

    chapters = args.chapters
    with factory() as session:
        project = Project(id=new_id(), title="长篇性能基准", inspiration="基准", theme="悬疑")
        session.add(project)
        session.flush()
        pid = project.id
        now = utc_now_iso()
        nodes: list[dict] = []
        summaries: list[dict] = []
        revisions: list[dict] = []
        path_ids: list[str] = []
        parent_id = None
        for i in range(chapters):
            nid = new_id()
            content = "\n".join(
                f"第{i}章第{j}段。黎澜沿着河岸往前走，青瓷瓶在包袱里发出轻响，远处的灯影摇晃。"
                for j in range(args.paragraphs)
            )
            nodes.append(
                dict(
                    id=nid, project_id=pid, parent_id=parent_id, selected_child_id=None,
                    title=f"第{i + 1}章 河岸", summary=f"第{i + 1}章摘要：黎澜沿河岸前行。",
                    core=f"核心{i}", content=content, writing_mode="human", status="selected",
                    source="human", generation_batch=None, is_placeholder=0, is_ending=0,
                    order_index=i, position_x=None, position_y=None, content_generation=0,
                    created_at=now, updated_at=now,
                )
            )
            summaries.append(
                dict(
                    id=new_id(), project_id=pid, node_id=nid, revision_id=None,
                    source_hash=content_hash(content),
                    summary=f"第{i + 1}章摘要：黎澜沿河岸前行，青瓷瓶轻响。",
                    source_refs_json="[]", status="active", content_generation=0,
                    created_at=now, updated_at=now,
                )
            )
            if chapters - 100 <= i < chapters - 2:
                for seq in (1, 2):
                    revisions.append(
                        dict(
                            id=new_id(), node_id=nid, title=f"第{i + 1}章 旧稿",
                            summary="旧", core="旧", content=content[:1200], seq=seq,
                            created_at=now,
                        )
                    )
            path_ids.append(nid)
            parent_id = nid
        links = [(nodes[idx]["id"], nodes[idx + 1]["id"]) for idx in range(len(nodes) - 1)]
        for i in range(1, chapters):
            for slot in range(args.leaves_per_chapter):
                nodes.append(
                    dict(
                        id=new_id(), project_id=pid, parent_id=path_ids[i - 1],
                        selected_child_id=None, title=f"第{i + 1}章 候选{slot + 1}",
                        summary=f"候选摘要{i}-{slot}", core="候选",
                        content="候选正文，铜铃在雨夜里响了一声又一声。" * 20,
                        writing_mode="human", status="candidate", source="ai",
                        generation_batch=1, is_placeholder=0, is_ending=0,
                        order_index=i + 1000 + slot, position_x=None, position_y=None,
                        content_generation=0, created_at=now, updated_at=now,
                    )
                )
        session.execute(insert(Node), nodes)
        for source_id, target_id in links:
            session.execute(update(Node).where(Node.id == source_id).values(selected_child_id=target_id))
        session.execute(insert(NodeSummary), summaries)
        if revisions:
            session.execute(insert(NodeRevision), revisions)
        session.execute(
            insert(OutlineItem),
            [
                dict(id=new_id(), project_id=pid, order_index=i, source="human",
                     text=f"大纲第{i + 1}条：主角在河岸发现线索。", created_at=now, updated_at=now)
                for i in range(40)
            ],
        )
        session.execute(
            insert(NarrativeFact),
            [
                dict(id=new_id(), project_id=pid, subject_type="character", subject_id=None,
                     subject_name=f"人物{i % 20}", predicate="持有", value=f"物品{i}",
                     valid_from_node=path_ids[(i * 5) % chapters], valid_to_node=None,
                     status="active", confidence="fact", evidence="原文", source="author",
                     created_at=now, updated_at=now)
                for i in range(200)
            ],
        )
        session.execute(
            insert(CharacterRelation),
            [
                dict(id=new_id(), project_id=pid, a_name=f"人物{i % 20}", b_name=f"人物{(i + 1) % 20}",
                     surface="朋友", true_relation="盟友", known_by_json="[]", facade=0,
                     evidence="", valid_from_node=path_ids[(i * 7) % chapters],
                     valid_to_node=None, status="active", created_at=now, updated_at=now)
                for i in range(40)
            ],
        )
        session.execute(
            insert(NarrativeEvent),
            [
                dict(id=new_id(), project_id=pid, kind="foreshadow", description=f"伏笔{i}",
                     keywords_json='["青瓷瓶"]', related_json="[]", state="planted",
                     planted_node=path_ids[(i * 11) % chapters], planned_reveal_node=None,
                     recovered_node=None, review_count=0, last_reviewed_at=None,
                     defer_reason=None, evidence="", created_at=now, updated_at=now)
                for i in range(30)
            ],
        )
        session.execute(
            insert(SettingItem),
            [
                dict(id=new_id(), project_id=pid, type="character" if i < 8 else "scene",
                     name=f"设定{i}", role="主角" if i < 8 else None,
                     description=f"设定描述{i}", traits_json="[]", tags_json="[]",
                     created_at=now, updated_at=now)
                for i in range(15)
            ],
        )
        session.commit()

    last_id = path_ids[-1]

    def override():
        with factory() as session:
            yield session

    app.dependency_overrides[get_db] = override
    client = TestClient(app)

    cases = [
        ("projects_list", "GET", "/api/v1/projects", None),
        ("tree_nocontent", "GET", f"/api/v1/projects/{pid}/tree?include_content=false", None),
        ("node_detail", "GET", f"/api/v1/nodes/{last_id}", None),
        ("search_path", "GET", f"/api/v1/projects/{pid}/search?q=青瓷瓶&scope=path", None),
        ("search_history", "GET", f"/api/v1/projects/{pid}/search?q=青瓷瓶&scope=history", None),
        ("export_check", "GET", f"/api/v1/projects/{pid}/export/check", None),
        ("export_preview", "GET", f"/api/v1/projects/{pid}/export/preview", None),
        ("storyline", "GET", f"/api/v1/projects/{pid}/storyline", None),
        ("ledger", "GET", f"/api/v1/projects/{pid}/ledger", None),
        ("outline", "GET", f"/api/v1/projects/{pid}/outline", None),
        ("setting_derive", "GET", f"/api/v1/projects/{pid}/setting-items:derive", None),
        ("generate_preview", "POST", f"/api/v1/nodes/{last_id}/content:generate", {"preview": True}),
    ]
    results: dict[str, dict] = {}
    print(f"fixture: {chapters} chapters x {args.paragraphs} paragraphs, "
          f"{args.leaves_per_chapter} leaf/chapter, tmp={tmp}")
    for name, method, path, body in cases:
        times: list[float] = []
        sql_counts: list[int] = []
        status = None
        size = 0
        for k in range(args.repeats + 1):
            sql_log.clear()
            started = time.perf_counter()
            response = (
                client.request(method, path, json=body)
                if body is not None
                else client.request(method, path)
            )
            elapsed = time.perf_counter() - started
            if k == 0:
                status = response.status_code
                size = len(response.content)
                if status >= 400:
                    break
                continue
            times.append(elapsed)
            sql_counts.append(len(sql_log))
        if status is None or status >= 400:
            results[name] = {"status": status}
        else:
            results[name] = {
                "status": status,
                "ms": round(statistics.median(times) * 1000, 1),
                "sql": max(sql_counts),
                "bytes": size,
            }
        print(name, results[name], flush=True)
    if args.json_out:
        args.json_out.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
