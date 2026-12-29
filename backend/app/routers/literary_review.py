"""Explicit review action; ownership is enforced by the existing node auth guard."""
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.db import get_db
from app.errors import AppError
from app.models import Node
from app.services import literary_review as service

router = APIRouter(prefix="/nodes", tags=["literary review"])


@router.post("/{node_id}/literary-review", response_model=service.ReviewResponse)
def literary_review(node_id: str, data: service.ReviewRequest, session: Session = Depends(get_db)):
    node = session.get(Node, node_id)
    if node is None:
        raise AppError(404, "NODE_NOT_FOUND", "节点不存在")
    return service.review(session, node, data)