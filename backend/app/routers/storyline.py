"""长篇故事线 API（方案 §3.4）：只读。

只有一个端点，因为它只是把现有的大纲 / 路径 / 台账拼起来给人看：
不新建表、不写库、不调模型。
"""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.db import get_db
from app.errors import AppError
from app.models import Project
from app.schemas import StorylineRead
from app.services.storyline import build_storyline

router = APIRouter(prefix="/projects", tags=["storyline"])


@router.get("/{project_id}/storyline", response_model=StorylineRead)
def get_storyline(
    project_id: str,
    node_id: str | None = None,
    session: Session = Depends(get_db),
) -> StorylineRead:
    """当前分支的长篇故事线：路径、大纲覆盖、有效事实/关系、未回收伏笔。

    只读，且**不推断时间线**：每条事实与伏笔带着自己的来源节点，没有来源就空着。
    """
    project = session.get(Project, project_id)
    if project is None:
        raise AppError(404, "PROJECT_NOT_FOUND", "项目不存在")
    return build_storyline(session, project, node_id=node_id)
