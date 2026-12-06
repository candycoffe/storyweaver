"""正文检索服务（方案 C4）。

`search_story` 是 Agent 唯一能"在作品里找东西"的工具，但它原本和工具体
绑在一起：既做范围解析，又做 LIKE 查询，还负责摘录与来源定位。评测要能
单独验证检索质量，就必须把这一段抽成纯函数式的服务：

- 输入只有 `session + 项目/范围 + query + limit`，不看 Run、不看 provider，
  因此评测用例可以完全确定性地重放。
- 输出统一为 `RetrievalMatch`，当前正文与历史版本用 `source_kind` 区分，
  `revision_id` 为 None 表示命中的是当前正文。
- 不跨项目、不跨分支：范围由调用方给出的 `path_ids` 决定，服务自己不做
  任何"扩展检索"。传入 `ContextPolicy` 时，来源类别（正文 / 历史版本）
  同样受策略约束（方案 C4 / §9.2「所有检索受项目、分支、时点和来源状态
  过滤」）。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.llm.context_manifest import (
    SOURCE_NODE_CONTENT,
    SOURCE_REVISION,
    ContextPolicy,
)
from app.models import Node, NodeSummary, NodeRevision
from app.services import summaries
from app.services.ledger_sync import content_hash

# 摘录窗口：命中位置前 100 字、后 500 字，够交代上下文又不至于塞满上下文。
EXCERPT_BEFORE = 100
EXCERPT_CHARS = 500
# 相邻去重：同一节点被多条别名命中时只保留一条；窗口重叠也视为重复。
DEDUPE_GAP = 120
# 候选池上限：先取比 limit 更大的候选再排序，否则 LIMIT 会在排序前截断，
# 高频词的目标节点永远进不了前 5。取 limit 的 8 倍（至少 50）足够覆盖
# 夹具与常见章节规模，同时避免把整本书读进内存。
CANDIDATE_FACTOR = 8
CANDIDATE_MIN = 50


def _candidate_limit(limit: int) -> int:
    return max(limit * CANDIDATE_FACTOR, CANDIDATE_MIN)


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
    # 命中的是哪个查询词（别名展开时一条命中可能对应多个词）。
    matched_terms: list[str] = field(default_factory=list)
    # C2：命中章节的摘要，只作导航用——`source_kind` 仍表示命中的是正文还是
    # 历史版本，摘要另用 `summary_status` 标明是否已过期。
    summary: str | None = None
    summary_status: str | None = None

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
        if self.matched_terms:
            payload["matched_terms"] = list(self.matched_terms)
        if self.summary is not None:
            payload["summary"] = self.summary
            payload["summary_status"] = self.summary_status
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
    # 实际展开使用的查询词；别名展开后与 `query` 不同。
    terms: list[str] = field(default_factory=list)

    @property
    def has_historical(self) -> bool:
        return any(item.historical for item in self.matches)


def _excerpt(text: str, query: str) -> tuple[int, int, str]:
    """以命中位置为中心取摘录；未命中时从头取，保证窗口长度稳定。"""
    index = text.find(query)
    start = max(0, index - EXCERPT_BEFORE) if index >= 0 else 0
    end = min(len(text), start + EXCERPT_CHARS)
    return start, end, text[start:end]


def _first_hit(text: str, terms: list[str]) -> tuple[int, str]:
    """返回最先出现的查询词与其位置；都没出现时退回第一个词。"""
    best_index = -1
    best_term = terms[0] if terms else ""
    for term in terms:
        if not term:
            continue
        index = text.find(term)
        if index < 0:
            continue
        if best_index < 0 or index < best_index:
            best_index, best_term = index, term
    return (best_index if best_index >= 0 else 0), best_term


def expand_terms(
    query: str, aliases: dict[str, list[str]] | None = None
) -> list[str]:
    """把查询词展开成检索词集合（方案 C4「加别名」）。

    `aliases` 形如 `{"铜铃": ["铃铛", "挂铃"]}`；键为作者常用写法，值为等价
    说法。只做一次性展开，不做递归，避免别名互相指涉导致词表爆炸。
    """
    base = (query or "").strip()
    if not base:
        return []
    terms = [base]
    for value in (aliases or {}).get(base, []):
        text = str(value).strip()
        if text and text not in terms:
            terms.append(text)
    return terms


def _dedupe(matches: list[RetrievalMatch]) -> list[RetrievalMatch]:
    """同一节点相邻片段去重（方案 C4「相邻片段去重」）。

    判重键是 `(node_id, revision_id, source_kind)`：同一版本里窗口重叠的
    命中合并为一条，保留更靠前的那条并合并 matched_terms。
    """
    kept: list[RetrievalMatch] = []
    for match in matches:
        merged = False
        for existing in kept:
            if (
                existing.node_id == match.node_id
                and existing.revision_id == match.revision_id
                and existing.source_kind == match.source_kind
                and abs(existing.start - match.start) <= DEDUPE_GAP
            ):
                existing.matched_terms = sorted(
                    set(existing.matched_terms) | set(match.matched_terms)
                )
                merged = True
                break
        if not merged:
            kept.append(match)
    return kept


def _relevance(
    match: RetrievalMatch,
    terms: list[str],
    source_text: dict[str, str],
    context_node_id: str | None = None,
) -> tuple[int, int, int, int, int]:
    """确定性排序键（方案 C4「元数据/时点/分支重排」）。

    LIKE 检索天然按 rowid 顺序返回，`LIMIT` 会在排序前截断候选，高频词
    （如「一」「章」）的目标节点因此永远进不了前 5。这里用可复现的维度
    重排，不引入模型打分：

    1. 标题命中优先于正文命中 —— 标题是作者的显式标注；
    2. 命中词更长优先 —— 「铜铃」比「铃」更具体；
    3. 命中次数多的优先 —— 反复出现的线索更可能是要找的；
    4. 当前正文优先于历史版本；
    5. 全部并列时，检索范围上的那个章节优先 —— 用户在某章里搜东西，
       该章自身命中排在最前是合理预期，而不是随机 UUID 顺序。

    第 5 条只做兜底，不参与前四项的比较。
    """
    text = source_text.get(match.node_id, "")
    title_hit = 0 if any(term in match.title for term in terms) else 1
    longest = max((len(term) for term in terms if term in text), default=0)
    occurrences = sum(text.count(term) for term in terms if term)
    historical = 1 if match.historical else 0
    is_scope_owner = (
        0
        if context_node_id is not None and match.node_id == context_node_id
        else 1
    )
    # 用负号让"更好"排在前面（Python 的 sort 是升序）。
    return (title_hit, -longest, -occurrences, historical, is_scope_owner)


def attach_summaries(session: Session, result: RetrievalResult) -> None:
    """给命中补上章节摘要与状态（一次批量查，避免逐条查询）。

    摘要只作导航：命中本身仍由正文/历史版本构成，摘要另用 `summary_status`
    标明是否已过期（`stale` 表示正文已变、这条摘要只是上一版）。
    没有摘要的节点不带这两个字段——避免下游把它当成「空摘要」。
    """
    ids = {item.node_id for item in result.matches}
    if not ids:
        return
    rows = session.scalars(
        summaries.ordered_by_recency(
            session,
            select(NodeSummary).where(NodeSummary.node_id.in_(ids)),
        )
    ).all()
    latest: dict[str, NodeSummary] = {}
    for row in rows:
        latest.setdefault(row.node_id, row)
    for match in result.matches:
        row = latest.get(match.node_id)
        if row is None:
            continue
        match.summary = row.summary
        match.summary_status = row.status


def search_paths(
    session: Session,
    *,
    project_id: str,
    path_ids: list[str] | tuple[str, ...],
    query: str,
    limit: int = 5,
    policy: ContextPolicy | None = None,
    aliases: dict[str, list[str]] | None = None,
    include_revisions: bool = True,
    context_node_id: str | None = None,
) -> RetrievalResult:
    """在给定分支范围内做确定性 LIKE 检索。

    先查当前正文，再用剩余额度补历史版本；同一节点当前正文已命中时不再
    返回它的旧版本，避免用历史内容冒充现状。

    `policy` 非空时按其来源类别决定是否查历史版本：策略排除 `revision`
    时只返回当前正文，排除 `node_content` 时直接返回空。`policy` 里若给出
    了 path_ids 且与入参不一致，以两者的交集为准 —— 检索不能比策略更宽。
    """
    terms = expand_terms(query, aliases)
    result = RetrievalResult(query=query, terms=terms)
    ids = [str(item).strip() for item in path_ids if str(item).strip()]
    if policy is not None:
        policy_ids = policy.all_path_ids()
        if policy_ids:
            allowed = set(policy_ids)
            ids = [item for item in ids if item in allowed]
        if not policy.source_allowed(SOURCE_NODE_CONTENT):
            return result
        if not policy.source_allowed(SOURCE_REVISION):
            include_revisions = False
    if not ids or not terms:
        return result

    like_clauses = []
    for term in terms:
        like_clauses.append(Node.title.like(f"%{term}%"))
        like_clauses.append(Node.content.like(f"%{term}%"))
    # 先取更大的候选池，排序后再截断。
    pool = _candidate_limit(limit)
    current_statement = (
        select(Node)
        .where(
            Node.project_id == project_id,
            Node.id.in_(ids),
            or_(*like_clauses),
        )
        .limit(pool)
    )
    rows = list(session.scalars(current_statement).all())
    current_node_ids: set[str] = set()
    text_by_node: dict[str, str] = {}
    for row in rows:
        text = row.content or ""
        title_text = row.title or ""
        text_by_node[row.id] = (title_text + "\n" + text)
        hit_terms = [
            term for term in terms if term in text or term in title_text
        ]
        index, anchor = _first_hit(text, hit_terms or terms)
        start = max(0, index - EXCERPT_BEFORE) if index >= 0 else 0
        end = min(len(text), start + EXCERPT_CHARS)
        current_node_ids.add(row.id)
        result.matches.append(
            RetrievalMatch(
                node_id=row.id,
                title=row.title,
                excerpt=text[start:end],
                start=start,
                end=end,
                content_hash=content_hash(row.content),
                source_kind="current",
                matched_terms=hit_terms or ([anchor] if anchor else []),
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

    if include_revisions:
        revision_statement = (
            select(NodeRevision, Node)
            .join(Node, NodeRevision.node_id == Node.id)
            .where(
                Node.project_id == project_id,
                Node.id.in_(ids),
                or_(
                    *[
                        NodeRevision.content.like(f"%{term}%")
                        for term in terms
                    ]
                ),
            )
            .order_by(
                NodeRevision.seq.desc(),
                NodeRevision.created_at.desc(),
                NodeRevision.id.desc(),
            )
            .limit(pool)
        )
        seen_revisions: set[str] = set()
        for revision, node in session.execute(revision_statement).all():
            if revision.id in seen_revisions:
                continue
            seen_revisions.add(revision.id)
            # 当前正文已命中的同一节点优先返回当前版本，而不是旧版本。
            if node.id in current_node_ids and any(
                term in (node.content or "") for term in terms
            ):
                continue
            text = revision.content or ""
            text_by_node[f"{node.id}#{revision.id}"] = text
            hit_terms = [term for term in terms if term in text]
            index, anchor = _first_hit(text, hit_terms or terms)
            start = max(0, index - EXCERPT_BEFORE) if index >= 0 else 0
            end = min(len(text), start + EXCERPT_CHARS)
            result.matches.append(
                RetrievalMatch(
                    node_id=node.id,
                    title=node.title,
                    excerpt=text[start:end],
                    start=start,
                    end=end,
                    content_hash=content_hash(revision.content),
                    source_kind="historical_revision",
                    revision_id=revision.id,
                    revision_created_at=revision.created_at,
                    matched_terms=hit_terms or ([anchor] if anchor else []),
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

    deduped = _dedupe(result.matches)

    def sort_key(match: RetrievalMatch) -> tuple[int, int, int, int, int]:
        key = (
            f"{match.node_id}#{match.revision_id}"
            if match.revision_id
            else match.node_id
        )
        return _relevance(
            match,
            terms,
            {match.node_id: text_by_node.get(key, "")},
            context_node_id,
        )

    deduped.sort(key=sort_key)
    result.matches = deduped[:limit]
    result.source_refs = _refs_for(result.source_refs, result.matches)
    if result.has_historical:
        result.warnings.append("结果包含历史版本；引用结论前必须回看当前正文")
    if len(terms) > 1:
        result.warnings.append(
            f"已展开别名：{'、'.join(terms[1:])}；命中可能来自等价说法"
        )
    # C2：命中确定后再补摘要（只影响展示与导航，不改变命中集合与排序）。
    attach_summaries(session, result)
    return result


def _refs_for(
    refs: list[dict[str, Any]], matches: list[RetrievalMatch]
) -> list[dict[str, Any]]:
    """排序截断后让 source_refs 与最终命中保持一致，不留下已丢弃的来源。"""
    keep: list[tuple[str, str | None]] = [
        (item.node_id, item.revision_id) for item in matches
    ]
    picked: list[dict[str, Any]] = []
    for ref in refs:
        key = (str(ref.get("node_id")), ref.get("revision_id"))
        if key in keep and ref not in picked:
            picked.append(ref)
    return picked