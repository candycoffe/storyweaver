"""工具注册表：Schema 校验、授权和结果长度上限。"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, ValidationError

from app.errors import AppError


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    schema: type[BaseModel]
    executor: Callable[..., dict[str, Any]]
    write_scope: str | None = None

    @property
    def write(self) -> bool:
        return self.write_scope is not None


class ToolRegistry:
    def __init__(self, specs: list[ToolSpec]) -> None:
        self._specs = {spec.name: spec for spec in specs}

    def names(self) -> list[str]:
        return list(self._specs)

    def describe(self) -> list[dict[str, Any]]:
        return [
            {
                "name": spec.name,
                "description": spec.description,
                "input_schema": spec.schema.model_json_schema(),
                "write": spec.write,
            }
            for spec in self._specs.values()
        ]

    def execute(
        self, name: str, arguments: dict[str, Any], context: Any
    ) -> dict[str, Any]:
        spec = self._specs.get(name)
        if spec is None:
            raise AppError(403, "AGENT_TOOL_UNAUTHORIZED", "工具不在白名单", False)
        if name not in _authorized_tool_names(context.run.authorized_tools_json):
            raise AppError(
                403,
                "AGENT_TOOL_UNAUTHORIZED",
                "当前运行未授权该工具",
                False,
            )
        if spec.write_scope and not _has_write_scope(
            context.run.write_scope_json,
            spec.write_scope,
        ):
            raise AppError(
                403,
                "AGENT_WRITE_UNAUTHORIZED",
                "当前运行未授权该写入动作",
                False,
            )
        try:
            validated = spec.schema.model_validate(arguments)
        except ValidationError as exc:
            raise AppError(
                422,
                "AGENT_TOOL_ARGUMENTS_INVALID",
                "工具参数不合法",
                False,
                details={"errors": exc.errors()[:3]},
            ) from exc
        result = spec.executor(validated, context)
        return _limit_result(result)


def _authorized_tool_names(raw: str | None) -> set[str]:
    try:
        value = json.loads(raw or "[]")
    except (TypeError, ValueError):
        return set()
    if not isinstance(value, list):
        return set()
    return {str(item) for item in value if str(item).strip()}


def _has_write_scope(raw: str | None, scope: str) -> bool:
    try:
        value = json.loads(raw or "{}")
    except (TypeError, ValueError):
        return False
    if not isinstance(value, dict):
        return False
    if scope == "draft":
        return value.get("draft") is True
    if scope == "content_proposal":
        return value.get("proposal") == "node_content"
    return False


def _limit_result(result: dict[str, Any]) -> dict[str, Any]:
    """保证发送给模型的消息有界；正文由来源分页工具负责。"""
    encoded = __import__("json").dumps(result, ensure_ascii=False)
    if len(encoded) <= 4000:
        return result
    data = result.get("data")
    if isinstance(data, dict):
        text = data.get("content")
        if isinstance(text, str) and len(text) > 2400:
            data = {**data, "content": text[:2400] + "…（已截断）"}
        else:
            encoded_data = __import__("json").dumps(data, ensure_ascii=False)
            data = {"truncated": True, "preview": encoded_data[:2400]}
        result = {**result, "data": data}
    if len(__import__("json").dumps(result, ensure_ascii=False)) > 4000:
        result = {
            "status": result.get("status", "success"),
            "summary": str(result.get("summary") or "工具结果已压缩")[:500],
            "data": {"truncated": True},
            "source_refs": result.get("source_refs", []),
            "warnings": result.get("warnings", []),
            "error": result.get("error"),
        }
    return result

