"""OpenRouter client + LLMBudget tests.

Lives under ``tests/enrichment`` alongside the other AI-summary tests
so the shared fixtures (``make_dataset``) are visible without extra
conftest plumbing.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import AsyncMock, patch

import pytest

from datacrawlr.enrichment.llm_client import (
    OPENROUTER_AUTO_FREE_MODEL,
    OPENROUTER_AUTO_MODEL,
    OpenRouterClient,
)
from datacrawlr.enrichment.rate_budget import LLMBudget

# --------------------------------------------------------------------------
# OpenRouterClient
# --------------------------------------------------------------------------


def _stub_response(content: str, *, prompt_tokens: int = 50, completion_tokens: int = 25) -> Any:
    """Mimic the shape of an ``openai.AsyncOpenAI`` chat completion response."""

    class _Msg:
        def __init__(self, text: str) -> None:
            self.content = text

    class _Choice:
        def __init__(self, text: str) -> None:
            self.message = _Msg(text)

    class _Usage:
        def __init__(self, p: int, c: int) -> None:
            self.prompt_tokens = p
            self.completion_tokens = c

    class _Resp:
        def __init__(self, text: str, p: int, c: int) -> None:
            self.choices = [_Choice(text)]
            self.usage = _Usage(p, c)

    return _Resp(content, prompt_tokens, completion_tokens)


async def test_openrouter_requires_api_key() -> None:
    with pytest.raises(ValueError, match="OPENROUTER_API_KEY"):
        OpenRouterClient(
            api_key="",
            model="openrouter/auto",
            base_url="https://openrouter.ai/api/v1",
            app_name="Datacrawlr",
            app_url="https://datacrawlr.com",
        )


async def test_openrouter_sends_attribution_headers_and_records_usage() -> None:
    """The SDK is constructed with ``HTTP-Referer`` + ``X-Title`` headers
    so usage shows up correctly on OpenRouter's side; ``last_usage``
    captures the token counts the response reports."""
    captured: dict[str, Any] = {}

    class _FakeOpenAI:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            captured["init_kwargs"] = kwargs
            self.chat = _FakeChat()

    class _FakeChat:
        def __init__(self) -> None:
            self.completions = _FakeCompletions()

    class _FakeCompletions:
        async def create(self, **kwargs: Any) -> Any:
            captured["create_kwargs"] = kwargs
            return _stub_response("SUMMARY:\nok\n\nINSIGHTS:\n- one")

    with patch("openai.AsyncOpenAI", _FakeOpenAI):
        client = OpenRouterClient(
            api_key="sk-or-v1-test",
            model="deepseek/deepseek-r1:free",
            base_url="https://openrouter.ai/api/v1",
            app_name="Datacrawlr-Test",
            app_url="https://example.com/test",
        )
        text = await client.complete("sys", "user", max_tokens=100)

    assert "SUMMARY" in text
    # Headers wired into the OpenAI SDK constructor.
    init_kwargs = captured["init_kwargs"]
    assert init_kwargs["default_headers"]["HTTP-Referer"] == "https://example.com/test"
    assert init_kwargs["default_headers"]["X-Title"] == "Datacrawlr-Test"
    assert init_kwargs["base_url"] == "https://openrouter.ai/api/v1"
    # Completion call used the configured model + temperature.
    create_kwargs = captured["create_kwargs"]
    assert create_kwargs["model"] == "deepseek/deepseek-r1:free"
    assert create_kwargs["temperature"] == 0.3
    assert create_kwargs["max_tokens"] == 100
    # Usage tracking.
    assert client.last_usage == (50, 25)


async def test_openrouter_404_falls_back_to_auto() -> None:
    """A 404 on the pinned model triggers a single retry against
    ``openrouter/auto``. The fallback model id is logged."""

    class _Status404(Exception):
        status_code = 404

    call_log: list[str] = []

    class _FakeOpenAI:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            self.chat = _FakeChat()

    class _FakeChat:
        def __init__(self) -> None:
            self.completions = _FakeCompletions()

    class _FakeCompletions:
        async def create(self, **kwargs: Any) -> Any:
            call_log.append(kwargs["model"])
            if kwargs["model"] != OPENROUTER_AUTO_MODEL:
                raise _Status404("model not found")
            return _stub_response("SUMMARY:\nrescued\n\nINSIGHTS:\n- worked")

    with patch("openai.AsyncOpenAI", _FakeOpenAI):
        client = OpenRouterClient(
            api_key="sk-or-v1-test",
            model="some/rotated-out:free",
            base_url="https://openrouter.ai/api/v1",
            app_name="Datacrawlr",
            app_url="https://datacrawlr.com",
        )
        text = await client.complete("sys", "user", max_tokens=10)

    assert "rescued" in text
    assert call_log == ["some/rotated-out:free", OPENROUTER_AUTO_MODEL]


async def test_openrouter_non_404_error_propagates() -> None:
    """Other errors (rate limit, server error) aren't masked by the
    auto-fallback."""

    class _Status429(Exception):
        status_code = 429

    class _FakeOpenAI:
        def __init__(self, *_: Any, **__: Any) -> None:
            self.chat = _FakeChat()

    class _FakeChat:
        def __init__(self) -> None:
            self.completions = _FakeCompletions()

    class _FakeCompletions:
        async def create(self, **_: Any) -> Any:
            raise _Status429("too many requests")

    with patch("openai.AsyncOpenAI", _FakeOpenAI):
        client = OpenRouterClient(
            api_key="sk-or-v1-test",
            model="deepseek/deepseek-r1:free",
            base_url="https://openrouter.ai/api/v1",
            app_name="Datacrawlr",
            app_url="https://datacrawlr.com",
        )
        with pytest.raises(_Status429):
            await client.complete("sys", "user")


async def test_openrouter_health_check_validates_ok_response() -> None:
    class _FakeOpenAI:
        def __init__(self, *_: Any, **__: Any) -> None:
            self.chat = _FakeChat()

    class _FakeChat:
        def __init__(self) -> None:
            self.completions = _FakeCompletions()

    class _FakeCompletions:
        async def create(self, **_: Any) -> Any:
            return _stub_response("OK", prompt_tokens=2, completion_tokens=1)

    with patch("openai.AsyncOpenAI", _FakeOpenAI):
        client = OpenRouterClient(
            api_key="sk-or-v1-test",
            model="openrouter/auto",
            base_url="https://openrouter.ai/api/v1",
            app_name="Datacrawlr",
            app_url="https://datacrawlr.com",
        )
        assert await client.health_check() is True


async def test_openrouter_health_check_returns_false_on_error() -> None:
    class _FakeOpenAI:
        def __init__(self, *_: Any, **__: Any) -> None:
            self.chat = _FakeChat()

    class _FakeChat:
        def __init__(self) -> None:
            self.completions = _FakeCompletions()

    class _FakeCompletions:
        async def create(self, **_: Any) -> Any:
            raise RuntimeError("network down")

    with patch("openai.AsyncOpenAI", _FakeOpenAI):
        client = OpenRouterClient(
            api_key="sk-or-v1-test",
            model="openrouter/auto",
            base_url="https://openrouter.ai/api/v1",
            app_name="Datacrawlr",
            app_url="https://datacrawlr.com",
        )
        assert await client.health_check() is False


# --------------------------------------------------------------------------
# Free-only auto routing
# --------------------------------------------------------------------------


async def test_openrouter_auto_free_sends_fallback_chain() -> None:
    """``LLM_MODEL=openrouter/auto:free`` routes via the ``models``
    fallback chain — the primary is the first id, the rest go via
    OpenRouter's ``extra_body['models']`` so it can walk to a live
    one when the primary is rate-limited."""
    captured: dict[str, Any] = {}

    class _FakeOpenAI:
        def __init__(self, *_: Any, **__: Any) -> None:
            self.chat = _FakeChat()

    class _FakeChat:
        def __init__(self) -> None:
            self.completions = _FakeCompletions()

    class _FakeCompletions:
        async def create(self, **kwargs: Any) -> Any:
            captured["kwargs"] = kwargs
            resp = _stub_response("SUMMARY:\nfree\n\nINSIGHTS:\n- ok")
            resp.model = "deepseek/deepseek-chat-v3.1:free"
            return resp

    chain = [
        "deepseek/deepseek-chat-v3.1:free",
        "meta-llama/llama-3.3-70b-instruct:free",
        "qwen/qwen3-235b-a22b:free",
    ]

    with patch("openai.AsyncOpenAI", _FakeOpenAI):
        client = OpenRouterClient(
            api_key="sk-or-v1-test",
            model=OPENROUTER_AUTO_FREE_MODEL,
            base_url="https://openrouter.ai/api/v1",
            app_name="Datacrawlr",
            app_url="https://datacrawlr.com",
            free_fallback_models=chain,
        )
        text = await client.complete("sys", "user", max_tokens=42)

    assert "free" in text
    kwargs = captured["kwargs"]
    assert kwargs["model"] == chain[0]
    assert kwargs["extra_body"] == {"models": chain[1:]}
    # ``resolved_model`` should reflect the model OpenRouter reported.
    assert client.resolved_model == "deepseek/deepseek-chat-v3.1:free"


async def test_openrouter_auto_free_does_not_fall_back_to_paid_auto() -> None:
    """Even on a 404, free-only mode must not retry against
    ``openrouter/auto`` — that endpoint can route to paid models and
    the user picked free-only precisely to avoid surprise charges."""

    class _Status404(Exception):
        status_code = 404

    class _FakeOpenAI:
        def __init__(self, *_: Any, **__: Any) -> None:
            self.chat = _FakeChat()

    class _FakeChat:
        def __init__(self) -> None:
            self.completions = _FakeCompletions()

    class _FakeCompletions:
        async def create(self, **_: Any) -> Any:
            raise _Status404("all gone")

    with patch("openai.AsyncOpenAI", _FakeOpenAI):
        client = OpenRouterClient(
            api_key="sk-or-v1-test",
            model=OPENROUTER_AUTO_FREE_MODEL,
            base_url="https://openrouter.ai/api/v1",
            app_name="Datacrawlr",
            app_url="https://datacrawlr.com",
            free_fallback_models=["deepseek/deepseek-chat-v3.1:free"],
        )
        with pytest.raises(_Status404):
            await client.complete("sys", "user")


async def test_openrouter_auto_free_requires_chain() -> None:
    """An empty chain in auto-free mode is a config error — better to
    raise than silently degrade to a paid endpoint."""

    class _NoopOpenAI:
        def __init__(self, *_: Any, **__: Any) -> None:
            pass

    with patch("openai.AsyncOpenAI", _NoopOpenAI):
        client = OpenRouterClient(
            api_key="sk-or-v1-test",
            model=OPENROUTER_AUTO_FREE_MODEL,
            base_url="https://openrouter.ai/api/v1",
            app_name="Datacrawlr",
            app_url="https://datacrawlr.com",
            free_fallback_models=[],
        )
        with pytest.raises(RuntimeError, match="OPENROUTER_FREE_FALLBACK_MODELS"):
            await client.complete("sys", "user")


# --------------------------------------------------------------------------
# LLMBudget
# --------------------------------------------------------------------------


class _StubRedis:
    """Captures pipeline calls and serves canned counter values."""

    def __init__(
        self,
        *,
        minute_seq: list[int] | None = None,
        day_seq: list[int] | None = None,
    ) -> None:
        self._minute = minute_seq or [1]
        self._day = day_seq or [1]
        self._idx = 0
        self.pipeline_calls: list[Any] = []

    def pipeline(self) -> _StubPipeline:
        return _StubPipeline(self)

    async def get(self, key: str) -> str | None:
        # ``status()`` only uses get(), so we just return a fixed value.
        if "minute" in key:
            return str(self._minute[-1])
        return str(self._day[-1])


class _StubPipeline:
    def __init__(self, parent: _StubRedis) -> None:
        self._parent = parent
        self._ops: list[Any] = []

    async def __aenter__(self) -> _StubPipeline:
        return self

    async def __aexit__(self, *_: Any) -> None:
        return None

    def incr(self, key: str) -> None:
        self._ops.append(("incr", key))

    def expire(self, key: str, ttl: int) -> None:
        self._ops.append(("expire", key, ttl))

    async def execute(self) -> list[Any]:
        # Reflect the canned counter sequence one step at a time so
        # successive calls in one test see incrementing values.
        parent = self._parent
        idx = parent._idx
        parent._idx += 1
        minute = parent._minute[min(idx, len(parent._minute) - 1)]
        day = parent._day[min(idx, len(parent._day) - 1)]
        parent.pipeline_calls.append(self._ops)
        return [minute, True, day, True]


async def test_budget_allows_under_limits() -> None:
    redis = _StubRedis(minute_seq=[1, 2, 3], day_seq=[1, 2, 3])
    budget = LLMBudget(redis_client=redis, per_minute=18, per_day=180)
    for _ in range(3):
        assert await budget.try_acquire() is True


async def test_budget_denies_when_minute_exceeded() -> None:
    redis = _StubRedis(minute_seq=[19], day_seq=[1])
    budget = LLMBudget(redis_client=redis, per_minute=18, per_day=180)
    assert await budget.try_acquire() is False


async def test_budget_denies_when_day_exceeded() -> None:
    redis = _StubRedis(minute_seq=[1], day_seq=[201])
    budget = LLMBudget(redis_client=redis, per_minute=18, per_day=180)
    assert await budget.try_acquire() is False


async def test_budget_fails_open_on_redis_error() -> None:
    """A Redis blip lets the call through — the upstream rate limit
    is the hard backstop."""

    class _ExplodingRedis:
        def pipeline(self) -> Any:
            raise RuntimeError("redis down")

        async def get(self, key: str) -> None:
            return None

    budget = LLMBudget(redis_client=_ExplodingRedis(), per_minute=1, per_day=1)
    assert await budget.try_acquire() is True


async def test_budget_status_shape() -> None:
    redis = _StubRedis(minute_seq=[5], day_seq=[42])
    budget = LLMBudget(redis_client=redis, per_minute=18, per_day=180)
    snap = await budget.status()
    assert snap.per_minute_used == 5
    assert snap.per_minute_remaining == 13
    assert snap.per_day_used == 42
    assert snap.per_day_remaining == 138
    # Reset times point to future wall-clock boundaries.
    from datetime import UTC, datetime

    now = datetime.now(UTC)
    assert snap.minute_resets_at > now
    assert snap.day_resets_at > now


_ = AsyncMock  # explicit import for symmetry with adjacent tests
