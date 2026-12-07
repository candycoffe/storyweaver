"""F1：正文生成的上下文策略真的生效。

C1 之前只接到 Agent 草稿——`routers/tree.py` 调 `build_content_context`
一直没传 policy，作者排除在正文生成里不生效。这里钉住四件事：

1. 默认（不传字段）与旧版等价：全来源，人物卡不被误挡；
2. 显式 `excluded_sources` 只挡对应来源类别，块标 out_of_policy_scope；
3. `author_excludes` 按块 id 排除，prompt 里真的没有；
4. 非法来源 422，不静默丢块。

第一条兼作回归：`_POLICY_PARTS` 里的 `setting_item` 必须在
`_SOURCE_CLASS` 里能映射，否则 Agent 草稿（早就在传 policy）会静默丢人物卡。
"""

from __future__ import annotations

import json

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.llm.context_manifest import ContextPolicy
from app.llm.context_pack import build_content_context
from app.models import Node, NodeSummary, Project, SettingItem
from app.services.ledger_sync import content_hash

PROJECTS_URL = "/api/v1/projects"
NODES_URL = "/api/v1/nodes"

WRITING_STYLE = {
    "presets": ["白描"],
    "custom_presets": [],
    "style": {
        "primary": "白描",
        "narrative_voice": "第三人称限知",
        "syntax": "短句，事件链推进",
        "diction": "日常物件",
        "dialogue": "少量",
        "paragraph": "一段一件事",
        "prohibitions": "形容词堆叠",
        "granularity": "summary",
    },
    "sample": None,
}

# 章节正文要够长，预算才不会把块全挤掉。
CHAPTER_BODY = "第{index}章正文标记。" * 20


def _project(session: Session) -> Project:
    project = Project(
        title="正文策略",
        writing_style_json=json.dumps(WRITING_STYLE, ensure_ascii=False),
    )
    session.add(project)
    session.commit()
    return project


def _chapter(
    session: Session,
    project: Project,
    title: str,
    parent: Node | None,
    content: str,
) -> Node:
    node = Node(
        project_id=project.id,
        parent_id=parent.id if parent else None,
        title=title,
        summary=f"{title} 一句话",
        content=content,
    )
    session.add(node)
    session.commit()
    return node


def _chain(session: Session, project: Project, count: int = 5) -> list[Node]:
    nodes: list[Node] = []
    parent: Node | None = None
    for index in range(count):
        parent = _chapter(
            session,
            project,
            f"0{index + 1} 章",
            parent,
            CHAPTER_BODY.format(index=index + 1),
        )
        nodes.append(parent)
    return nodes


def _summary(session: Session, project: Project, node: Node, text: str) -> None:
    session.add(
        NodeSummary(
            project_id=project.id,
            node_id=node.id,
            source_hash=content_hash(node.content),
            summary=text,
            status="active",
        )
    )
    session.commit()


def _character(session: Session, project: Project, name: str, description: str) -> None:
    session.add(
        SettingItem(
            project_id=project.id,
            type="character",
            name=name,
            description=description,
        )
    )
    session.commit()


def _policy(project: Project, current: Node, path: list[Node], **kwargs) -> ContextPolicy:
    return ContextPolicy(
        project_id=project.id,
        target_node_id=current.id,
        path_ids=[item.id for item in path],
        **kwargs,
    )


def _context(session, project, current, path, policy):
    return build_content_context(
        session=session,
        project=project,
        node=current,
        active_path=path,
        mode="generate",
        policy=policy,
    )


# --- 默认行为不变 ---------------------------------------------------------


def test_default_policy_keeps_character_cards(db_session: Session) -> None:
    """setting_item 必须有来源映射。缺了它，默认策略会把人物卡挡掉——
    正文生成今天刚接线，但 Agent 草稿早就在传 policy，一直在静默丢人物卡。
    """
    project = _project(db_session)
    node = _chapter(db_session, project, "第一章", None, "")
    _character(db_session, project, "向阳", "被造出来的少女")

    context = _context(
        db_session, project, node, [node], _policy(project, node, [node])
    )
    block = context.block("character_cards")
    assert block is not None
    assert block.dropped is False
    assert "向阳" in context.user


# --- 显式排除真的生效 -----------------------------------------------------


def test_excluded_sources_drops_summary(db_session: Session) -> None:
    project = _project(db_session)
    nodes = _chain(db_session, project, count=6)
    current = nodes[-1]
    _summary(db_session, project, nodes[0], "第一章摘要甲")

    context = _context(
        db_session,
        project,
        current,
        nodes,
        _policy(project, current, nodes, excluded_sources=["summary"]),
    )
    block = context.block("chapter_summaries")
    assert block is not None
    assert block.dropped is True
    assert block.reason == "out_of_policy_scope"
    assert "第一章摘要甲" not in context.user


def test_author_excludes_drops_adjacent(db_session: Session) -> None:
    project = _project(db_session)
    nodes = _chain(db_session, project, count=5)
    current = nodes[-1]

    context = _context(
        db_session,
        project,
        current,
        nodes,
        _policy(project, current, nodes, author_excludes=["adjacent_chapters"]),
    )
    block = context.block("adjacent_chapters")
    assert block is not None
    assert block.dropped is True
    assert block.reason == "excluded_by_author"
    assert "第5章正文标记" not in context.user


def test_included_sources_narrows_to_canon(db_session: Session) -> None:
    project = _project(db_session)
    nodes = _chain(db_session, project, count=5)
    current = nodes[-1]

    context = _context(
        db_session,
        project,
        current,
        nodes,
        _policy(project, current, nodes, included_sources=["canon"]),
    )
    adjacent = context.block("adjacent_chapters")
    assert adjacent is not None
    assert adjacent.dropped is True
    assert "第5章正文标记" not in context.user
    # P0 任务块不受策略控制：策略管「读什么材料」，不管「写什么」。
    current_block = context.block("current_node")
    assert current_block is not None
    assert current_block.dropped is False


# --- API 层 --------------------------------------------------------------


def test_invalid_source_is_rejected(client: TestClient) -> None:
    project = client.post(PROJECTS_URL, json={"title": "非法来源"}).json()
    node = client.post(
        f"{PROJECTS_URL}/{project['id']}/nodes",
        json={"title": "第一章", "summary": "开场"},
    ).json()

    response = client.post(
        f"{NODES_URL}/{node['id']}/content:generate",
        json={"preview": True, "included_sources": ["bogus"]},
    )
    assert response.status_code == 422, response.text
    body = response.json()
    assert body["error"]["code"] == "CONTEXT_POLICY_INVALID"


def test_api_author_excludes_reaches_manifest(client: TestClient) -> None:
    project = client.post(PROJECTS_URL, json={"title": "排除人物卡"}).json()
    node = client.post(
        f"{PROJECTS_URL}/{project['id']}/nodes",
        json={"title": "第一章", "summary": "开场"},
    ).json()
    created = client.post(
        f"{PROJECTS_URL}/{project['id']}/setting-items",
        json={"type": "character", "name": "向阳", "description": "被造出来的少女"},
    )
    assert created.status_code == 201, created.text

    response = client.post(
        f"{NODES_URL}/{node['id']}/content:generate",
        json={"preview": True, "author_excludes": ["character_cards"]},
    )
    assert response.status_code == 200, response.text
    manifest = response.json()["context_manifest"]
    blocks = {block["id"]: block for block in manifest}
    assert blocks["character_cards"]["dropped"] is True
    assert blocks["character_cards"]["reason"] == "excluded_by_author"
