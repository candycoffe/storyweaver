"""作者全文搜索（方案 §3.7）。

与 Agent 的 `search_story` 是**不同的东西**，不要合并：

| | Agent 检索（`retrieval.search_paths`） | 作者全文搜索（本模块） |
|---|---|---|
| 目的 | 给模型找证据，喂上下文 | 给人定位、批量改写 |
| 范围 | 受 `ContextPolicy` 硬过滤 | 作者显式选择（当前路径/全分支/历史） |
| 输出 | 摘录 + 来源 refs，够模型判断 | 每一处命中 + 精确偏移，够人跳转和替换 |
| 排序 | 为「最可能是证据」优化 | 为「作者找人话」优化（章节顺序优先） |

共用的是**检索词展开**和**确定性排序**这两块纯函数，不共用范围解析：
Agent 的范围由策略决定，作者的范围由界面勾选决定，混在一起会让「策略
能不能被绕过」变得不可判定。

方案验收要求「10 万行级 fixture 下当前路径 P95 < 1 秒，全分支+历史 < 3
秒」。下面 `_plan_scope` 会尽量把范围收窄成 `IN (...)`，避免全表 LIKE；
`MAX_HITS` 防止一次搜索把整本书的命中都装进内存。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Literal

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.models import Node, NodeRevision
from app.services.retrieval import expand_terms

# 单次搜索最多返回的命中数。10 万行书里搜「的」会有几十万处命中，全返回
# 既传不动也没用；作者要的是"有没有、在哪、多少处"，不是全量清单。
MAX_HITS = 200
# 每处命中的摘录窗口。比 Agent 检索窄：作者看的是"这一句对不对"，
# 不是"这段能不能当证据"。
HIT_BEFORE = 40
HIT_AFTER = 80

Scope = Literal["path", "all", "history"]


@dataclass
class SearchHit:
    """一处命中。`start/end` 是**正文内**的字符偏移，可直接用于高亮。"""

    node_id: str
    node_title: str
    # 命中所在版本：None = 当前正文；否则是 revision id。
    revision_id: str | None
    source_kind: str
    start: int
    end: int
    matched: str
    excerpt: str
    # 章节在书里的顺序，供界面按阅读顺序排列（而不是 UUID 顺序）。
    order_index: int


@dataclass
class SearchOutcome:
    query: str
    terms: list[str]
    scope: Scope
    hits: list[SearchHit] = field(default_factory=list)
    # 命中总数可能超过 MAX_HITS；这里给真实计数，让界面能说"共 N 处，显示前 200"。
    total: int = 0
    truncated: bool = False
    scanned_nodes: int = 0


def _excerpt_at(text: str, start: int, end: int) -> str:
    left = max(0, start - HIT_BEFORE)
    right = min(len(text), end + HIT_AFTER)
    prefix = "…" if left > 0 else ""
    suffix = "…" if right < len(text) else ""
    return prefix + text[left:right] + suffix


def _find_all(text: str, terms: list[str]) -> list[tuple[int, int, str]]:
    """找出所有命中区间，重叠的合并。

    合并是必要的：搜「积木帆船」时 `expand_terms` 可能同时给出「积木」和
    「帆船」，两个区间落在同一句里会重复高亮同一段文字，作者看到的是
    "替换了两次"的错觉。
    """
    spans: list[tuple[int, int, str]] = []
    for term in terms:
        if not term:
            continue
        start = 0
        while True:
            index = text.find(term, start)
            if index < 0:
                break
            spans.append((index, index + len(term), term))
            start = index + len(term)
    if not spans:
        return []
    spans.sort(key=lambda item: (item[0], -item[1]))
    merged: list[tuple[int, int, str]] = [spans[0]]
    for start, end, term in spans[1:]:
        last_start, last_end, last_term = merged[-1]
        # 只有**真重叠**（start < last_end）才合并。相邻不算重叠：
        # 「铜铃铜铃」是两个独立命中，用 <= 会把整串连续词吞成一处，
        # 作者看到「共 1 处」但实际要替换 30 处。
        if start < last_end:
            # 保留更长的那个词作为 matched，方便界面提示"实际匹配的是什么"。
            if end > last_end:
                merged[-1] = (
                    last_start,
                    end,
                    last_term if len(last_term) >= len(term) else term,
                )
            continue
        merged.append((start, end, term))
    return merged


def _scope_node_ids(
    session: Session, project_id: str, scope: Scope, path_ids: list[str] | None
) -> list[str]:
    """把范围翻译成节点 id 列表。只用于 path 分支。

    `all` 不走这里：把几千个 id 拼成 `IN (...)` 既会撞 SQLite 的参数上限
    （旧版 999），也让"全项目"退化成"内存里全量过滤"。
    """
    if scope == "path":
        return [str(item) for item in (path_ids or []) if str(item).strip()]
    return []


def search(
    session: Session,
    *,
    project_id: str,
    query: str,
    scope: Scope = "path",
    path_ids: list[str] | None = None,
    include_history: bool = False,
    case_sensitive: bool = False,
    limit: int = MAX_HITS,
) -> SearchOutcome:
    """在指定范围内做全文搜索。

    - `scope="path"`：只在 `path_ids` 里搜（默认，方案要求"默认只搜索当前路径"）；
    - `scope="all"`：整个项目的所有分支；
    - `scope="history"`：不分节点范围，但**同时**查历史版本（等价于 all + history）。

    `include_history` 是正交开关：作者可以"只搜当前路径的历史版本"，也可以
    "搜所有分支的当前正文"。不做成互斥枚举，是因为方案里它们是两个独立筛选器。
    """
    resolved_scope: Scope = "history" if scope == "history" else scope
    want_history = include_history or resolved_scope == "history"
    terms = expand_terms(query)
    if not case_sensitive:
        terms = [term for term in terms if term]
    outcome = SearchOutcome(
        query=query, terms=terms, scope=resolved_scope
    )
    if not terms:
        return outcome

    ids = _scope_node_ids(session, project_id, resolved_scope, path_ids)
    if resolved_scope == "path" and not ids:
        return outcome

    # 范围内节点一次读出。path 用 IN（范围小且已知）；all 直接用
    # `project_id` 过滤，把过滤交给数据库做，不在 Python 里拼几千个 id。
    # 两种情况都**只读需要的列**，不 SELECT * —— 10 万行项目里正文列
    # 加起来几十 MB，全读进来会让一次搜索变成一次全表加载。
    statement = select(
        Node.id, Node.title, Node.content, Node.order_index
    ).where(Node.project_id == project_id)
    if resolved_scope == "path":
        statement = statement.where(Node.id.in_(ids))
    rows = session.execute(statement).all()
    outcome.scanned_nodes = len(rows)
    order_of = {row.id: (row.order_index or 0) for row in rows}

    matched_ids: list[str] = []
    for row in rows:
        title = row.title or ""
        text = row.content or ""
        haystack = f"{title}\n{text}"
        if not any(term in haystack for term in terms):
            continue
        matched_ids.append(row.id)
        for start, end, term in _find_all(text, terms):
            outcome.total += 1
            if len(outcome.hits) >= limit:
                outcome.truncated = True
                continue
            outcome.hits.append(
                SearchHit(
                    node_id=row.id,
                    node_title=title,
                    revision_id=None,
                    source_kind="current",
                    start=start,
                    end=end,
                    matched=term,
                    excerpt=_excerpt_at(text, start, end),
                    order_index=order_of.get(row.id, 0),
                )
            )
        # 标题命中单独记一条：正文里可能没有这个词，但作者需要知道"这一章
        # 标题里有"。start/end 用 -1 表示不在正文里，界面据此显示"标题命中"。
        for start, end, term in _find_all(title, terms):
            outcome.total += 1
            if len(outcome.hits) >= limit:
                outcome.truncated = True
                continue
            outcome.hits.append(
                SearchHit(
                    node_id=row.id,
                    node_title=title,
                    revision_id=None,
                    source_kind="title",
                    start=-1,
                    end=-1,
                    matched=term,
                    excerpt=title,
                    order_index=order_of.get(row.id, 0),
                )
            )

    if want_history:
        _append_history_hits(
            session,
            project_id=project_id,
            ids=ids if resolved_scope == "path" else None,
            terms=terms,
            order_of=order_of,
            outcome=outcome,
            limit=limit,
        )

    # 排序：按章节阅读顺序，再按正文位置。作者找东西是"从前往后翻"的，
    # 不是按相关度。相关度排序会让人在第三章和第九章之间来回跳。
    outcome.hits.sort(
        key=lambda hit: (
            hit.order_index,
            0 if hit.source_kind == "title" else 1,
            -1 if hit.start < 0 else hit.start,
        )
    )
    return outcome


def _append_history_hits(
    session: Session,
    *,
    project_id: str,
    ids: list[str] | None,
    terms: list[str],
    order_of: dict[str, int],
    outcome: SearchOutcome,
    limit: int,
) -> None:
    """补历史版本命中。

    范围是**本次搜索的节点范围**，不是"当前正文也命中的节点"。

    后者是我最初的写法，但它是错的：作者搜一个只在旧版里出现过的词
    （比如删掉的段落、改过的人名），目的正是"找回那句被我删掉的话"。
    要求当前正文也命中，等于把这个用法排除在外。

    仍然不扫全项目历史：范围已由 `scope` 限定（默认当前路径），在这个
    范围内查历史才既符合预期又不超预算。

    `ids=None` 表示全项目范围，此时用 `project_id` 过滤。
    """
    if ids is not None and not ids:
        return
    revision_like = []
    for term in terms:
        revision_like.append(NodeRevision.content.like(f"%{term}%"))
    statement = (
        select(NodeRevision.id, NodeRevision.node_id, NodeRevision.content)
        .join(Node, NodeRevision.node_id == Node.id)
        .where(Node.project_id == project_id, or_(*revision_like))
    )
    if ids is not None:
        statement = statement.where(NodeRevision.node_id.in_(ids))
    rows = session.execute(statement).all()
    # 当前正文与版本内容一致时不再重复报：那是"没改过"，不是"另一种写法"。
    # 需要当前正文才能判断，所以单独取一次（只取命中的节点，范围很小）。
    hit_node_ids = {row.node_id for row in rows}
    if not hit_node_ids:
        return
    current = {
        node_id: (title or "", text or "")
        for node_id, title, text in session.execute(
            select(Node.id, Node.title, Node.content).where(
                Node.id.in_(hit_node_ids)
            )
        ).all()
    }
    for row in rows:
        text = row.content or ""
        node_title, current_text = current.get(row.node_id, ("", ""))
        if text == current_text:
            continue
        for start, end, term in _find_all(text, terms):
            outcome.total += 1
            if len(outcome.hits) >= limit:
                outcome.truncated = True
                continue
            outcome.hits.append(
                SearchHit(
                    node_id=row.node_id,
                    node_title=node_title,
                    revision_id=row.id,
                    source_kind="revision",
                    start=start,
                    end=end,
                    matched=term,
                    excerpt=_excerpt_at(text, start, end),
                    order_index=order_of.get(row.node_id, 0),
                )
            )


def count_matches(text: str, needle: str) -> int:
    """纯字面计数。替换前用它估算影响面，不做任何模糊匹配。"""
    if not needle:
        return 0
    return len(re.findall(re.escape(needle), text))