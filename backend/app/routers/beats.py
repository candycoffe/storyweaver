"""节拍卡 API（方案 §3.3）：节点的场景/节拍清单。

四个端点都是纯作者侧操作，没有 AI、没有门禁：

- `GET /projects/{id}/nodes/{node_id}/beats` 列表
- `POST /projects/{id}/nodes/{node_id}/beats` 新建（追加到末尾）
- `PATCH /projects/{id}/beats/{beat_id}` 改
- `DELETE /projects/{id}/beats/{beat_id}` 删
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Response, status
from sqlalchemy.orm import Session

from app.db import get_db
from app.errors import AppError
from app.models import BeatCard, Node, Project
from app.schemas import BeatCardCreate, BeatCardRead, BeatCardUpdate, BeatList
from app.services import beats

router = APIRouter(prefix="/projects", tags=["beats"])


def _project_or_404(session: Session, project_id: str) -> Project:
    project = session.get(Project, project_id)
    if project is None:
        raise AppError(404, "PROJECT_NOT_FOUND", "项目不存在")
    return project


def _node_or_404(session: Session, project_id: str, node_id: str) -> Node:
    """节点必须属于这个项目；跨项目一律 404，不泄露别的项目结构。"""
    node = session.get(Node, node_id)
    if node is None or node.project_id != project_id:
        raise AppError(404, "NODE_NOT_FOUND", "节点不存在")
    return node


def _beat_or_404(session: Session, project_id: str, beat_id: str) -> BeatCard:
    beat = session.get(BeatCard, beat_id)
    if beat is None or beat.project_id != project_id:
        raise AppError(404, "BEAT_NOT_FOUND", "节拍卡不存在")
    return beat


@router.get("/{project_id}/nodes/{node_id}/beats", response_model=BeatList)
def list_beats(
    project_id: str,
    node_id: str,
    session: Session = Depends(get_db),
) -> BeatList:
    """某节点的节拍卡列表。"""
    _project_or_404(session, project_id)
    _node_or_404(session, project_id, node_id)
    items = beats.list_beats(session, node_id)
    return BeatList(items=[beats.to_read(item) for item in items], total=len(items))


@router.post(
    "/{project_id}/nodes/{node_id}/beats",
    response_model=BeatCardRead,
    status_code=status.HTTP_201_CREATED,
)
def create_beat(
    project_id: str,
    node_id: str,
    payload: BeatCardCreate,
    session: Session = Depends(get_db),
) -> BeatCardRead:
    """新建一张节拍卡，追加到该节点卡列表末尾。"""
    project = _project_or_404(session, project_id)
    node = _node_or_404(session, project_id, node_id)
    beat = beats.create_beat(session, project, node, payload)
    return beats.to_read(beat)


@router.patch("/{project_id}/beats/{beat_id}", response_model=BeatCardRead)
def update_beat(
    project_id: str,
    beat_id: str,
    payload: BeatCardUpdate,
    session: Session = Depends(get_db),
) -> BeatCardRead:
    """改一张节拍卡；只传要改的字段。"""
    _project_or_404(session, project_id)
    beat = _beat_or_404(session, project_id, beat_id)
    return beats.to_read(beats.update_beat(session, beat, payload))


@router.delete("/{project_id}/beats/{beat_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_beat(
    project_id: str,
    beat_id: str,
    session: Session = Depends(get_db),
) -> Response:
    """删一张节拍卡。"""
    _project_or_404(session, project_id)
    beat = _beat_or_404(session, project_id, beat_id)
    beats.delete_beat(session, beat)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
