"""LLM client abstraction + provider implementations.

Public surface:

    LLMClient            ABC every backend implements
    NoOpClient           deterministic stub for tests / no-API-key dev
    AnthropicClient      thin wrapper over ``anthropic.AsyncAnthropic``
    OpenAIClient         thin wrapper over ``openai.AsyncOpenAI``
    get_llm()            factory honouring :class:`Settings`

After each :meth:`complete` call, ``last_usage`` holds the
``(input_tokens, output_tokens)`` reported by the provider, so callers
can feed it to :class:`BudgetTracker` without changing the function
signature the spec calls for.

The provider SDKs are imported lazily inside the matching client's
constructor so users running with ``LLM_PROVIDER=none`` (the default)
never pay the cost of importing them — and the wider test suite stays
runnable without API keys.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any, ClassVar

from datacrawlr.settings import get_settings
from datacrawlr.utils.logger import get_logger

log = get_logger(__name__)


class LLMClient(ABC):
    """Single-method LLM client + last-call usage telemetry."""

    #: Model identifier this client routes to. Set in ``__init__``.
    model: str = "unknown"

    def __init__(self) -> None:
        self._last_usage: tuple[int, int] = (0, 0)

    @abstractmethod
    async def complete(
        self,
        system: str,
        user: str,
        *,
        max_tokens: int = 500,
    ) -> str:
        """Return the assistant message text. Set ``last_usage`` as a side effect."""

    @property
    def last_usage(self) -> tuple[int, int]:
        """``(input_tokens, output_tokens)`` for the most recent ``complete``."""
        return self._last_usage


# --------------------------------------------------------------------------
# NoOp — never makes a network call. Default when LLM_PROVIDER=none.
# --------------------------------------------------------------------------


class NoOpClient(LLMClient):
    """Deterministic placeholder client. Returns a stable template so
    downstream code paths (parser, persistence, telemetry) all
    exercise without needing an API key."""

    PROVIDER_NAME: ClassVar[str] = "none"

    def __init__(self, model: str = "noop") -> None:
        super().__init__()
        self.model = model

    async def complete(
        self,
        system: str,
        user: str,
        *,
        max_tokens: int = 500,
    ) -> str:
        del system, max_tokens  # unused — kept for ABC compatibility
        return (
            "SUMMARY:\n"
            "Placeholder summary — set LLM_PROVIDER and an API key in "
            ".env.local to generate real AI summaries.\n\n"
            "INSIGHTS:\n"
            "- Configure LLM_PROVIDER=anthropic or openai\n"
            "- Set the matching API key\n"
            "- Re-run `datacrawlr generate-summaries`"
        )


# --------------------------------------------------------------------------
# Anthropic
# --------------------------------------------------------------------------


class AnthropicClient(LLMClient):
    """Wraps :class:`anthropic.AsyncAnthropic`."""

    PROVIDER_NAME: ClassVar[str] = "anthropic"

    def __init__(self, model: str, api_key: str) -> None:
        super().__init__()
        if not api_key:
            raise ValueError("ANTHROPIC_API_KEY is required for AnthropicClient")
        # Lazy import — keeps the test suite + NoOp path off the SDK.
        from anthropic import AsyncAnthropic

        self._client = AsyncAnthropic(api_key=api_key)
        self.model = model

    async def complete(
        self,
        system: str,
        user: str,
        *,
        max_tokens: int = 500,
    ) -> str:
        response = await self._client.messages.create(
            model=self.model,
            max_tokens=max_tokens,
            system=system,
            messages=[{"role": "user", "content": user}],
        )
        text = _extract_anthropic_text(response)
        usage = getattr(response, "usage", None)
        if usage is not None:
            self._last_usage = (
                int(getattr(usage, "input_tokens", 0) or 0),
                int(getattr(usage, "output_tokens", 0) or 0),
            )
        return text


def _extract_anthropic_text(response: Any) -> str:
    """Pull the first text block out of an Anthropic Messages response."""
    blocks = getattr(response, "content", None) or []
    for block in blocks:
        block_text = getattr(block, "text", None)
        if block_text:
            return str(block_text)
    return ""


# --------------------------------------------------------------------------
# OpenAI
# --------------------------------------------------------------------------


class OpenAIClient(LLMClient):
    """Wraps :class:`openai.AsyncOpenAI`."""

    PROVIDER_NAME: ClassVar[str] = "openai"

    def __init__(self, model: str, api_key: str) -> None:
        super().__init__()
        if not api_key:
            raise ValueError("OPENAI_API_KEY is required for OpenAIClient")
        from openai import AsyncOpenAI

        self._client = AsyncOpenAI(api_key=api_key)
        self.model = model

    async def complete(
        self,
        system: str,
        user: str,
        *,
        max_tokens: int = 500,
    ) -> str:
        response = await self._client.chat.completions.create(
            model=self.model,
            max_tokens=max_tokens,
            messages=[
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
        )
        choice = response.choices[0] if response.choices else None
        text = (choice.message.content if choice and choice.message else "") or ""
        usage = getattr(response, "usage", None)
        if usage is not None:
            self._last_usage = (
                int(getattr(usage, "prompt_tokens", 0) or 0),
                int(getattr(usage, "completion_tokens", 0) or 0),
            )
        return text


# --------------------------------------------------------------------------
# Factory
# --------------------------------------------------------------------------


def get_llm() -> LLMClient:
    """Build an LLM client from runtime settings.

    Provider resolution:
        - ``none`` → :class:`NoOpClient`
        - ``anthropic`` → :class:`AnthropicClient` (requires ``ANTHROPIC_API_KEY``)
        - ``openai`` → :class:`OpenAIClient` (requires ``OPENAI_API_KEY``)
        - ``local`` → falls back to :class:`NoOpClient` with a warning;
          reserved for a future self-hosted endpoint.
    """
    settings = get_settings()
    provider = settings.llm_provider
    model = settings.llm_model

    if provider == "none":
        return NoOpClient(model=model)
    if provider == "anthropic":
        return AnthropicClient(model=model, api_key=settings.anthropic_api_key)
    if provider == "openai":
        return OpenAIClient(model=model, api_key=settings.openai_api_key)
    if provider == "local":
        log.warning("llm_local_not_implemented", falling_back_to="noop")
        return NoOpClient(model=model)
    # Unreachable thanks to the Literal in settings, but defensive.
    log.warning("llm_unknown_provider", provider=provider)
    return NoOpClient(model=model)


__all__ = [
    "AnthropicClient",
    "LLMClient",
    "NoOpClient",
    "OpenAIClient",
    "get_llm",
]
