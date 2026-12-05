"""3.7 搜索性能验收（方案 §9.3）。

方案原文：「搜索验收加入 10 万行级 fixture 的 P95：当前路径 <1 秒，
全分支+历史 <3 秒。」

这个测试**不进默认套件**（构建 10 万行 fixture 要几秒，且对 CI 无意义），
用 `-m perf` 手动跑：

    cd backend && uv run pytest tests/test_search_perf.py -q -m perf

判据不是"某一次很快"，而是 **P95**：取 20 次，第 19 个耗时值必须达标。
单次计时容易被预热/GC 影响，P95 能过滤偶发抖动，同时仍然暴露真实回归。
"""

from __future__ import annotations

import statistics
import time
from pathlib import Path

import pytest
from sqlalchemy.orm import Session, sessionmaker

from app.db import create_engine_for, init_db
from app.models import Node, NodeRevision, Project, new_id
from app.services import text_search

pytestmark = pytest.mark.perf

# 10 万"行"按正文行计。中文故事一章约 40–80 行，取 50 行/章 → 2000 章。
TARGET_LINES = 100_000
LINES_PER_CHAPTER = 50
CHAPTERS = TARGET_LINES // LINES_PER_CHAPTER
BRANCHES = 4
# 每章正文约 50 行 × 24 字 ≈ 1200 字。
LINE_CHARS = 24


def _line(index: int) -> str:
    # 掺入目标词与干扰词，让 LIKE 真的命中一部分而不是全表不命中
    # （全不命中会走"快速失败"路径，测出来的性能是假的）。
    if index % 37 == 0:
        return "铜铃在雨夜里响了一声又一声" + "。" * 8
    return "她沿着石头小路走向井边，天还没有亮" + "。" * 6


def _build(session_factory: sessionmaker, tmp_path: Path) -> tuple[str, list[str]]:
    """建一个 2000 章 / 10 万行 / 4 条分支的项目。"""
    from app.models import utc_now_iso

    with session_factory() as session:
        project = Project(id=new_id(), title="性能夹具")
        session.add(project)
        session.flush()

        root = Node(
            project_id=project.id,
            title="第一章 起点",
            summary="起点",
            content="\n".join(_line(i) for i in range(LINES_PER_CHAPTER)),
            writing_mode="human",
            status="selected",
            source="human",
            order_index=0,
        )
        session.add(root)
        session.flush()

        path_ids = [root.id]
        current_parent = root
        for index in range(1, CHAPTERS):
            # 每 1/BRANCHES 处开一条岔路：前三条岔路不选，第四条选上。
            branch = index % BRANCHES
            parent = current_parent
            node = Node(
                project_id=project.id,
                parent_id=parent.id,
                title=f"第{index + 1}章 章节{index}",
                summary="摘要",
                content="\n".join(_line(i) for i in range(LINES_PER_CHAPTER)),
                writing_mode="human",
                status="selected" if branch == 0 else "candidate",
                source="human",
                order_index=index,
            )
            session.add(node)
            session.flush()
            if branch == 0:
                parent.selected_child_id = node.id
                path_ids.append(node.id)
                current_parent = node

        # 给前 100 章各加 2 条历史版本，供"全分支+历史"路径测。
        for node in session.query(Node).filter(Node.project_id == project.id).limit(100):
            for seq in (1, 2):
                session.add(
                    NodeRevision(
                        node_id=node.id,
                        title=node.title,
                        content="\n".join(_line(i + seq) for i in range(LINES_PER_CHAPTER)),
                        seq=seq,
                    )
                )
        project.active_node_id = path_ids[-1]
        session.commit()
        return project.id, path_ids


def _p95(samples: list[float]) -> float:
    ordered = sorted(samples)
    index = max(0, int(round(0.95 * (len(ordered) - 1))))
    return ordered[index]


@pytest.fixture(scope="module")
def big_project(tmp_path_factory: pytest.TempPathFactory):
    tmp_path = tmp_path_factory.mktemp("perf")
    engine = create_engine_for(f"sqlite:///{(tmp_path / 'perf.db').as_posix()}")
    init_db(engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    project_id, path_ids = _build(factory, tmp_path)
    yield factory, project_id, path_ids
    engine.dispose()


def test_path_scope_p95_under_1s(big_project) -> None:
    factory, project_id, path_ids = big_project
    samples: list[float] = []
    with factory() as session:
        for _ in range(20):
            started = time.perf_counter()
            outcome = text_search.search(
                session,
                project_id=project_id,
                query="铜铃",
                scope="path",
                path_ids=path_ids,
            )
            samples.append(time.perf_counter() - started)
        assert outcome.scanned_nodes > 0
    p95 = _p95(samples)
    print(
        f"\n当前路径：P95 {p95 * 1000:.1f}ms｜中位 {statistics.median(samples) * 1000:.1f}ms"
    )
    assert p95 < 1.0, f"当前路径 P95 {p95:.3f}s 超过 1 秒"


def test_all_scope_with_history_p95_under_3s(big_project) -> None:
    factory, project_id, _path_ids = big_project
    samples: list[float] = []
    with factory() as session:
        for _ in range(20):
            started = time.perf_counter()
            outcome = text_search.search(
                session,
                project_id=project_id,
                query="铜铃",
                scope="all",
                include_history=True,
            )
            samples.append(time.perf_counter() - started)
    p95 = _p95(samples)
    print(
        f"\n全分支+历史：P95 {p95 * 1000:.1f}ms｜中位 {statistics.median(samples) * 1000:.1f}ms"
        f"｜扫描 {outcome.scanned_nodes} 节点｜命中 {outcome.total}"
    )
    assert outcome.total > 0
    assert p95 < 3.0, f"全分支+历史 P95 {p95:.3f}s 超过 3 秒"