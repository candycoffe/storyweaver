"""Private author-approved style memory, in existing account-level AppConfig.
No schema migration, project archives must not copy private account preferences.
A deleted/foreign project or scene is never eligible for prompt injection.
"""
from __future__ import annotations

import hashlib
import json
from contextvars import ContextVar
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, Field
from sqlalchemy import delete as sql_delete, select
from sqlalchemy.orm import Session

from app.errors import AppError
from app.models import AppConfig, Node, Project, utc_now_iso
from app.services import accounts

actor: ContextVar[str | None] = ContextVar("author_preferences_actor", default=None)
Scope = Literal["global", "project", "scene"]
Task = Literal["generate", "polish", "both"]


class Candidate(BaseModel):
    text: str = Field(min_length=1, max_length=400)
    scope: Scope = "project"
    project_id: str | None = None
    node_id: str | None = None
    task: Task = "both"


class Preference(Candidate):
    id: str
    status: Literal["pending", "confirmed", "ignored"] = "pending"


def owner(user: accounts.CurrentUser) -> str:
    return "local" if user.is_local else "account:" + user.id


def prefix(identity: str) -> str:
    return "author_pref:v1:" + hashlib.sha256(identity.encode()).hexdigest() + ":"


def owns(identity: str, project: Project) -> bool:
    return (identity == "local" and project.user_id is None) or (
        project.user_id is not None and identity == "account:" + project.user_id
    )


def _validate_scope(session: Session, identity: str, data: Candidate) -> None:
    if not data.text.strip():
        raise AppError(422, "PREFERENCE_EMPTY", "偏好内容不能为空")
    if data.scope == "global":
        if data.project_id or data.node_id:
            raise AppError(422, "PREFERENCE_SCOPE", "全局偏好不能绑定项目或场景")
        return
    project = session.get(Project, data.project_id) if data.project_id else None
    if project is None or not owns(identity, project):
        raise AppError(404, "PROJECT_NOT_FOUND", "项目不存在")
    if data.scope == "scene":
        node = session.get(Node, data.node_id) if data.node_id else None
        if node is None or node.project_id != project.id:
            raise AppError(404, "NODE_NOT_FOUND", "场景不存在")
    elif data.node_id:
        raise AppError(422, "PREFERENCE_SCOPE", "作品偏好不可额外绑定场景")


def records(session: Session, identity: str) -> list[Preference]:
    rows = session.scalars(select(AppConfig).where(
        AppConfig.key.startswith(prefix(identity))
    ).order_by(AppConfig.key)).all()
    out = []
    for row in rows:
        try:
            item = Preference.model_validate_json(row.value)
        except ValueError:
            continue
        if row.key == prefix(identity) + item.id:
            out.append(item)
    return out


def create(session: Session, identity: str, data: Candidate) -> Preference:
    _validate_scope(session, identity, data)
    own = records(session, identity)
    if len(own) >= 100:
        raise AppError(409, "PREFERENCE_LIMIT", "偏好上限100条，请先整理")
    item = Preference(**data.model_dump(), id=uuid4().hex)
    item.text = item.text.strip()
    session.add(AppConfig(key=prefix(identity) + item.id, value=item.model_dump_json()))
    session.commit()
    return item


def _get(session: Session, identity: str, preference_id: str) -> tuple[AppConfig, Preference]:
    row = session.get(AppConfig, prefix(identity) + preference_id)
    if row is None:
        raise AppError(404, "PREFERENCE_NOT_FOUND", "偏好不存在")
    return row, Preference.model_validate_json(row.value)


def decide(session: Session, identity: str, preference_id: str,
           decision: Literal["confirmed", "ignored"]) -> Preference:
    row, item = _get(session, identity, preference_id)
    if decision == "confirmed":
        _validate_scope(session, identity, item)
    item.status = decision
    row.value = item.model_dump_json()
    session.commit()
    return item


def delete(session: Session, identity: str, preference_id: str) -> None:
    row, _ = _get(session, identity, preference_id)
    session.delete(row)
    session.commit()


def purge_account(session: Session, user_id: str) -> None:
    """Explicit account deletion removes private memory, in the same transaction."""
    identity = "account:" + user_id
    for key_prefix in (prefix(identity), snippet_prefix(identity)):
        session.execute(sql_delete(AppConfig).where(AppConfig.key.startswith(key_prefix)))


def for_writing(session: Session, project: Project, node: Node, mode: str) -> list[Preference]:
    # No inferred owner for privileged admin, worker, or another account.
    identity = actor.get()
    if mode not in {"generate", "polish"} or identity is None or not owns(identity, project):
        return []
    choices = [
        item for item in records(session, identity)
        if item.status == "confirmed"
        and item.task in {mode, "both"}
        and (item.scope == "global" or (
            item.project_id == project.id and (
                item.scope == "project" or item.node_id == node.id
            )
        ))
    ]
    # More specific rules first; hard constraints and new user instructions always take precedence.
    order = {"scene": 0, "project": 1, "global": 2}
    result, seen, chars = [], set(), 0
    for item in sorted(choices, key=lambda row: (order[row.scope], row.id)):
        if item.text in seen:
            continue
        if chars + len(item.text) > 1600:
            continue
        result.append(item)
        chars += len(item.text)
        seen.add(item.text)
        if len(result) == 8:
            break
    return result


# Separate private collection; no code path in for_writing reads these records.
class SnippetInput(BaseModel):
    title: str = Field(min_length=1, max_length=80)
    text: str = Field(min_length=1, max_length=1200)
    scope: Literal["global", "project"] = "project"
    project_id: str | None = None
    own_work: Literal[True]


class Snippet(SnippetInput):
    id: str
    created_at: str


def snippet_prefix(identity: str) -> str:
    return "author_snippet:v1:" + hashlib.sha256(identity.encode()).hexdigest() + ":"


def snippets(session: Session, identity: str) -> list[Snippet]:
    key_prefix = snippet_prefix(identity)
    rows = session.scalars(select(AppConfig).where(AppConfig.key.startswith(key_prefix))).all()
    result = []
    for row in rows:
        try:
            item = Snippet.model_validate_json(row.value)
        except ValueError:
            continue
        if row.key == key_prefix + item.id:
            result.append(item)
    return sorted(result, key=lambda item: (item.created_at, item.id), reverse=True)


def save_snippet(session: Session, identity: str, data: SnippetInput) -> Snippet:
    if not data.title.strip() or not data.text.strip():
        raise AppError(422, "SNIPPET_EMPTY", "片段名称和正文不能为空")
    if data.scope == "global":
        if data.project_id is not None:
            raise AppError(422, "SNIPPET_SCOPE", "全局片段不能绑定作品")
    else:
        project = session.get(Project, data.project_id) if data.project_id else None
        if project is None or not owns(identity, project):
            raise AppError(404, "PROJECT_NOT_FOUND", "项目不存在")
    existing = snippets(session, identity)
    if len(existing) >= 100:
        raise AppError(409, "SNIPPET_LIMIT", "片段上限100条，请先整理")
    item = Snippet(**data.model_dump(), id=uuid4().hex, created_at=utc_now_iso())
    item.title, item.text = item.title.strip(), item.text.strip()
    if any(row.scope == item.scope and row.project_id == item.project_id and row.text == item.text
           for row in existing):
        raise AppError(409, "SNIPPET_DUPLICATE", "相同范围内已收藏这段文字")
    session.add(AppConfig(key=snippet_prefix(identity) + item.id, value=item.model_dump_json()))
    session.commit()
    return item


def delete_snippet(session: Session, identity: str, snippet_id: str) -> None:
    row = session.get(AppConfig, snippet_prefix(identity) + snippet_id)
    if row is None:
        raise AppError(404, "SNIPPET_NOT_FOUND", "片段不存在")
    session.delete(row)
    session.commit()