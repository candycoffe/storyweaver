"""Agent 决策协议；provider 只负责返回结构化决定。"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class AgentDecision:
    """模型每轮的三种合法决定。"""

    kind: str
    tool_name: str | None = None
    arguments: dict[str, Any] = field(default_factory=dict)
    message: str | None = None
    plan: list[str] = field(default_factory=list)

    @classmethod
    def from_payload(cls, payload: Any) -> "AgentDecision":
        if not isinstance(payload, dict):
            raise ValueError("decision must be an object")
        kind = str(payload.get("kind") or "").strip()
        if kind not in {"tool", "ask_user", "final"}:
            raise ValueError("kind must be tool, ask_user or final")
        plan = payload.get("plan")
        return cls(
            kind=kind,
            tool_name=(str(payload.get("tool_name")).strip()
                       if payload.get("tool_name") else None),
            arguments=(payload.get("arguments")
                       if isinstance(payload.get("arguments"), dict) else {}),
            message=(str(payload.get("message")).strip()
                     if payload.get("message") is not None else None),
            plan=[str(item) for item in plan if str(item).strip()]
            if isinstance(plan, list)
            else [],
        )


class ScriptedAgentProvider:
    """测试用确定性决策队列；不改现有 FakeProvider。"""

    name = "scripted"
    model = "scripted"

    def __init__(self, decisions: list[dict[str, Any]]) -> None:
        self.decisions = list(decisions)
        self.calls: list[dict[str, Any]] = []

    def generate_text(self, **_kwargs: Any):
        raise AssertionError("Agent decisions use generate_agent_decision")

    def generate_json(self, **_kwargs: Any):
        raise AssertionError("Agent decisions use generate_agent_decision")

    def generate_agent_decision(self, *, system: str, messages: Any, **kwargs: Any):
        from app.llm.base import LLMResult
        if not self.decisions:
            return LLMResult(
                text='{"kind":"final","message":"脚本决策已结束"}',
                model=self.model,
                prompt_tokens=1,
                completion_tokens=1,
            )
        import json
        decision = self.decisions.pop(0)
        self.calls.append({"system": system, "messages": messages, **kwargs})
        return LLMResult(
            text=json.dumps(decision, ensure_ascii=False),
            model=self.model,
            prompt_tokens=1,
            completion_tokens=1,
        )

