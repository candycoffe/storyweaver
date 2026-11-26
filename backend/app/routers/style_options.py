"""文风卡 v2 的选项目录；前端从这里取板块与标签，避免前后端各写一份。"""

from __future__ import annotations

from fastapi import APIRouter

from app.llm.style_options import options_payload
from app.schemas import StyleOptionsRead

router = APIRouter(tags=["style"])


@router.get("/style-options", response_model=StyleOptionsRead)
def get_style_options() -> StyleOptionsRead:
    return StyleOptionsRead.model_validate(options_payload())