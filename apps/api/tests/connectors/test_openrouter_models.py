"""OpenRouter Models connector + adapter tests.

Mocks the upstream /api/v1/models endpoint with a trimmed-down catalog
sample. Covers:

    * Single-call full-catalog fetch (no pagination).
    * fetch_one filters the catalog response to one id.
    * Adapter parses vendor/model id + the ``:free`` suffix.
    * Per-token pricing strings are converted to per-million USD floats.
    * Architecture modality string parses both arrow + array shapes.
"""

from __future__ import annotations

import uuid
from typing import Any

import httpx

from datacrawlr.compliance.rate_limit import RateLimiter
from datacrawlr.connectors.base import ConnectorContext, RawModel
from datacrawlr.connectors.openrouter_models import OpenRouterModelsConnector
from datacrawlr.models.enums import (
    AccessType,
    LicenseType,
    Modality,
    ModelAccessType,
    ModelSourcePlatform,
)
from datacrawlr.normalization.adapters.openrouter_models import adapt
from datacrawlr.utils.http import HttpClient

OPENROUTER_CATALOG: dict[str, list[dict[str, Any]]] = {
    "data": [
        {
            "id": "anthropic/claude-opus-4.7",
            "name": "Anthropic: Claude Opus 4.7",
            "description": "Anthropic's most capable frontier model.",
            "context_length": 200_000,
            "pricing": {
                "prompt": "0.000015",
                "completion": "0.000075",
                "image": "0.024",
                "request": "0",
            },
            "top_provider": {
                "context_length": 200_000,
                "max_completion_tokens": 32_000,
            },
            "architecture": {
                "modality": "text+image->text",
                "tokenizer": "Claude",
                "instruct_type": "claude",
            },
            "supported_parameters": [
                "tools",
                "tool_choice",
                "stop",
                "max_tokens",
            ],
        },
        {
            "id": "meta-llama/llama-3.3-70b-instruct:free",
            "name": "Meta: Llama 3.3 70B Instruct (free)",
            "description": "Free-tier hosting of Llama 3.3 70B Instruct.",
            "context_length": 128_000,
            "pricing": {
                "prompt": "0",
                "completion": "0",
                "image": "0",
                "request": "0",
            },
            "top_provider": {
                "context_length": 128_000,
                "max_completion_tokens": 8_192,
            },
            "architecture": {
                "modality": "text->text",
                "tokenizer": "Llama3",
                "instruct_type": "llama3",
            },
            "supported_parameters": ["stop", "max_tokens"],
        },
        {
            "id": "openai/gpt-4o-mini",
            "name": "OpenAI: GPT-4o mini",
            "description": "Compact GPT-4o variant.",
            "context_length": 128_000,
            "pricing": {
                "prompt": "0.00000015",
                "completion": "0.0000006",
                "image": "0.000217",
                "request": "0",
            },
            "top_provider": {
                "context_length": 128_000,
                "max_completion_tokens": 16_384,
            },
            "architecture": {
                "modality": "text+image->text",
                "tokenizer": "GPT",
                "instruct_type": "chatgpt",
            },
            "supported_parameters": ["tools", "tool_choice", "stop"],
        },
        {
            "id": "deepseek/deepseek-r1:free",
            "name": "DeepSeek: R1 (free)",
            "description": "Reasoning-focused DeepSeek R1 on the free tier.",
            "context_length": 64_000,
            "pricing": {
                "prompt": "0",
                "completion": "0",
                "image": "0",
                "request": "0",
            },
            "top_provider": {
                "context_length": 64_000,
                "max_completion_tokens": 16_000,
            },
            "architecture": {
                "input_modalities": ["text"],
                "output_modalities": ["text"],
            },
            "supported_parameters": [],
        },
    ]
}


def _handler() -> httpx.MockTransport:
    def handle(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/models"):
            return httpx.Response(200, json=OPENROUTER_CATALOG)
        return httpx.Response(404, json={"error": "unknown route"})

    return httpx.MockTransport(handle)


# --------------------------------------------------------------------------
# Connector tests
# --------------------------------------------------------------------------


async def test_fetch_batch_returns_full_catalog_in_one_call() -> None:
    async with HttpClient(
        base_url="https://openrouter.ai/api/v1", transport=_handler()
    ) as http:
        connector = OpenRouterModelsConnector(http, RateLimiter(rps=1000))
        ctx = ConnectorContext(source_id=uuid.uuid4())
        result = await connector.fetch_batch(ctx)
    assert result.has_more is False
    assert result.next_cursor is None
    assert [r.source_native_id for r in result.models] == [
        item["id"] for item in OPENROUTER_CATALOG["data"]
    ]
    for raw in result.models:
        assert raw.source_platform == ModelSourcePlatform.OPENROUTER


async def test_fetch_one_filters_the_catalog_response() -> None:
    async with HttpClient(
        base_url="https://openrouter.ai/api/v1", transport=_handler()
    ) as http:
        connector = OpenRouterModelsConnector(http, RateLimiter(rps=1000))
        raw = await connector.fetch_one("openai/gpt-4o-mini")
    assert raw is not None
    assert raw.source_native_id == "openai/gpt-4o-mini"
    assert isinstance(raw, RawModel)


async def test_fetch_one_returns_none_when_missing() -> None:
    async with HttpClient(
        base_url="https://openrouter.ai/api/v1", transport=_handler()
    ) as http:
        connector = OpenRouterModelsConnector(http, RateLimiter(rps=1000))
        assert await connector.fetch_one("does/not/exist") is None


# --------------------------------------------------------------------------
# Adapter tests
# --------------------------------------------------------------------------


def _raw(item: dict[str, Any]) -> RawModel:
    return RawModel.model_validate(
        {
            "source_native_id": item["id"],
            "source_platform": ModelSourcePlatform.OPENROUTER,
            "payload": item,
            "source_url": f"https://openrouter.ai/{item['id']}",
        }
    )


def test_adapter_parses_vendor_and_strips_prefix_from_name() -> None:
    """``anthropic/claude-opus-4.7`` → org=anthropic, name="Claude Opus 4.7"."""
    model = adapt(_raw(OPENROUTER_CATALOG["data"][0]))
    assert model.organization == "anthropic"
    assert model.name == "Claude Opus 4.7"
    assert model.slug == "or-anthropic-claude-opus-4.7"
    assert model.model_family == "claude"


def test_adapter_strips_free_suffix_and_marks_free_tier() -> None:
    """``:free`` suffix → free_tier_available=True, pricing zeroed."""
    raw_llama = OPENROUTER_CATALOG["data"][1]
    model = adapt(_raw(raw_llama))
    assert model.free_tier_available is True
    assert model.organization == "meta-llama"
    # Source-native id keeps the :free suffix so we can fetch_one it back.
    assert model.source_native_id == "meta-llama/llama-3.3-70b-instruct:free"
    # Slug ALSO keeps the :free in normalized form so the paid + free
    # rails of the same upstream model get distinct canonical rows.
    assert model.slug == "or-meta-llama-llama-3.3-70b-instruct-free"
    assert model.pricing is not None
    assert model.pricing.input_per_million_usd == 0.0
    assert model.pricing.output_per_million_usd == 0.0


def test_adapter_converts_per_token_prices_to_per_million_usd() -> None:
    """``"0.000015"`` per token → $15/Mtok."""
    model = adapt(_raw(OPENROUTER_CATALOG["data"][0]))
    assert model.pricing is not None
    assert model.pricing.input_per_million_usd == 15.0
    assert model.pricing.output_per_million_usd == 75.0

    gpt4o_mini = adapt(_raw(OPENROUTER_CATALOG["data"][2]))
    assert gpt4o_mini.pricing is not None
    assert gpt4o_mini.pricing.input_per_million_usd == 0.15
    assert gpt4o_mini.pricing.output_per_million_usd == 0.6


def test_adapter_parses_architecture_modality_arrow() -> None:
    """``text+image->text`` → input=[TEXT, IMAGE], output=[TEXT]."""
    model = adapt(_raw(OPENROUTER_CATALOG["data"][0]))
    assert model.modalities_input == [Modality.TEXT.value, Modality.IMAGE.value]
    assert model.modalities_output == [Modality.TEXT.value]


def test_adapter_parses_architecture_modality_arrays() -> None:
    """``input_modalities=[...]`` takes precedence over the arrow string."""
    model = adapt(_raw(OPENROUTER_CATALOG["data"][3]))  # deepseek r1
    assert model.modalities_input == [Modality.TEXT.value]
    assert model.modalities_output == [Modality.TEXT.value]


def test_adapter_records_context_and_max_tokens() -> None:
    model = adapt(_raw(OPENROUTER_CATALOG["data"][0]))
    assert model.context_window == 200_000
    assert model.max_output_tokens == 32_000


def test_adapter_applies_vendor_license_defaults() -> None:
    """anthropic models pick up the editorial license intelligence row."""
    model = adapt(_raw(OPENROUTER_CATALOG["data"][0]))
    assert model.license is not None and "Anthropic" in model.license
    assert model.license_type == LicenseType.PROPRIETARY.value
    assert model.license_intelligence is not None
    assert model.license_intelligence.commercial_use is True


def test_adapter_picks_model_access_based_on_vendor() -> None:
    """Closed-weight vendors → COMMERCIAL_API; open-weight → OPEN_WEIGHTS."""
    closed = adapt(_raw(OPENROUTER_CATALOG["data"][0]))  # anthropic
    open_w = adapt(_raw(OPENROUTER_CATALOG["data"][1]))  # meta-llama
    assert closed.model_access == ModelAccessType.COMMERCIAL_API.value
    assert open_w.model_access == ModelAccessType.OPEN_WEIGHTS.value
    # Access type on the metadata surface stays PUBLIC for both —
    # OpenRouter metadata is always public.
    assert closed.access_type == AccessType.PUBLIC.value
    assert open_w.access_type == AccessType.PUBLIC.value


def test_adapter_sets_huggingface_repo_for_open_weight_vendors() -> None:
    """meta-llama / deepseek get a synthetic HF repo so dedup can collapse
    OpenRouter rows with the HF mirror."""
    open_weight = adapt(_raw(OPENROUTER_CATALOG["data"][1]))
    assert open_weight.huggingface_repo == "meta-llama/llama-3.3-70b-instruct"

    # OpenRouter publishes deepseek/* but HF mirrors live under
    # deepseek-ai/*; the adapter's vendor-prefix map translates so
    # dedup against the HF row can land.
    deepseek = adapt(_raw(OPENROUTER_CATALOG["data"][3]))
    assert deepseek.huggingface_repo == "deepseek-ai/deepseek-r1"


def test_adapter_skips_huggingface_repo_for_closed_vendors() -> None:
    """anthropic / openai stay HuggingFace-repo None."""
    anthropic_m = adapt(_raw(OPENROUTER_CATALOG["data"][0]))
    openai_m = adapt(_raw(OPENROUTER_CATALOG["data"][2]))
    assert anthropic_m.huggingface_repo is None
    assert openai_m.huggingface_repo is None
