"""Agent 提案应用：委托共享正文保存服务。"""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy.orm import Session

from app.errors import AppError
from app.models import Node
from app.services import content_save


@dataclass(frozen=True)
class ProposalApplication:
    project_id: str
    node_id: str
    content: str
    base_content_hash: str
    idempotency_key: str
    writing_mode: str | None = None


def content_hash(content: str | None) -> str:
    """与节点 API 使用同一正文指纹口径。"""
    from app.services import ledger_sync

    return ledger_sync.content_hash(content)


def apply_content_proposal(
    session: Session, application: ProposalApplication
) -> tuple[Node, bool]:
    """确认后写入正文；返回节点以及是否为重复 apply。

    不在此处提交，让调用方能把提案状态与正文、revision、同步任务放在
    同一事务里。提交后由路由调度共享保存服务产生的任务。
    """
    node = session.get(Node, application.node_id)
    if node is None or node.project_id != application.project_id:
        raise AppError(404, "NODE_NOT_FOUND", "节点不存在")
    if not application.content.strip():
        raise AppError(422, "CONTENT_REQUIRED", "提案正文不能为空", False)
    from app.llm.content_integrity import require_intact
    require_intact(application.content)
    try:
        result = content_save.save_content(
            session,
            content_save.ContentSaveCommand(
                node_id=application.node_id,
                data={
                    "content": application.content,
                    **(
                        {"writing_mode": application.writing_mode}
                        if application.writing_mode is not None
                        else {}
                    ),
                },
                ledger_sync_mode="background",
                idempotency_key=application.idempotency_key,
                base_content_hash=application.base_content_hash,
                commit=False,
            ),
        )
    except AppError as exc:
        if exc.code == "NODE_CONTENT_STALE":
            raise AppError(
                409,
                "AGENT_PROPOSAL_STALE",
                "目标正文已经变化，提案已过期；请重新检查后再生成",
                False,
            ) from exc
        raise
    return result.node, result.duplicate

