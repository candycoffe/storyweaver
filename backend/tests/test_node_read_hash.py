"""NodeRead 暴露正文 hash，供前端保存时回传 base_content_hash。"""

from __future__ import annotations

import hashlib

from app.models import Node
from app.schemas import node_to_read


def test_node_read_exposes_content_hash() -> None:
    node = Node(
        id="node-hash",
        project_id="project-hash",
        title="标题",
        summary="事件",
        content="正文内容",
        writing_mode="ai",
        status="selected",
        source="human",
        order_index=0,
        created_at="2026-11-29T00:00:00Z",
        updated_at="2026-11-29T00:00:00Z",
    )
    read = node_to_read(node)
    assert read.content_hash == hashlib.sha256(
        "正文内容".encode("utf-8")
    ).hexdigest()


def test_node_read_hashes_empty_content() -> None:
    node = Node(
        id="node-empty",
        project_id="project-hash",
        title="标题",
        summary="事件",
        content=None,
        writing_mode="ai",
        status="selected",
        source="human",
        order_index=0,
        created_at="2026-11-29T00:00:00Z",
        updated_at="2026-11-29T00:00:00Z",
    )
    read = node_to_read(node)
    assert read.content_hash == hashlib.sha256(b"").hexdigest()