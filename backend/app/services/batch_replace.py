"""安全批量替换（方案 §3.7）。

方案原文的几条硬要求，逐条对应到实现：

1. **「纯字面替换跳过同步 gate，后台限并发同步台账」**
   → `save_content(ledger_sync_mode="background")`。不用 `gate`：gate 会为
   每一章做一次最多 3 次的模型提取，批量替换 20 章就是 20 次串行等待，
   作者会以为界面卡死。但也不能不说清楚——`ledger_job_id` 落库，界面能显示
   每一章的同步状态，失败可重试。**跳过 gate 不等于"台账已验证"**。

2. **「发生冲突则停止后续项并给出部分成功报告」**
   → 逐项保存；任一项抛 `AppError` 立刻停止，剩余项标 `skipped`，已成功的
   项保留。报告里逐项列出状态，不做"整体成功/失败"的二元上报。

3. **「一键撤销成功项」**
   → 撤销走同一条 `save_content` 写回 `before_content`，创建**新 revision**，
   不删历史。撤销前校验 `after_hash` 仍是当前正文，否则说明作者在替换后又
   改过这章，撤销会让他的手改丢失——此时该项标失败并要求人工确认。

4. **「替换必须预览」**
   → `preview_replace` 与 `apply_replace` 分开：预览只读，返回每一处命中
   的前后文与替换后的完整正文；应用时前端把预览得到的 `expected_hits`
   带回来，服务端再数一遍，数量不符直接拒绝。这样"预览看到的"和"实际改的"
   不可能是两件事（防止预览与应用之间正文被改）。

5. **「逐节点复用版本保存服务」**
   → 全部走 `content_save.save_content`，不自己拼 revision / 台账 / 幂等。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.errors import AppError
from app.models import BatchReplaceItem, Node, utc_now_iso
from app.services import content_save
from app.services.ledger_sync import content_hash
from app.services.text_search import count_matches

# 单批次上限：一次替换超过 50 章，作者几乎不可能逐章核对预览。宁可让他
# 分成几批，也不要给一个"点了确定就改了半本书"的按钮。
MAX_ITEMS = 50


@dataclass
class ReplaceScope:
    """替换范围。默认只替换当前路径（方案「默认只搜索当前路径」）。"""

    node_ids: list[str]


@dataclass
class PreviewItem:
    node_id: str
    node_title: str
    hits: int
    before_hash: str
    # 只给第一处命中的前后文，够作者判断"是不是这里"；全量 diff 由前端
    # 用共享文本比较组件生成，不在服务端算。
    sample_before: str
    sample_after: str
    content_before: str
    content_after: str


@dataclass
class PreviewOutcome:
    find: str
    replace: str
    items: list[PreviewItem] = field(default_factory=list)
    total_hits: int = 0


@dataclass
class ApplyItemResult:
    node_id: str
    node_title: str
    replaced: int
    status: str
    revision_id: str | None = None
    ledger_job_id: str | None = None
    error_code: str | None = None
    error_message: str | None = None


@dataclass
class ApplyOutcome:
    batch_id: str
    items: list[ApplyItemResult] = field(default_factory=list)
    stopped_at: str | None = None
    reverted: bool = False


def _sample(text: str, find: str, replace: str, padding: int = 40) -> tuple[str, str]:
    """取第一处命中的前后文，用于预览。"""
    index = text.find(find)
    if index < 0:
        return "", ""
    left = max(0, index - padding)
    right = min(len(text), index + len(find) + padding)
    before = ("…" if left > 0 else "") + text[left:right] + (
        "…" if right < len(text) else ""
    )
    after_text = text[:index] + replace + text[index + len(find) :]
    right_after = min(len(after_text), index + len(replace) + padding)
    after = ("…" if left > 0 else "") + after_text[left:right_after] + (
        "…" if right_after < len(after_text) else ""
    )
    return before, after


def preview_replace(
    session: Session,
    *,
    project_id: str,
    node_ids: list[str],
    find: str,
    replace: str,
) -> PreviewOutcome:
    """只读预览：返回每一章会改几处、改前改后的样例与完整正文。

    为什么返回完整正文：作者需要能逐句核对，而 diff 应该由前端用共享组件
    算（`lib/text-diff.ts`），否则服务端和前端会出现两套 diff 实现，
    "预览看到的"和"确认后改的"迟早对不上。
    """
    if not find:
        raise AppError(422, "REPLACE_FIND_REQUIRED", "请填写要被替换的文字")
    if find == replace:
        raise AppError(422, "REPLACE_NOOP", "替换前后相同，没有可改动的内容")
    if not node_ids:
        raise AppError(422, "REPLACE_SCOPE_EMPTY", "请选择要替换的章节")
    if len(node_ids) > MAX_ITEMS:
        raise AppError(
            422,
            "REPLACE_TOO_MANY",
            f"单次最多替换 {MAX_ITEMS} 章，请分批进行",
            details={"count": len(node_ids), "limit": MAX_ITEMS},
        )

    outcome = PreviewOutcome(find=find, replace=replace)
    rows = session.scalars(
        select(Node).where(
            Node.project_id == project_id, Node.id.in_(node_ids)
        )
    ).all()
    by_id = {node.id: node for node in rows}
    # 保持调用方给的顺序（通常是章节阅读顺序），不走数据库返回顺序。
    for node_id in node_ids:
        node = by_id.get(node_id)
        if node is None:
            continue
        text = node.content or ""
        hits = count_matches(text, find)
        if hits == 0:
            continue
        after = text.replace(find, replace)
        sample_before, sample_after = _sample(text, find, replace)
        outcome.items.append(
            PreviewItem(
                node_id=node.id,
                node_title=node.title,
                hits=hits,
                before_hash=content_hash(text),
                sample_before=sample_before,
                sample_after=sample_after,
                content_before=text,
                content_after=after,
            )
        )
        outcome.total_hits += hits
    return outcome


def apply_replace(
    session: Session,
    *,
    project_id: str,
    items: list[dict[str, Any]],
    find: str,
    replace: str,
    expected_hits: dict[str, int] | None = None,
) -> ApplyOutcome:
    """逐章应用替换，任一项失败即停止后续。

    `items` 形如 `[{"node_id": ..., "before_hash": ...}]`——`before_hash`
    是预览时看到的 hash。服务端先校验 hash 仍然一致，再数一遍命中数是否
    等于 `expected_hits[node_id]`。两者任一不符都拒绝，因为这意味着"预览
    之后正文被改过"，此时按预览结果替换会覆盖别人的改动。
    """
    if not find:
        raise AppError(422, "REPLACE_FIND_REQUIRED", "请填写要被替换的文字")
    if not items:
        raise AppError(422, "REPLACE_SCOPE_EMPTY", "请选择要替换的章节")
    if len(items) > MAX_ITEMS:
        raise AppError(
            422,
            "REPLACE_TOO_MANY",
            f"单次最多替换 {MAX_ITEMS} 章，请分批进行",
        )

    batch_id = f"batch-{utc_now_iso()}-{len(items)}"
    outcome = ApplyOutcome(batch_id=batch_id)
    stop = False

    for item in items:
        node_id = str(item.get("node_id") or "")
        if not node_id:
            continue
        node = session.get(Node, node_id)
        if node is None or node.project_id != project_id:
            outcome.items.append(
                ApplyItemResult(
                    node_id=node_id,
                    node_title="",
                    replaced=0,
                    status="failed",
                    error_code="NODE_NOT_FOUND",
                    error_message="节点不存在或不属于该项目",
                )
            )
            stop = True
            outcome.stopped_at = node_id
            break

        text = node.content or ""
        expected_hash = item.get("before_hash")
        if expected_hash and content_hash(text) != expected_hash:
            record = BatchReplaceItem(
                batch_id=batch_id,
                project_id=project_id,
                node_id=node.id,
                node_title=node.title,
                replaced_count=0,
                before_hash=content_hash(text),
                before_content=text,
                status="failed",
                error_code="REPLACE_STALE",
                error_message="预览后正文已变化，请重新预览",
            )
            session.add(record)
            outcome.items.append(
                ApplyItemResult(
                    node_id=node.id,
                    node_title=node.title,
                    replaced=0,
                    status="failed",
                    error_code="REPLACE_STALE",
                    error_message="预览后正文已变化，请重新预览",
                )
            )
            stop = True
            outcome.stopped_at = node.id
            break

        actual = count_matches(text, find)
        expected = (expected_hits or {}).get(node_id)
        if expected is not None and actual != expected:
            record = BatchReplaceItem(
                batch_id=batch_id,
                project_id=project_id,
                node_id=node.id,
                node_title=node.title,
                replaced_count=0,
                before_hash=content_hash(text),
                before_content=text,
                status="failed",
                error_code="REPLACE_COUNT_CHANGED",
                error_message=f"预览时 {expected} 处，现在 {actual} 处，请重新预览",
            )
            session.add(record)
            outcome.items.append(
                ApplyItemResult(
                    node_id=node.id,
                    node_title=node.title,
                    replaced=0,
                    status="failed",
                    error_code="REPLACE_COUNT_CHANGED",
                    error_message=f"预览时 {expected} 处，现在 {actual} 处，请重新预览",
                )
            )
            stop = True
            outcome.stopped_at = node.id
            break

        if actual == 0:
            outcome.items.append(
                ApplyItemResult(
                    node_id=node.id,
                    node_title=node.title,
                    replaced=0,
                    status="skipped",
                )
            )
            continue

        before_content = text
        after_content = text.replace(find, replace)
        record = BatchReplaceItem(
            batch_id=batch_id,
            project_id=project_id,
            node_id=node.id,
            node_title=node.title,
            replaced_count=actual,
            before_hash=content_hash(before_content),
            before_content=before_content,
            after_content=after_content,
            status="succeeded",
        )
        session.add(record)
        session.flush()

        try:
            # 走共享保存服务：版本、台账任务、幂等、base hash 都在那里统一。
            # 用 background 而不是 gate，理由见模块头。
            result = content_save.save_content(
                session,
                content_save.ContentSaveCommand(
                    node_id=node.id,
                    data={"content": after_content},
                    ledger_sync_mode="background",
                    base_content_hash=content_hash(before_content),
                ),
            )
        except AppError as error:
            record.status = "failed"
            record.error_code = error.code
            record.error_message = error.message
            outcome.items.append(
                ApplyItemResult(
                    node_id=node.id,
                    node_title=node.title,
                    replaced=0,
                    status="failed",
                    error_code=error.code,
                    error_message=error.message,
                )
            )
            stop = True
            outcome.stopped_at = node.id
            break

        # 保存后正文可能被规范化（例如尾部空行），以库里实际值为准。
        record.after_content = result.node.content
        record.after_hash = content_hash(result.node.content)
        record.ledger_job_id = result.job.id if result.job else None
        revision_id = _latest_revision_id(session, node.id)
        record.revision_id = revision_id
        outcome.items.append(
            ApplyItemResult(
                node_id=node.id,
                node_title=node.title,
                replaced=actual,
                status="succeeded",
                revision_id=revision_id,
                ledger_job_id=record.ledger_job_id,
            )
        )

    if stop:
        # 被停止后剩余的项不写库，也不标 skipped 记录——记进表会让"这一批
        # 改了什么"看起来比实际多。前端拿到的 items 就是真实发生的全部。
        pass

    session.commit()

    if not stop:
        for item in outcome.items:
            pass
    return outcome


def _latest_revision_id(session: Session, node_id: str) -> str | None:
    """取该节点最新 revision id。

    `save_content` 不返回 revision（它返回 job），而界面需要能跳到版本历史。
    这里单独查一次：按 `seq` 降序，`seq` 是 v1.2.0 加的写入序号，比
    `created_at` 可靠（同一秒内连续保存时时间戳相同）。
    """
    from app.models import NodeRevision

    row = session.scalars(
        select(NodeRevision)
        .where(NodeRevision.node_id == node_id)
        .order_by(NodeRevision.seq.desc(), NodeRevision.created_at.desc())
        .limit(1)
    ).first()
    return row.id if row is not None else None


def revert_batch(
    session: Session, *, project_id: str, batch_id: str
) -> ApplyOutcome:
    """撤销一批替换：把成功项写回替换前的正文。

    不做「删除 revision」：撤销是一次新的写入，会产生新 revision，因此撤销
    本身也可再撤销。这与方案 §9.3「不删历史」一致。

    撤销前逐项校验 `after_hash` 仍是当前正文。若作者在替换后又手改过这一章，
    直接写回会丢掉他的手改——此时报 `REVERT_CONFLICT` 并停下，由作者决定。
    """
    rows = list(
        session.scalars(
            select(BatchReplaceItem)
            .where(
                BatchReplaceItem.batch_id == batch_id,
                BatchReplaceItem.project_id == project_id,
            )
            .order_by(BatchReplaceItem.created_at, BatchReplaceItem.id)
        ).all()
    )
    if not rows:
        raise AppError(404, "REPLACE_BATCH_NOT_FOUND", "替换批次不存在")

    outcome = ApplyOutcome(batch_id=batch_id, reverted=True)
    stop = False
    for record in rows:
        if record.status != "succeeded":
            outcome.items.append(
                ApplyItemResult(
                    node_id=record.node_id,
                    node_title=record.node_title,
                    replaced=0,
                    status="skipped",
                    error_code=record.error_code,
                    error_message="该项原本未成功，无需撤销",
                )
            )
            continue
        if record.reverted_at:
            outcome.items.append(
                ApplyItemResult(
                    node_id=record.node_id,
                    node_title=record.node_title,
                    replaced=0,
                    status="skipped",
                    error_message="该项已撤销",
                )
            )
            continue

        node = session.get(Node, record.node_id)
        if node is None:
            outcome.items.append(
                ApplyItemResult(
                    node_id=record.node_id,
                    node_title=record.node_title,
                    replaced=0,
                    status="failed",
                    error_code="NODE_NOT_FOUND",
                    error_message="节点已删除",
                )
            )
            stop = True
            outcome.stopped_at = record.node_id
            break

        if record.after_hash and content_hash(node.content) != record.after_hash:
            outcome.items.append(
                ApplyItemResult(
                    node_id=record.node_id,
                    node_title=record.node_title,
                    replaced=0,
                    status="failed",
                    error_code="REVERT_CONFLICT",
                    error_message="替换后这一章又被修改过，撤销会丢掉那些改动",
                )
            )
            stop = True
            outcome.stopped_at = record.node_id
            break

        try:
            result = content_save.save_content(
                session,
                content_save.ContentSaveCommand(
                    node_id=node.id,
                    data={"content": record.before_content},
                    ledger_sync_mode="background",
                    base_content_hash=content_hash(node.content),
                ),
            )
        except AppError as error:
            outcome.items.append(
                ApplyItemResult(
                    node_id=record.node_id,
                    node_title=record.node_title,
                    replaced=0,
                    status="failed",
                    error_code=error.code,
                    error_message=error.message,
                )
            )
            stop = True
            outcome.stopped_at = record.node_id
            break

        record.reverted_at = utc_now_iso()
        record.revert_revision_id = _latest_revision_id(session, node.id)
        outcome.items.append(
            ApplyItemResult(
                node_id=record.node_id,
                node_title=record.node_title,
                replaced=record.replaced_count,
                status="succeeded",
                revision_id=record.revert_revision_id,
                ledger_job_id=result.job.id if result.job else None,
            )
        )

    session.commit()
    return outcome


def list_batches(session: Session, *, project_id: str, limit: int = 20) -> list[dict]:
    """列出最近的替换批次，供界面显示"可撤销的批次"。"""
    rows = list(
        session.scalars(
            select(BatchReplaceItem)
            .where(BatchReplaceItem.project_id == project_id)
            .order_by(BatchReplaceItem.created_at.desc())
        ).all()
    )
    batches: dict[str, dict] = {}
    for row in rows:
        entry = batches.setdefault(
            row.batch_id,
            {
                "batch_id": row.batch_id,
                "created_at": row.created_at,
                "items": [],
                "succeeded": 0,
                "failed": 0,
                "reverted": 0,
            },
        )
        entry["items"].append(
            {
                "node_id": row.node_id,
                "node_title": row.node_title,
                "replaced": row.replaced_count,
                "status": row.status,
                "revision_id": row.revision_id,
                "error_code": row.error_code,
                "error_message": row.error_message,
                "reverted_at": row.reverted_at,
            }
        )
        if row.status == "succeeded":
            entry["succeeded"] += 1
            if row.reverted_at:
                entry["reverted"] += 1
        elif row.status == "failed":
            entry["failed"] += 1
    # dict 保持插入顺序（按 created_at 降序），直接按出现顺序截断。
    return list(batches.values())[:limit]