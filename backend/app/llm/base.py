"""LLM provider 抽象（W2）。

provider 只负责发请求和返回原始文本；JSON 解析、重试与日志由
`LLMService` 统一处理，方便 mock / fake / 真实模型互换。
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Protocol


@dataclass(frozen=True)
class LLMResult:
    """一次模型调用的原始结果。"""

    text: str
    model: str
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    # provider 返回的结束原因（如 stop / length）。`length` 意味着输出被
    # max_tokens 截断——这是 JSON 解析失败的常见成因，不记录它就只能
    # 看到「不是合法 JSON」而无法判断该调大上限还是该改提示词。
    finish_reason: str | None = None


class LLMProvider(Protocol):
    """最小 provider 接口：文本生成 + JSON 生成。"""

    name: str
    model: str

    def generate_text(
        self,
        *,
        system: str,
        user: str,
        max_tokens: int,
        temperature: float | None = None,
        thinking: bool | None = None,
    ) -> LLMResult:
        """生成纯文本；temperature/thinking 由 provider 决定是否支持。"""

    def generate_text_stream(
        self,
        *,
        system: str,
        user: str,
        max_tokens: int,
        on_delta: Callable[[str], None],
        temperature: float | None = None,
        thinking: bool | None = None,
        should_stop: Callable[[], bool] | None = None,
    ) -> LLMResult:
        """流式生成纯文本；每收到一段就调用 on_delta，返回汇总结果。"""

    def generate_json(
        self,
        *,
        system: str,
        user: str,
        max_tokens: int,
        task: str,
        temperature: float | None = None,
        thinking: bool | None = None,
    ) -> LLMResult:
        """生成 JSON 文本；`task` 用于 fake provider 选择固定响应。"""

    def generate_agent_decision(
        self,
        *,
        system: str,
        messages: list[dict[str, Any]],
        max_tokens: int,
        temperature: float | None = None,
        thinking: bool | None = None,
    ) -> LLMResult:
        """返回一次完整 transcript 的 Agent 决策 JSON。"""
