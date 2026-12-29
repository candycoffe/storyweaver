from __future__ import annotations
import json
from typing import Literal

KnowledgeState = bool | Literal["partial"]


def knowledge_state(value) -> KnowledgeState:
    """Only an explicit positive assertion grants full knowledge."""
    if value is True or value == "true" or value == "知":
        return True
    if isinstance(value,str) and value.strip().lower() in {"partial","部分","部分知情","partially_known"}:
        return "partial"
    return False


def knowledge_dict(value) -> dict[str,KnowledgeState]:
    if isinstance(value,str):
        try:
            value=json.loads(value)
        except (TypeError,ValueError):
            return {}
    if not isinstance(value,dict):
        return {}
    return {str(key):knowledge_state(item) for key,item in value.items()}


def knowledge_label(value) -> str:
    state=knowledge_state(value)
    return "知" if state is True else ("部分知情" if state=="partial" else "不知")
