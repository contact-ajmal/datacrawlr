"""HuggingFace Models connector + adapter tests.

Mocks the upstream API with ``httpx.MockTransport`` and exercises the
real :class:`HuggingFaceModelsConnector` against trimmed-down /api/models
fixtures.
"""

from __future__ import annotations

import uuid
from typing import Any

import httpx

from datacrawlr.compliance.rate_limit import RateLimiter
from datacrawlr.connectors.base import ConnectorContext, RawModel
from datacrawlr.connectors.huggingface_models import HuggingFaceModelsConnector
from datacrawlr.models.enums import (
    AccessType,
    Modality,
    ModelAccessType,
    ModelSourcePlatform,
)
from datacrawlr.normalization.adapters.huggingface_models import adapt
from datacrawlr.utils.http import HttpClient

# --------------------------------------------------------------------------
# Saved fixtures (trimmed to the keys we actually consume)
# --------------------------------------------------------------------------


HF_MODELS_PAGE_1: list[dict[str, Any]] = [
    {
        "id": "meta-llama/Meta-Llama-3-70B-Instruct",
        "author": "meta-llama",
        "downloads": 1_400_000,
        "likes": 2500,
        "lastModified": "2026-04-12T10:00:00.000Z",
        "createdAt": "2024-04-18T00:00:00.000Z",
        "gated": True,
        "tags": [
            "text-generation",
            "transformers",
            "params:70B",
            "language:en",
            "license:llama3",
        ],
        "cardData": {
            "license": "llama3",
            "pipeline_tag": "text-generation",
            "library_name": "transformers",
            "language": ["en"],
            "datasets": ["meta-llama/pile-mix", "open-orca/openorca"],
        },
        "pipeline_tag": "text-generation",
    },
    {
        "id": "deepseek-ai/DeepSeek-V3",
        "author": "deepseek-ai",
        "downloads": 580_000,
        "likes": 1900,
        "lastModified": "2026-03-22T14:30:00.000Z",
        "createdAt": "2024-12-25T00:00:00.000Z",
        "gated": False,
        "tags": [
            "text-generation",
            "moe",
            "transformers",
        ],
        "cardData": {
            "license": "deepseek-license",
            "pipeline_tag": "text-generation",
            "library_name": "transformers",
            "language": ["en", "zh"],
            "datasets": ["deepseek-ai/internal-corpus"],
            "context_window": 64000,
        },
        "pipeline_tag": "text-generation",
    },
    {
        "id": "stabilityai/stable-diffusion-xl-base-1.0",
        "author": "stabilityai",
        "downloads": 250_000,
        "likes": 4200,
        "lastModified": "2026-02-01T09:00:00.000Z",
        "createdAt": "2023-07-26T00:00:00.000Z",
        "gated": False,
        "tags": ["text-to-image", "diffusers", "license:openrail++"],
        "cardData": {
            "license": "openrail++",
            "pipeline_tag": "text-to-image",
            "library_name": "diffusers",
        },
        "pipeline_tag": "text-to-image",
    },
    # Long-tail entry — should be filtered out by the connector.
    {
        "id": "randomuser/private-test",
        "author": "randomuser",
        "downloads": 2,
        "likes": 0,
        "lastModified": "2026-05-01T00:00:00.000Z",
        "tags": [],
        "cardData": {},
    },
    # Disabled — should be filtered out too.
    {
        "id": "deadrepo/old-and-dead",
        "author": "deadrepo",
        "downloads": 99_000,
        "likes": 200,
        "disabled": True,
        "lastModified": "2026-05-10T00:00:00.000Z",
        "tags": [],
        "cardData": {},
    },
]


# --------------------------------------------------------------------------
# httpx transport
# --------------------------------------------------------------------------


def _make_handler(
    pages: list[list[dict[str, Any]]],
    *,
    one_payload: dict[str, Any] | None = None,
    one_status: int = 200,
) -> httpx.MockTransport:
    state = {"page": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path.endswith("/models") or "/models?" in str(request.url):
            current = state["page"]
            if current >= len(pages):
                return httpx.Response(200, json=[])
            body = pages[current]
            headers: dict[str, str] = {}
            if current + 1 < len(pages):
                next_url = (
                    f"https://huggingface.co/api/models"
                    f"?full=true&limit=100&direction=-1&sort=lastModified"
                    f"&_page={current + 1}"
                )
                headers["link"] = f'<{next_url}>; rel="next"'
            state["page"] = (
                int(request.url.params.get("_page", current + 1))
                if "_page" in request.url.params
                else current + 1
            )
            return httpx.Response(200, json=body, headers=headers)

        if path.startswith("/api/models/"):
            if one_status != 200:
                return httpx.Response(one_status, json={"error": "missing"})
            return httpx.Response(200, json=one_payload or {})

        return httpx.Response(404, json={"error": "unknown route"})

    return httpx.MockTransport(handler)


# --------------------------------------------------------------------------
# Connector tests
# --------------------------------------------------------------------------


async def test_fetch_batch_keeps_long_tail_and_skips_only_inaccessible() -> None:
    """Every model the upstream serves goes through except the two
    states we can't read or link to: ``disabled`` and ``private``.
    Single-user uploads and small community fine-tunes are kept —
    Datacrawlr aims to index the *whole* HF catalogue."""
    transport = _make_handler([HF_MODELS_PAGE_1])
    async with HttpClient(
        base_url="https://huggingface.co/api", transport=transport
    ) as http:
        connector = HuggingFaceModelsConnector(http, RateLimiter(rps=1000))
        ctx = ConnectorContext(source_id=uuid.uuid4())
        result = await connector.fetch_batch(ctx)

    ids = [r.source_native_id for r in result.models]
    # 4 of the 5 fixture rows: the popular three plus the
    # ``randomuser/private-test`` long-tail upload that now passes
    # the filter. The ``deadrepo/old-and-dead`` row is still
    # excluded because it carries ``disabled=true``.
    assert ids == [
        "meta-llama/Meta-Llama-3-70B-Instruct",
        "deepseek-ai/DeepSeek-V3",
        "stabilityai/stable-diffusion-xl-base-1.0",
        "randomuser/private-test",
    ]
    for raw in result.models:
        assert isinstance(raw, RawModel)
        assert raw.source_platform == ModelSourcePlatform.HUGGINGFACE
        assert str(raw.source_url).startswith("https://huggingface.co/")
    # ConnectorResult.datasets stays empty — this is a model lane.
    assert result.datasets == []


async def test_fetch_one_returns_none_on_404() -> None:
    transport = _make_handler([HF_MODELS_PAGE_1], one_status=404)
    async with HttpClient(
        base_url="https://huggingface.co/api", transport=transport
    ) as http:
        connector = HuggingFaceModelsConnector(http, RateLimiter(rps=1000))
        assert await connector.fetch_one("does/not/exist") is None


# --------------------------------------------------------------------------
# Adapter tests
# --------------------------------------------------------------------------


def _raw_for(item: dict[str, Any]) -> RawModel:
    return RawModel.model_validate(
        {
            "source_native_id": item["id"],
            "source_platform": ModelSourcePlatform.HUGGINGFACE,
            "payload": item,
            "source_url": f"https://huggingface.co/{item['id']}",
        }
    )


def test_adapter_extracts_parameter_count_from_tag() -> None:
    """``params:70B`` tag → 70 billion parameters."""
    model = adapt(_raw_for(HF_MODELS_PAGE_1[0]))
    assert model.parameters == 70_000_000_000


def test_adapter_extracts_parameter_count_from_name_when_no_tag() -> None:
    """``mistralai/Mistral-7B-Instruct-v0.2`` → 7 billion via name regex."""
    payload = {
        "id": "mistralai/Mistral-7B-Instruct-v0.2",
        "downloads": 100_000,
        "likes": 500,
        "lastModified": "2026-01-01T00:00:00.000Z",
        "tags": ["transformers"],
        "cardData": {"pipeline_tag": "text-generation"},
    }
    model = adapt(_raw_for(payload))
    assert model.parameters == 7_000_000_000


def test_adapter_pulls_datasets_from_card_data() -> None:
    """``cardData.datasets`` lands in ``trained_on_dataset_slugs``."""
    model = adapt(_raw_for(HF_MODELS_PAGE_1[0]))
    assert "meta-llama/pile-mix" in model.trained_on_dataset_slugs
    assert "open-orca/openorca" in model.trained_on_dataset_slugs


def test_adapter_infers_modalities_from_pipeline_tag() -> None:
    """Spot-check several pipeline_tag → modality mappings."""
    cases = [
        ("text-generation", [Modality.TEXT], [Modality.TEXT]),
        ("image-to-text", [Modality.IMAGE], [Modality.TEXT]),
        ("text-to-image", [Modality.TEXT], [Modality.IMAGE]),
        ("automatic-speech-recognition", [Modality.AUDIO], [Modality.TEXT]),
        ("text-to-speech", [Modality.TEXT], [Modality.AUDIO]),
    ]
    for pipeline, mi, mo in cases:
        payload = {
            "id": f"vendor/test-{pipeline}",
            "downloads": 100,
            "likes": 10,
            "lastModified": "2026-01-01T00:00:00.000Z",
            "tags": [],
            "pipeline_tag": pipeline,
            "cardData": {"pipeline_tag": pipeline},
        }
        model = adapt(_raw_for(payload))
        assert model.modalities_input == [m.value for m in mi]
        assert model.modalities_output == [m.value for m in mo]


def test_adapter_gated_model_stays_open_weights_with_gated_access() -> None:
    """Llama-style gated release: weights ARE open, click-through wall sits
    in front of them. model_access stays OPEN_WEIGHTS, access_type → GATED."""
    model = adapt(_raw_for(HF_MODELS_PAGE_1[0]))  # Llama-3 70B, gated
    assert model.model_access == ModelAccessType.OPEN_WEIGHTS.value
    assert model.access_type == AccessType.GATED.value


def test_adapter_handles_moe_param_pattern() -> None:
    """Mixtral 8x22B → 176 billion (8 * 22)."""
    payload = {
        "id": "mistralai/Mixtral-8x22B-v0.1",
        "downloads": 10_000,
        "likes": 200,
        "lastModified": "2026-01-01T00:00:00.000Z",
        "tags": [],
        "cardData": {"pipeline_tag": "text-generation"},
    }
    model = adapt(_raw_for(payload))
    assert model.parameters == 176_000_000_000


def test_adapter_assigns_huggingface_source() -> None:
    """Slug + source plumbing should be deterministic."""
    model = adapt(_raw_for(HF_MODELS_PAGE_1[1]))
    assert model.slug == "hf-deepseek-ai-deepseek-v3"
    assert model.source_platform == ModelSourcePlatform.HUGGINGFACE.value
    assert str(model.source_url) == "https://huggingface.co/deepseek-ai/DeepSeek-V3"
    assert model.organization == "deepseek-ai"
    assert model.context_window == 64000


def test_adapter_records_languages() -> None:
    """``cardData.language`` lands in the languages list."""
    model = adapt(_raw_for(HF_MODELS_PAGE_1[1]))
    assert "en" in model.languages
    assert "zh" in model.languages
