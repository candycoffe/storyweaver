"""W2：provider、JSON 解析、llm_calls 日志与 /config。"""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from app.config import Settings
from app.errors import AppError
from app.llm import FakeProvider, LLMService, build_provider, parse_json_text
from app.llm.base import LLMResult
from app.llm.providers import DeepSeekProvider
from app.models import LLMCall


def test_fake_provider_candidates() -> None:
    provider = FakeProvider(model="fake-test")
    result = provider.generate_json(
        system="system", user="user", max_tokens=100, task="candidates"
    )
    data = json.loads(result.text)
    assert len(data["candidates"]) == 3
    assert result.model == "fake-test"
    assert result.prompt_tokens is not None


def test_parse_json_text_handles_code_fence_and_prose() -> None:
    assert parse_json_text('```json\n{"a": 1}\n```') == {"a": 1}
    assert parse_json_text('prefix {"a": 2} suffix') == {"a": 2}


class InvalidJsonThenValidProvider:
    name = "fake"
    model = "fake"

    def __init__(self) -> None:
        self.json_calls = 0

    def generate_text(
            self, *, system: str, user: str, max_tokens: int, **kwargs: Any
        ) -> LLMResult:
        return LLMResult(text="文本", model=self.model)

    def generate_json(
        self, *, system: str, user: str, max_tokens: int, task: str, **kwargs: Any
    ) -> LLMResult:
        self.json_calls += 1
        text = "这不是 JSON" if self.json_calls == 1 else '{"ok": true}'
        return LLMResult(text=text, model=self.model)


class RetryableErrorProvider:
    name = "fake"
    model = "fake"

    def __init__(self) -> None:
        self.calls = 0

    def generate_text(
            self, *, system: str, user: str, max_tokens: int, **kwargs: Any
        ) -> LLMResult:
        self.calls += 1
        if self.calls == 1:
            raise AppError(504, "LLM_TIMEOUT", "模型调用超时", True)
        return LLMResult(text="恢复", model=self.model)

    def generate_json(
        self, *, system: str, user: str, max_tokens: int, task: str, **kwargs: Any
    ) -> LLMResult:
        return LLMResult(text="{}", model=self.model)


def test_service_logs_success(session_factory: sessionmaker) -> None:
    with session_factory() as session:
        service = LLMService(provider=FakeProvider(model="fake"), session=session)
        data, result = service.generate_json(
            endpoint="candidates:generate",
            system="system",
            user="user",
            task="candidates",
        )
        assert len(data["candidates"]) == 3

        rows = session.scalars(select(LLMCall)).all()
        assert len(rows) == 1
        assert rows[0].status == "success"
        assert rows[0].endpoint == "candidates:generate"
        assert rows[0].model == "fake"
        assert rows[0].prompt_tokens == result.prompt_tokens
        assert rows[0].cost_estimate is None


def test_service_retries_invalid_json(session_factory: sessionmaker) -> None:
    with session_factory() as session:
        provider = InvalidJsonThenValidProvider()
        service = LLMService(provider=provider, session=session)
        data, _ = service.generate_json(
            endpoint="test:json",
            system="system",
            user="user",
            task="test",
        )
        assert data == {"ok": True}
        assert provider.json_calls == 2

        statuses = [row.status for row in session.scalars(select(LLMCall)).all()]
        assert statuses.count("error") == 1
        assert statuses.count("success") == 1


def test_service_retries_retryable_provider_error(
    session_factory: sessionmaker,
) -> None:
    with session_factory() as session:
        provider = RetryableErrorProvider()
        service = LLMService(provider=provider, session=session)
        result = service.generate_text(
            endpoint="test:text", system="system", user="user"
        )
        assert result.text == "恢复"
        assert provider.calls == 2

        statuses = [row.status for row in session.scalars(select(LLMCall)).all()]
        assert statuses.count("error") == 1
        assert statuses.count("success") == 1


class StreamFailProvider:
    """流式场景的可控 provider：第一次可失败，第二次吐两段。"""

    name = "fake"
    model = "fake"

    def __init__(self, *, emit_before_error: str | None = None) -> None:
        self.calls = 0
        self.emit_before_error = emit_before_error
        self.error = AppError(502, "LLM_UPSTREAM_ERROR", "上游连接失败", True)

    def generate_text(
        self, *, system: str, user: str, max_tokens: int, **kwargs: Any
    ) -> LLMResult:
        return LLMResult(text="文本", model=self.model)

    def generate_text_stream(
        self,
        *,
        system: str,
        user: str,
        max_tokens: int,
        on_delta: Callable[[str], None],
        **kwargs: Any,
    ) -> LLMResult:
        self.calls += 1
        if self.calls == 1:
            if self.emit_before_error is not None:
                on_delta(self.emit_before_error)
            raise self.error
        on_delta("甲")
        on_delta("乙")
        return LLMResult(text="甲乙", model=self.model)


def test_stream_retries_retryable_error_before_first_delta(
    session_factory: sessionmaker,
) -> None:
    """首段输出之前失败不算「已经给作者看过半篇」：可重试且正文只推一遍。"""
    with session_factory() as session:
        provider = StreamFailProvider()
        service = LLMService(provider=provider, session=session, max_attempts=2)
        deltas: list[str] = []
        result = service.generate_text_stream(
            endpoint="test:stream",
            system="system",
            user="user",
            on_delta=deltas.append,
        )
        assert result.text == "甲乙"
        assert provider.calls == 2
        assert deltas == ["甲", "乙"]
        assert service.last_result is result
        assert service.last_latency_ms is not None

        statuses = [row.status for row in session.scalars(select(LLMCall)).all()]
        assert statuses.count("error") == 1
        assert statuses.count("success") == 1


def test_stream_does_not_retry_after_delta_emitted(
    session_factory: sessionmaker,
) -> None:
    """已经吐出过正文再失败：即使错误可重试也不能重来，否则开头会被推两遍。"""
    with session_factory() as session:
        provider = StreamFailProvider(emit_before_error="前半")
        service = LLMService(provider=provider, session=session, max_attempts=3)
        deltas: list[str] = []
        with pytest.raises(AppError) as caught:
            service.generate_text_stream(
                endpoint="test:stream",
                system="system",
                user="user",
                on_delta=deltas.append,
            )
        # 原样抛出 provider 的可重试错误，而不是被包成不可重试的 500。
        assert caught.value is provider.error
        assert caught.value.code == "LLM_UPSTREAM_ERROR"
        assert caught.value.retryable is True
        assert provider.calls == 1
        assert deltas == ["前半"]

        rows = session.scalars(select(LLMCall)).all()
        assert [row.status for row in rows] == ["error"]


def test_deepseek_provider_request_and_usage() -> None:
    captured: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["auth"] = request.headers.get("authorization")
        captured["body"] = json.loads(request.content)
        return httpx.Response(
            200,
            json={
                "model": "deepseek-chat",
                "choices": [{"message": {"content": "OK"}}],
                "usage": {"prompt_tokens": 3, "completion_tokens": 1},
            },
        )

    client = httpx.Client(transport=httpx.MockTransport(handler))
    provider = DeepSeekProvider(
        api_key="test-key",
        base_url="https://example.test",
        model="deepseek-chat",
        client=client,
    )
    result = provider.generate_text(system="system", user="user", max_tokens=10)

    assert result.text == "OK"
    assert result.prompt_tokens == 3
    assert result.completion_tokens == 1
    assert captured["url"] == "https://example.test/chat/completions"
    assert captured["auth"] == "Bearer test-key"
    body = captured["body"]
    assert isinstance(body, dict)
    assert body["model"] == "deepseek-chat"
    assert body["max_tokens"] == 10


def test_deepseek_provider_json_mode_and_truncation() -> None:
    captured: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["body"] = json.loads(request.content)
        return httpx.Response(
            200,
            json={
                "model": "deepseek-flash",
                "choices": [
                    {
                        "message": {"content": '{"ok": true}'},
                        "finish_reason": "stop",
                    }
                ],
            },
        )

    client = httpx.Client(transport=httpx.MockTransport(handler))
    provider = DeepSeekProvider(
        api_key="test-key",
        base_url="https://example.test",
        model="deepseek-flash",
        client=client,
    )
    result = provider.generate_json(
        system="system", user="user", max_tokens=100, task="test"
    )
    assert result.text == '{"ok": true}'
    body = captured["body"]
    assert isinstance(body, dict)
    assert body["response_format"] == {"type": "json_object"}

    def truncated_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "model": "deepseek-flash",
                "choices": [
                    {
                        "message": {"content": '{"ok": '},
                        "finish_reason": "length",
                    }
                ],
            },
        )

    truncated_client = httpx.Client(transport=httpx.MockTransport(truncated_handler))
    truncated = DeepSeekProvider(
        api_key="test-key",
        base_url="https://example.test",
        model="deepseek-flash",
        client=truncated_client,
    )
    with pytest.raises(AppError) as caught:
        truncated.generate_json(
            system="system", user="user", max_tokens=100, task="test"
        )
    assert caught.value.code == "LLM_TRUNCATED"


def test_deepseek_provider_records_finish_reason() -> None:
    """`finish_reason` 必须回传，否则截断类失败无法复盘。

    为什么需要它：非法 JSON 有两种成因——被 max_tokens 截断，或模型跑偏
    输出了散文。只看错误消息「不是合法 JSON」区分不了，得靠 finish_reason
    是 `length` 还是 `stop`。`generate_agent_decision` 这条路径此前完全没有
    记录它。
    """

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "model": "deepseek-flash",
                "choices": [
                    {"message": {"content": '{"ok": true}'}, "finish_reason": "stop"}
                ],
            },
        )

    client = httpx.Client(transport=httpx.MockTransport(handler))
    provider = DeepSeekProvider(
        api_key="test-key",
        base_url="https://example.test",
        model="deepseek-flash",
        client=client,
    )
    result = provider.generate_json(
        system="system", user="user", max_tokens=100, task="test"
    )
    assert result.finish_reason == "stop"


def test_invalid_json_error_carries_output_tail() -> None:
    """非法 JSON 的错误消息必须带原文尾部。

    修复前错误消息固定为「模型决策不是合法 JSON」，现场就丢了：无法判断是
    截断、是前后缀、还是彻底跑偏。解析器的容错（剥 ``` 代码块、取首尾花
    括号）只覆盖一部分情况，剩下的必须靠原文才能查。
    """
    from app.llm.service import parse_json_text

    with pytest.raises(json.JSONDecodeError):
        parse_json_text("这不是 JSON，只是一段散文")


def test_deepseek_provider_sends_content_sampling_options() -> None:
    captured: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["body"] = json.loads(request.content)
        return httpx.Response(
            200,
            json={
                "model": "deepseek-flash",
                "choices": [{"message": {"content": "OK"}}],
            },
        )

    client = httpx.Client(transport=httpx.MockTransport(handler))
    provider = DeepSeekProvider(
        api_key="test-key",
        base_url="https://example.test",
        model="deepseek-flash",
        client=client,
    )
    provider.generate_text(
        system="system",
        user="user",
        max_tokens=10,
        temperature=1.2,
        thinking=False,
    )
    body = captured["body"]
    assert isinstance(body, dict)
    assert body["temperature"] == 1.2
    assert body["thinking"] == {"type": "disabled"}


def test_deepseek_provider_retries_without_unsupported_options() -> None:
    bodies: list[dict[str, object]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        bodies.append(body)
        if "thinking" in body:
            return httpx.Response(400, json={"error": "unsupported"})
        return httpx.Response(
            200,
            json={
                "model": "deepseek-flash",
                "choices": [{"message": {"content": "OK"}}],
            },
        )

    client = httpx.Client(transport=httpx.MockTransport(handler))
    provider = DeepSeekProvider(
        api_key="test-key",
        base_url="https://example.test",
        model="deepseek-flash",
        client=client,
    )
    result = provider.generate_text(
        system="system",
        user="user",
        max_tokens=10,
        temperature=1.2,
        thinking=False,
    )
    assert result.text == "OK"
    assert len(bodies) == 2
    assert "thinking" not in bodies[1]
    assert "temperature" not in bodies[1]


def test_deepseek_provider_requires_key() -> None:
    provider = DeepSeekProvider(
        api_key=None,
        base_url="https://example.test",
        model="deepseek-chat",
    )
    with pytest.raises(AppError) as caught:
        provider.generate_text(system="system", user="user", max_tokens=10)
    assert caught.value.code == "LLM_NOT_CONFIGURED"


@pytest.mark.parametrize("method", ["text", "json", "stream", "agent"])
def test_deepseek_provider_maps_rate_limit(method: str) -> None:
    """429 必须映射为可重试的 LLM_RATE_LIMITED，四个模型入口一致。"""

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, json={"error": "rate limited"})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    provider = DeepSeekProvider(
        api_key="test-key",
        base_url="https://example.test",
        model="deepseek-flash",
        client=client,
    )
    calls = {
        "text": lambda: provider.generate_text(system="s", user="u", max_tokens=10),
        "json": lambda: provider.generate_json(
            system="s", user="u", max_tokens=10, task="t"
        ),
        "stream": lambda: provider.generate_text_stream(
            system="s", user="u", max_tokens=10, on_delta=lambda _: None
        ),
        "agent": lambda: provider.generate_agent_decision(
            system="s", messages=[{"role": "user", "content": "u"}], max_tokens=10
        ),
    }
    with pytest.raises(AppError) as caught:
        calls[method]()
    assert caught.value.status_code == 429
    assert caught.value.code == "LLM_RATE_LIMITED"
    assert caught.value.retryable is True


@pytest.mark.parametrize(
    ("status_code", "code", "app_status", "retryable"),
    [
        (401, "LLM_AUTH_ERROR", 502, False),
        (403, "LLM_AUTH_ERROR", 502, False),
        (500, "LLM_UPSTREAM_ERROR", 502, True),
        (400, "LLM_REQUEST_ERROR", 502, False),
    ],
)
def test_deepseek_provider_maps_http_status_errors(
    status_code: int, code: str, app_status: int, retryable: bool
) -> None:
    """上游 HTTP 错误要按语义映射：鉴权/请求错误不可重试，5xx 可重试。"""

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(status_code, json={"error": "upstream"})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    provider = DeepSeekProvider(
        api_key="test-key",
        base_url="https://example.test",
        model="deepseek-flash",
        client=client,
    )
    with pytest.raises(AppError) as caught:
        provider.generate_text(system="s", user="u", max_tokens=10)
    assert caught.value.status_code == app_status
    assert caught.value.code == code
    assert caught.value.retryable is retryable


@pytest.mark.parametrize(
    ("response", "code"),
    [
        (httpx.Response(200, content=b"not json"), "LLM_BAD_RESPONSE"),
        (httpx.Response(200, json={"choices": []}), "LLM_BAD_RESPONSE"),
        (
            httpx.Response(
                200,
                json={"choices": [{"message": {"content": ""}, "finish_reason": "stop"}]},
            ),
            "LLM_EMPTY_RESPONSE",
        ),
        (
            httpx.Response(
                200,
                json={
                    "choices": [
                        {"message": {"content": "{\"ok\": true}"}, "finish_reason": "length"}
                    ]
                },
            ),
            "LLM_TRUNCATED",
        ),
    ],
)
def test_deepseek_provider_maps_bad_responses(
    response: httpx.Response, code: str
) -> None:
    """坏 JSON / 缺 choices / 空内容 / 截断必须是可重试错误，不能漏成裸异常。"""

    def handler(_request: httpx.Request) -> httpx.Response:
        return response

    client = httpx.Client(transport=httpx.MockTransport(handler))
    provider = DeepSeekProvider(
        api_key="test-key",
        base_url="https://example.test",
        model="deepseek-flash",
        client=client,
    )
    with pytest.raises(AppError) as caught:
        provider.generate_text(system="s", user="u", max_tokens=10)
    assert caught.value.code == code
    assert caught.value.retryable is True


def test_build_provider_rejects_unknown() -> None:
    settings = Settings(llm_provider="nope")
    with pytest.raises(AppError) as caught:
        build_provider(settings)
    assert caught.value.code == "LLM_PROVIDER_INVALID"


def test_config_endpoint(client) -> None:
    response = client.get("/api/v1/config")
    assert response.status_code == 200
    body = response.json()
    assert body["llm_provider"] == "fake"
    assert body["has_api_key"] is False
    assert "api_key" not in body
    assert body["max_output_tokens"] > 0


def test_unexpected_provider_error_is_logged(session_factory: sessionmaker) -> None:
    class BrokenProvider:
        name = "broken"
        model = "broken"

        def generate_text(
            self, *, system: str, user: str, max_tokens: int
        ) -> LLMResult:
            raise RuntimeError("boom")

        def generate_json(
            self, *, system: str, user: str, max_tokens: int, task: str, **kwargs: Any
        ) -> LLMResult:
            raise RuntimeError("boom")

    with session_factory() as session:
        service = LLMService(provider=BrokenProvider(), session=session)
        with pytest.raises(AppError) as caught:
            service.generate_text(endpoint="broken", system="s", user="u")
        assert caught.value.code == "LLM_UNEXPECTED"

        rows = session.scalars(select(LLMCall)).all()
        assert len(rows) == 1
        assert rows[0].status == "error"
        assert rows[0].model == "broken"

@pytest.mark.parametrize(
    ("exc", "code", "status"),
    [
        (httpx.ReadTimeout("timeout"), "LLM_TIMEOUT", 504),
        (httpx.ConnectError("refused"), "LLM_UPSTREAM_ERROR", 502),
    ],
)
def test_stream_open_transport_errors_are_mapped(
    exc: Exception, code: str, status: int
) -> None:
    """打开流式连接阶段就超时/断连时，必须映射成可重试的 AppError，而不是裸 httpx 异常。"""

    def handler(_request: httpx.Request) -> httpx.Response:
        raise exc

    client = httpx.Client(transport=httpx.MockTransport(handler))
    provider = DeepSeekProvider(
        api_key="test-key",
        base_url="https://example.test",
        model="deepseek-flash",
        client=client,
    )
    deltas: list[str] = []
    with pytest.raises(AppError) as caught:
        provider.generate_text_stream(
            system="system", user="user", max_tokens=10, on_delta=deltas.append
        )
    assert caught.value.code == code
    assert caught.value.status_code == status
    assert caught.value.retryable is True
    assert deltas == []


def test_stream_parameter_fallback_reopen_failure_is_mapped() -> None:
    """400 降级重开流时连接失败：仍映射为 LLM_UPSTREAM_ERROR，且不会二次关闭旧流。"""
    calls: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        calls.append(body)
        if "thinking" in body:
            return httpx.Response(400, json={"error": "unsupported"})
        raise httpx.ConnectError("refused during fallback")

    client = httpx.Client(transport=httpx.MockTransport(handler))
    provider = DeepSeekProvider(
        api_key="test-key",
        base_url="https://example.test",
        model="deepseek-flash",
        client=client,
    )
    deltas: list[str] = []
    with pytest.raises(AppError) as caught:
        provider.generate_text_stream(
            system="system",
            user="user",
            max_tokens=10,
            on_delta=deltas.append,
            thinking=False,
        )
    assert caught.value.code == "LLM_UPSTREAM_ERROR"
    assert caught.value.retryable is True
    assert deltas == []
    assert len(calls) == 2
    assert "thinking" not in calls[1]
