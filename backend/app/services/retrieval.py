"""正文检索服务（方案 C4）。

`search_story` 是 Agent 唯一能"在作品里找东西"的工具，但它原本和工具体
绑在一起：既做范围解析，又做 LIKE 查询，还负责摘录与来源定位。评测要能
单独验证检索质量，就必须把这一段抽成纯函数式的服务：

- 输入只有 `session + project_id + path_ids + query + limit`，不看 Run、
  不看 provider，因此评测用例可以完全确定性地重放。
- 输出统一为 `RetrievalMatch`，当前正文与历史版本用 `source_kind` 区分，
  `revision_id` 为 None 表示命中的是当前正文。
- 不跨项目、不跨分支：范围由调用方给出的 `path_ids` 决定，服务自己不做
  任何"扩展检索"。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.models import Node, NodeRevision
from app.services.ledger_sync import content_hash

# 摘录窗口：命中位置前 100 字、后 500 字，够交代上下文又不至于塞满上下文。
EXCERPT_BEFORE = 100
EXCERPT_CHARS = 500


@dataclass
class RetrievalMatch:
    """一条检索命中；字段与 `search_story` 的 `data.matches` 一一对应。"""

    node_id: str
    title: str
    excerpt: str
    start: int
    end: int
    content_hash: str
    source_kind: str
    revision_id: str | None = None
    revision_created_at: str | None = None

    def as_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "node_id": self.node_id,
            "title": self.title,
            "excerpt": self.excerpt,
            "start": self.start,
            "end": self.end,
            "content_hash": self.content_hash,
            "source_kind": self.source_kind,
            "revision_id": self.revision_id,
        }
        if self.revision_created_at is not None:
            payload["revision_created_at"] = self.revision_created_at
        return payload

    @property
    def historical(self) -> bool:
        return self.source_kind == "historical_revision"


@dataclass
class RetrievalResult:
    """一次检索的完整结果：命中、来源引用与需要提示的风险。"""

    query: str
    matches: list[RetrievalMatch] = field(default_factory=list)
    source_refs: list[dict[str, Any]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def has_historical(self) -> bool:
        return any(item.historical for item in self.matches)


def _excerpt(text: str, query: str) -> tuple[int, int, str]:
    """以命中位置为中心取摘录；未命中时从头取，保证窗口长度稳定。"""
    index = text.find(query)
    start = max(0, index - EXCERPT_BEFORE) if index >= 0 else 0
    end = min(len(text), start + EXCERPT_CHARS)
    return start, end, text[start:end]


def search_paths(
    session: Session,
    *,
    project_id: str,
    path_ids: list[str] | tuple[str, ...],
    query: str,
    limit: int = 5,
) -> RetrievalResult:
    """在给定分支范围内做确定性 LIKE 检索。

    先查当前正文，再用剩余额度补历史版本；同一节点当前正文已命中时不再
    返回它的旧版本，避免用历史内容冒充现状。
    """
    result = RetrievalResult(query=query)
    ids = [str(item) for item in path_ids if str(item).strip()]
    if not ids or not query:
        return result

    current_statement = (
        select(Node)
        .where(
            Node.project_id == project_id,
            Node.id.in_(ids),
            or_(
                Node.title.like(f"%{query}%"),
                Node.content.like(f"%{query}%"),
            ),
        )
        .limit(limit)
    )
    rows = list(session.scalars(current_statement).all())
    current_node_ids: set[str] = set()
    for row in rows:
        text = row.content or ""
        start, end, excerpt = _excerpt(text, query)
        current_node_ids.add(row.id)
        result.matches.append(
            RetrievalMatch(
                node_id=row.id,
                title=row.title,
                excerpt=excerpt,
                start=start,
                end=end,
                content_hash=content_hash(row.content),
                source_kind="current",
            )
        )
        result.source_refs.append(
            {
                "type": "node",
                "node_id": row.id,
                "title": row.title,
                "revision": content_hash(row.content),
            }
        )

    remaining = max(0, limit - len(result.matches))
    if remaining:
        revision_statement = (
            select(NodeRevision, Node)
            .join(Node, NodeRevision.node_id == Node.id)
            .where(
                Node.project_id == project_id,
                Node.id.in_(ids),
                NodeRevision.content.like(f"%{query}%"),
            )
            .order_by(NodeRevision.created_at.desc(), NodeRevision.id.desc())
            .limit(limit)
        )
        for revision, node in session.execute(revision_statement).all():
            if len(result.matches) >= limit:
                break
            # 当前正文已命中的同一节点优先返回当前版本，而不是旧版本。
            if node.id in current_node_ids and query in (node.content or ""):
                continue
            text = revision.content or ""
            start, end, excerpt = _excerpt(text, query)
            result.matches.append(
                RetrievalMatch(
                    node_id=node.id,
                    title=node.title,
                    excerpt=excerpt,
                    start=start,
                    end=end,
                    content_hash=content_hash(revision.content),
                    source_kind="historical_revision",
                    revision_id=revision.id,
                    revision_created_at=revision.created_at,
                )
            )
            result.source_refs.append(
                {
                    "type": "node_revision",
                    "node_id": node.id,
                    "revision_id": revision.id,
                    "content_hash": content_hash(revision.content),
                    "historical": True,
                }
            )

    if result.has_historical:
        result.warnings.append("结果包含历史版本；引用结论前必须回看当前正文")
    return result