"""Agent 生成上下文的确定性指纹与清单编码。

指纹（`context_fingerprint`）在全项目只有这一个实现：它覆盖会影响目标
草稿的 Canon、路径与写作设置来源。清单的序列化统一交给
`app.llm.context_manifest`，本模块只做转发，避免出现第二套口径。
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.llm import context_manifest as manifest_codec
from app.models import Node, OutlineItem, Project
from app.schemas import load_json
from app.services import ledger

_PROJECT_FIELDS = (
    "id",
    "title",
    "inspiration",
    "theme",
    "writing_style_json",
    "visual_style_json",
    "story_bible_json",
    "story_bible_meta_json",
    "generation_settings_json",
)
_NODE_FIELDS = (
    "id",
    "parent_id",
    "outline_item_id",
    "title",
    "summary",
    "core",
    "content",
    "writing_mode",
    "is_ending",
)


def _row_state(row: Any) -> dict[str, Any]:
    return {
        column.name: getattr(row, column.name)
        for column in row.__table__.columns
    }


def _reference_node_ids(project: Project) -> list[str]:
    raw = load_json(project.generation_settings_json)
    if not isinstance(raw, dict):
        return []
    value = raw.get("reference_node_ids")
    if not isinstance(value, list):
        return []
    return list(
        dict.fromkeys(str(item) for item in value if str(item).strip())
    )


def context_fingerprint(
    session: Session,
    project: Project,
    node: Node,
    path: list[Node],
) -> str:
    """指纹覆盖会影响目标草稿的 Canon、路径与写作设置来源。

    活动路径指针、分支选中状态和画布位置不进入指纹：它们变化不会改变
    目标节点自身的祖先链，也不应让仍有效的分支提案无故过期。
    """

    facts, relations, events = ledger.collect_valid(
        session, project.id, path, node.id
    )
    reference_ids = [
        item_id
        for item_id in _reference_node_ids(project)
        if item_id != node.id
    ]
    reference_nodes = (
        list(
            session.scalars(
                select(Node)
                .where(
                    Node.project_id == project.id,
                    Node.id.in_(reference_ids),
                )
            )
        )
        if reference_ids
        else []
    )
    reference_by_id = {item.id: item for item in reference_nodes}
    outline_items = list(
        session.scalars(
            select(OutlineItem)
            .where(OutlineItem.project_id == project.id)
            .order_by(OutlineItem.order_index, OutlineItem.id)
        )
    )
    payload = {
        "project": {
            field: getattr(project, field) for field in _PROJECT_FIELDS
        },
        "path": [
            {
                field: getattr(item, field)
                for field in _NODE_FIELDS
            }
            for item in path
        ],
        "target": {
            field: getattr(node, field) for field in _NODE_FIELDS
        },
        "settings_reference_nodes": [
            _row_state(reference_by_id[item_id])
            for item_id in reference_ids
            if item_id in reference_by_id
        ],
        "outline": [_row_state(item) for item in outline_items],
        "ledger": {
            "facts": sorted(
                (_row_state(item) for item in facts),
                key=lambda item: str(item.get("id") or ""),
            ),
            "relations": sorted(
                (_row_state(item) for item in relations),
                key=lambda item: str(item.get("id") or ""),
            ),
            "events": sorted(
                (_row_state(item) for item in events),
                key=lambda item: str(item.get("id") or ""),
            ),
        },
    }
    encoded = json.dumps(
        payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def encode_manifest(
    blocks: list[dict[str, Any]],
    fingerprint: str,
    *,
    policy: dict[str, Any] | None = None,
) -> str:
    """把清单条目编码成 `manifest_json`（新格式：清单对象 + 版本号）。

    `blocks` 已经是 `ContextBlock.as_dict()` 的结果，这里只做外层包装，
    因此不需要再持有块对象；写入方若想带 `policy`（预算、模式）就传。
    """
    return json.dumps(
        {
            "version": manifest_codec.MANIFEST_VERSION,
            "context_fingerprint": fingerprint,
            "estimator": manifest_codec.ESTIMATOR_VERSION,
            "policy": policy,
            "blocks": blocks,
            "totals": {
                "blocks": len(blocks),
                "included": sum(
                    1 for item in blocks if item.get("included", not item.get("dropped"))
                ),
                "dropped": sum(
                    1 for item in blocks if not item.get("included", not item.get("dropped"))
                ),
                "chars": sum(int(item.get("chars") or 0) for item in blocks),
                "estimated_tokens": sum(
                    int(item.get("estimated_tokens") or 0) for item in blocks
                ),
            },
        },
        ensure_ascii=False,
    )


def fingerprint_from_manifest(manifest_json: str | None) -> str | None:
    """从新（清单对象）或旧（块数组）两种格式里取指纹。

    旧草稿写的是 `{"blocks": [...], "context_fingerprint": ...}`，其中
    `blocks` 是数组而不是对象，因此这里不能直接复用 `upgrade_legacy_manifest`
    ——它对数组形态返回 `version="legacy"` 且 `context_fingerprint=None`。
    兼容读取的顺序是：先按对象取 `context_fingerprint`，取不到再退回旧结构。
    """
    try:
        value = json.loads(manifest_json or "null")
    except ValueError:
        return None
    if isinstance(value, list):
        # 最旧的形态：只存了块数组，没有指纹。
        return None
    if not isinstance(value, dict):
        return None
    fingerprint = value.get("context_fingerprint")
    return fingerprint if isinstance(fingerprint, str) else None


def decode_manifest(manifest_json: str | None) -> dict[str, Any] | None:
    """读取清单；旧块数组会被包成最小清单对象，供统一读取路径使用。"""
    return manifest_codec.upgrade_legacy_manifest(manifest_json)
