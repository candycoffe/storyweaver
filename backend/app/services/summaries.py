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
import threading
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.config import get_settings
from app.errors import AppError
from app.models import AppConfig, Node, NodeSummary, Project, utc_now_iso
from app.schemas import GenerationMeta
from app.services.ledger_sync import content_hash, lock_manuscript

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


def ordered_by_recency(session: Session, statement):
    """按「真正的最新」排序。

    created_at 只到秒；同一秒里「旧摘要」和「后台刷新出的新摘要」会并列，
    再按 uuid 主键排就是随机——可能把旧的当成最新读出来（甚至把 stale
    当成 active 返回）。SQLite 的 rowid 是插入顺序，才是先后关系的真相。
    """
    if session.get_bind().dialect.name == "sqlite":
        return statement.order_by(text("rowid DESC"))
    return statement.order_by(
        NodeSummary.created_at.desc(), NodeSummary.id.desc()
    )


def latest_summary(session: Session, node_id: str) -> NodeSummary | None:
    """最近一条摘要（含 stale）：作者要能看到「已过期」这件事。"""
    statement = select(NodeSummary).where(NodeSummary.node_id == node_id)
    return session.scalars(ordered_by_recency(session, statement).limit(1)).first()


def is_fresh(summary: NodeSummary, node: Node) -> bool:
    """摘要是否仍对应当前正文。"""
    return (summary.status == "active" and summary.source_hash == content_hash(node.content)
            and summary.content_generation == node.content_generation)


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
            "- 只写正文确证的因果、行动、结果、态度变化与未决事项；创作计划不算事实；",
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
        content_generation=node.content_generation,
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



# --- 后台刷新与每日额度（方案 C2 的后台部分） -------------------------------
# 只刷新「已存在的摘要」，不自动首建：一本 40 章的书第一次保存就触发 40 次
# 调用是不可接受的成本，首建仍由作者在节点详情点一次。这是与方案原文
# 「停止编辑 5 分钟后排队」的已知偏差，写在 §3.9/C2 的实施状态里。
DAILY_LIMIT_PER_PROJECT = 10
_executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="summary-refresh")
_pending_lock = threading.Lock()
_pending: set[str] = set()
_dirty: set[str] = set()


def quota_key(project_id: str, day: str | None = None) -> str:
    """按「项目 + 日期」记额度；用 app_config 存，不新开表。"""
    return f"summary_quota:{project_id}:{day or utc_now_iso()[:10]}"


def remaining_quota(session: Session, project_id: str) -> int:
    row = session.get(AppConfig, quota_key(project_id))
    used = int(row.value) if row is not None and str(row.value).isdigit() else 0
    return max(0, DAILY_LIMIT_PER_PROJECT - used)


def _consume_quota(session: Session, project_id: str) -> bool:
    key = quota_key(project_id)
    row = session.get(AppConfig, key)
    used = int(row.value) if row is not None and str(row.value).isdigit() else 0
    if used >= DAILY_LIMIT_PER_PROJECT:
        return False
    if row is None:
        row = AppConfig(key=key, value="0")
        session.add(row)
    row.value = str(used + 1)
    session.commit()
    return True


def generate_for_node(
    session: Session,
    project: Project,
    node: Node,
    *,
    provider_factory=None,
) -> tuple[NodeSummary, list[str], GenerationMeta]:
    """生成一条摘要并落库；调用方负责事务边界（这里是自提交）。

    路由与后台任务共用这一份，避免「手动生成」和「后台刷新」两条路径
    写出不同的 source_hash 或跳过同 hash 复用。
    """
    import time

    from app.config import get_settings
    from app.llm import LLMService, build_provider

    body = (node.content or "").strip()
    if len(body) < MIN_CONTENT_CHARS:
        raise AppError(
            422,
            "SUMMARY_CONTENT_TOO_SHORT",
            f"正文不足 {MIN_CONTENT_CHARS} 字，暂不需要摘要",
            False,
        )
    low, high = target_range(len(body))
    system, user = build_prompt(node, low=low, high=high)
    identity = (node.id, project.id, node.content_generation, node.content)
    session.rollback()
    settings = get_settings()
    factory = provider_factory or build_provider
    provider = factory(settings)
    try:
        service = LLMService(
            provider=provider,
            session=session,
            project_id=identity[1],
            max_output_tokens=min(settings.max_output_tokens, 1200),
            deadline=time.monotonic() + settings.ai_request_deadline_seconds,
        )
        parsed, result = service.generate_json(
            endpoint="node:summary",
            system=system,
            user=user,
            task="node_summary",
        )
    finally:
        close = getattr(provider, "close", None)
        if callable(close):
            close()

    text, warnings = normalize(parsed, low=low, high=high)
    session.rollback()
    node = lock_manuscript(session, *identity)
    project = session.get(Project, identity[1], populate_existing=True)
    existing = latest_summary(session, node.id)
    if existing is not None and is_fresh(existing, node):
        session.commit()
        return existing, warnings, GenerationMeta(model=result.model, prompt_tokens=result.prompt_tokens, completion_tokens=result.completion_tokens)
    row = store(
        session,
        project,
        node,
        summary=text,
        revision_id=None,
    )
    session.commit()
    meta = GenerationMeta(
        model=result.model,
        prompt_tokens=result.prompt_tokens,
        completion_tokens=result.completion_tokens,
    )
    return row, warnings, meta


def _refresh_once(node_id: str, factory) -> None:
    """一次后台刷新：正文变了才重算，且受每日额度约束。"""
    with factory() as session:
        node = session.get(Node, node_id)
        if node is None:
            return
        project = session.get(Project, node.project_id)
        if project is None:
            return
        existing = latest_summary(session, node_id)
        if existing is None:
            # 不首建：没有摘要说明作者还没点过，后台不该替他花钱。
            return
        if is_fresh(existing, node):
            return
        if len((node.content or "").strip()) < MIN_CONTENT_CHARS:
            return
        if not _consume_quota(session, project.id):
            return
        try:
            generate_for_node(session, project, node)
        except AppError:
            # 后台失败不重试：没有面向用户的失败面，手动按钮是兜底。
            session.rollback()


def schedule_refresh(node_id: str, factory) -> None:
    """正文保存后排队刷新该章摘要；同一节点同时只排一个任务。

    worker 总是按**最新正文**生成，所以「保存了两次」只花一次调用。
    """
    with _pending_lock:
        if node_id in _pending:
            _dirty.add(node_id)
            return
        _pending.add(node_id)

    def worker() -> None:
        while True:
            try:
                _refresh_once(node_id, factory)
            except Exception:
                with _pending_lock:
                    _pending.discard(node_id)
                    _dirty.discard(node_id)
                raise
            with _pending_lock:
                if node_id not in _dirty:
                    _pending.discard(node_id)
                    return
                _dirty.discard(node_id)

    if get_settings().ledger_sync_inline:
        # 测试与本地内联模式：同步跑，避免线程与临时库生命周期竞态。
        worker()
    else:
        _executor.submit(worker)
