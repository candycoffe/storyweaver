"""故事树与节点 API（设计说明 2.2 / 3.1 / 5.2）。

W1 读写闭环：树读取、节点新建/编辑/删除、选中切换路径、标记结尾，
以及由 mock provider 提供的候选生成。正文生成与历史版本属于 W2，
不在此处实现。
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Response, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_db
from app.errors import AppError
from app.mock_llm import generate_candidates
from app.models import Node, Project
from app.path_service import (
    compute_active_path,
    delete_node,
    get_root,
    select_node,
)
from app.schemas import (
    CandidateGenerateRequest,
    CandidateListRead,
    NodeCreate,
    NodeEndingUpdate,
    NodeRead,
    NodeUpdate,
    SelectNodeResult,
    StoryTreeRead,
    node_to_read,
)

router = APIRouter(tags=["tree"])


def _get_project_or_404(session: Session, project_id: str) -> Project:
    project = session.get(Project, project_id)
    if project is None:
        raise AppError(404, "PROJECT_NOT_FOUND", "项目不存在")
    return project


def _get_node_or_404(session: Session, node_id: str) -> Node:
    node = session.get(Node, node_id)
    if node is None:
        raise AppError(404, "NODE_NOT_FOUND", "节点不存在")
    return node


@router.get("/projects/{project_id}/tree", response_model=StoryTreeRead)
def get_tree(project_id: str, session: Session = Depends(get_db)) -> StoryTreeRead:
    """返回项目全部节点 + 当前路径。"""
    project = _get_project_or_404(session, project_id)
    path = compute_active_path(session, project_id)
    nodes = session.scalars(
        select(Node)
        .where(Node.project_id == project_id)
        .order_by(Node.order_index, Node.created_at, Node.id)
    ).all()
    return StoryTreeRead(
        nodes=[node_to_read(node) for node in nodes],
        active_node_id=project.active_node_id,
        active_path=[node.id for node in path],
        node_count=len(nodes),
    )


@router.post(
    "/projects/{project_id}/nodes",
    response_model=NodeRead,
    status_code=status.HTTP_201_CREATED,
)
def create_node(
    project_id: str,
    payload: NodeCreate,
    session: Session = Depends(get_db),
) -> NodeRead:
    """新建节点。无 `parent_id` 即根节点（每项目唯一）；有则作为子节点。

    根节点直接进入当前路径；子节点默认是 `candidate`，等待选中。
    """
    project = _get_project_or_404(session, project_id)

    if payload.parent_id is not None:
        parent = session.get(Node, payload.parent_id)
        if parent is None:
            raise AppError(404, "NODE_NOT_FOUND", "父节点不存在")
        if parent.project_id != project_id:
            raise AppError(422, "VALIDATION_ERROR", "父节点不属于当前项目")
        if payload.order_index is None:
            max_order = session.scalar(
                select(func.max(Node.order_index)).where(
                    Node.parent_id == parent.id
                )
            )
            order_index = 0 if max_order is None else int(max_order) + 1
        else:
            order_index = payload.order_index
    else:
        if get_root(session, project_id) is not None:
            raise AppError(409, "ROOT_EXISTS", "项目已有根节点")
        order_index = payload.order_index if payload.order_index is not None else 0

    node = Node(
        project_id=project_id,
        parent_id=payload.parent_id,
        title=payload.title,
        summary=payload.summary,
        core=payload.core,
        content=payload.content,
        writing_mode=payload.writing_mode,
        status="candidate",
        order_index=order_index,
        position_x=payload.position_x,
        position_y=payload.position_y,
    )
    if payload.parent_id is None:
        node.status = "selected"

    session.add(node)
    # `id` 是 Python 端默认值，flush 后才有 UUID，之后才能写入活动节点。
    session.flush()
    if payload.parent_id is None:
        project.active_node_id = node.id
    session.commit()
    return node_to_read(node)


@router.post("/nodes/{node_id}/candidates:generate", response_model=CandidateListRead)
def generate_candidates_for_node(
    node_id: str,
    payload: CandidateGenerateRequest,
    session: Session = Depends(get_db),
) -> CandidateListRead:
    """以该节点为父生成 3–5 个候选（W1 为 mock provider，决策 D1）。

    候选直接落库为 `candidate` 子节点：可编辑、可选中，未选的保留；
    「换一批」再次调用即可。`instruction` 在 mock 下不参与内容生成，
    W2 换成真实 provider 时按设计说明第 7 节拼进提示词。
    """
    parent = _get_node_or_404(session, node_id)
    siblings = session.scalars(select(Node).where(Node.parent_id == parent.id)).all()
    base_order = max((sibling.order_index for sibling in siblings), default=-1) + 1

    drafts = generate_candidates(
        existing_titles={sibling.title for sibling in siblings},
        count=payload.count,
    )
    created = [
        Node(
            project_id=parent.project_id,
            parent_id=parent.id,
            title=draft["title"],
            summary=draft["summary"],
            core=draft["core"],
            status="candidate",
            order_index=base_order + offset,
        )
        for offset, draft in enumerate(drafts)
    ]
    session.add_all(created)
    session.commit()
    return CandidateListRead(candidates=[node_to_read(node) for node in created])


@router.patch("/nodes/{node_id}", response_model=NodeRead)
def update_node(
    node_id: str,
    payload: NodeUpdate,
    session: Session = Depends(get_db),
) -> NodeRead:
    """改标题/摘要/核心/正文/写作模式/排序/画布位置。"""
    node = _get_node_or_404(session, node_id)
    data: dict[str, Any] = payload.model_dump(exclude_unset=True)

    # 数据库 NOT NULL 的列，显式传 null 视为参数错误，而不是清空。
    for field in ("title", "summary", "writing_mode", "order_index"):
        if field in data and data[field] is None:
            raise AppError(422, "VALIDATION_ERROR", "该字段不能为空")

    for field, value in data.items():
        setattr(node, field, value)

    session.commit()
    return node_to_read(node)


@router.delete("/nodes/{node_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_node(node_id: str, session: Session = Depends(get_db)) -> Response:
    """删除节点及其子分支（数据库外键级联）。"""
    node = _get_node_or_404(session, node_id)
    delete_node(session, node)
    session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/nodes/{node_id}/select", response_model=SelectNodeResult)
def select_current_node(
    node_id: str, session: Session = Depends(get_db)
) -> SelectNodeResult:
    """选中节点，切换当前路径；旧路径回到 `branch`。"""
    node = _get_node_or_404(session, node_id)
    project = _get_project_or_404(session, node.project_id)
    switched_from, active_path = select_node(session, project, node)
    session.commit()
    return SelectNodeResult(
        active_node_id=node.id,
        active_path=active_path,
        switched_from=switched_from,
    )


@router.post("/nodes/{node_id}/ending", response_model=NodeRead)
def set_ending(
    node_id: str,
    payload: NodeEndingUpdate,
    session: Session = Depends(get_db),
) -> NodeRead:
    """标记/取消结尾；允许节点仍有子节点，不强制结束。"""
    node = _get_node_or_404(session, node_id)
    node.is_ending = 1 if payload.is_ending else 0
    session.commit()
    return node_to_read(node)