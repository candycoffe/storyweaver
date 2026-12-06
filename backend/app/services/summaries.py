"""章节状态摘要（方案 §4 C2）：派生内容，用于检索导航。

三条边界（与 `models.NodeSummary` 的注释对应）：

1. **派生且可失效**：以正文 hash 为键；正文一变，旧摘要标 `stale`，不静默沿用。
2. **不冒充 Canon**：检索里带 `source_type=summary`，只作导航；事实是否成立
   仍要看正文与台账。
3. **同 hash 复用**：同一份正文重复生成不重复调模型（省钱也是正确性——
   两次生成给不同摘要会让作者以为稿子改了）。
"""

from __future__ import annotations

import json
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.errors import AppError
from app.models import Node, NodeSummary, Project
from app.services.ledger_sync import content_hash

# 摘要长度分档（方案 §4.5）：按正文长度决定目标字数区间。
_TIERS: tuple[tuple[int, int, int], ...] = (
    (1500, 120, 180),
    (4000, 180, 300),
)
_LONG_MIN, _LONG_MAX = 240, 360
# 太短的章节不值得摘要：一句话的摘要比正文还长。
MIN_CONTENT_CHARS = 200


def target_range(chars: int) -> tuple[int, int]:
    """按正文字数返回目标摘要区间；超长章节给更宽的上限。"""
    for limit, low, high in _TIERS:
        if chars <= limit:
            return low, high
    return _LONG_MIN, _LONG_MAX


def latest_summary(session: Session, node_id: str) -> NodeSummary | None:
    """最近一条摘要（含 stale）：作者要能看到「已过期」这件事。"""
    return session.scalars(
        select(NodeSummary)
        .where(NodeSummary.node_id == node_id)
        .order_by(NodeSummary.created_at.desc(), NodeSummary.id.desc())
        .limit(1)
    ).first()


def is_fresh(summary: NodeSummary, node: Node) -> bool:
    """摘要是否仍对应当前正文。"""
    return summary.status == "active" and summary.source_hash == content_hash(node.content)


def mark_stale(session: Session, node_id: str) -> int:
    """正文变化后把该节点的有效摘要标 stale（不提交，随调用方事务走）。

    只改状态不删数据：作者还能看到「上一版摘要是什么」，只是知道它过期了。
    """
    rows = session.scalars(
        select(NodeSummary).where(
            NodeSummary.node_id == node_id,
            NodeSummary.status == "active",
        )
    ).all()
    for row in rows:
        row.status = "stale"
    return len(rows)


def build_prompt(node: Node, *, low: int, high: int) -> tuple[str, str]:
    """摘要提示词：只写状态与走向，不写评价、不抄原句。"""
    system = (
        "你是中文长篇的章节索引助手。为这一章写一段**导航用**的状态摘要，"
        "让作者日后快速找回「这一章发生了什么、人物到了什么状态」。只输出合法 JSON 对象。"
    )
    body = (node.content or "").strip()
    user = "\n".join(
        [
            f"章节标题：{node.title}",
            f"一句话事件（作者写的）：{node.summary}",
            "",
            "【正文】",
            body,
            "",
            '请输出 JSON：{"summary": "…"}',
            "",
            "要求：",
            f"- {low}–{high} 字，一段话，不分点；",
            "- 只写：谁做了什么、局面变成什么样、留下了什么未解决；",
            "- 不写评价（「精彩」「紧张」）、不写主题总结、不抄原句；",
            "- 不虚构正文里没有的信息；不确定就不写。",
        ]
    )
    return system, user


def normalize(raw: Any, *, low: int, high: int) -> tuple[str, list[str]]:
    """整理模型输出：去空白、限长、留警告。"""
    warnings: list[str] = []
    text = ""
    if isinstance(raw, dict):
        text = str(raw.get("summary") or "").strip()
    if not text:
        raise AppError(502, "SUMMARY_EMPTY", "模型没有给出摘要；请重试", True)
    if len(text) > high * 2:
        text = text[: high * 2]
        warnings.append(f"摘要超过目标长度（{high} 字），已截断")
    if len(text) < low:
        warnings.append(f"摘要偏短（少于 {low} 字）；可能只概括了一部分")
    return text, warnings


def store(
    session: Session,
    project: Project,
    node: Node,
    *,
    summary: str,
    revision_id: str | None,
    source_refs: list[dict[str, Any]] | None = None,
) -> NodeSummary:
    """写入一条摘要，并把同节点旧的 active 摘要标 stale。"""
    mark_stale(session, node.id)
    row = NodeSummary(
        project_id=project.id,
        node_id=node.id,
        revision_id=revision_id,
        source_hash=content_hash(node.content),
        summary=summary,
        source_refs_json=json.dumps(source_refs or [], ensure_ascii=False),
        status="active",
    )
    session.add(row)
    return row


def as_read(row: NodeSummary) -> dict[str, Any]:
    """接口结构：带 status 与是否过期，前端据此画徽标。"""
    try:
        refs = json.loads(row.source_refs_json or "[]")
    except ValueError:
        refs = []
    return {
        "id": row.id,
        "node_id": row.node_id,
        "summary": row.summary,
        "status": row.status,
        "source_hash": row.source_hash,
        "revision_id": row.revision_id,
        "source_refs": refs,
        "created_at": row.created_at,
    }
