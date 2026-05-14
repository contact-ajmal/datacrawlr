"""HuggingFace connector + adapter tests.

We mock the upstream API with ``httpx.MockTransport`` and exercise the
real ``HuggingFaceConnector`` against canned responses derived from the
`HF API <https://huggingface.co/docs/hub/api>`_ (trimmed to the fields
the connector + adapter actually consume).
"""

from __future__ import annotations

import uuid
from typing import Any

import httpx
import pytest

from datacrawlr.compliance.rate_limit import RateLimiter
from datacrawlr.connectors.base import ConnectorContext
from datacrawlr.connectors.huggingface import HuggingFaceConnector
from datacrawlr.models.enums import (
    AccessType,
    LicenseType,
    MLTask,
    Modality,
    SourcePlatform,
)
from datacrawlr.normalization.adapters.huggingface import adapt
from datacrawlr.utils.http import HttpClient

# The connector + adapter are async / sync respectively; pytest-asyncio
# auto-marks the async ones thanks to asyncio_mode = "auto".


# --------------------------------------------------------------------------
# Saved fixtures (trimmed to the keys we actually use)
# --------------------------------------------------------------------------

HF_BATCH_PAGE_1: list[dict[str, Any]] = [
    {
        "id": "stanfordnlp/imdb",
        "author": "stanfordnlp",
        "description": "Large Movie Review Dataset (IMDb).",
        "downloads": 250_000,
        "likes": 480,
        "lastModified": "2024-09-21T11:47:32.000Z",
        "createdAt": "2022-03-02T12:00:00.000Z",
        "tags": [
            "task_categories:text-classification",
            "language:en",
            "size_categories:10K<n<100K",
            "license:other",
        ],
        "cardData": {
            "license": "other",
            "language": ["en"],
            "task_categories": ["text-classification"],
        },
        "gated": False,
        "paperswithcode_id": "imdb",
    },
    {
        "id": "openai/whisper",
        "author": "openai",
        "description": "Whisper speech recognition dataset.",
        "downloads": 99_000,
        "likes": 1100,
        "lastModified": "2024-08-12T03:11:01.000Z",
        "createdAt": "2022-09-23T09:00:00.000Z",
        "tags": [
            "task_categories:automatic-speech-recognition",
            "language:en",
            "language:es",
            "license:apache-2.0",
        ],
        "cardData": {"license": "apache-2.0"},
        "gated": True,
    },
]

HF_BATCH_PAGE_2: list[dict[str, Any]] = [
    {
        "id": "tiny/example",
        "author": "tiny",
        "description": "A tiny example dataset.",
        "downloads": 7,
        "likes": 0,
        "lastModified": "2024-01-01T00:00:00.000Z",
        "tags": ["language:en"],
    },
]


# --------------------------------------------------------------------------
# Fixtures
# --------------------------------------------------------------------------


def _make_handler(
    pages: list[list[dict[str, Any]]],
    *,
    one_payload: dict[str, Any] | None = None,
    one_status: int = 200,
) -> httpx.MockTransport:
    """Build a transport that hands out ``pages`` in order with Link headers."""
    state = {"page": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path.endswith("/datasets") or "/datasets?" in str(request.url):
            current = state["page"]
            if current >= len(pages):
                return httpx.Response(200, json=[])
            body = pages[current]
            headers: dict[str, str] = {}
            if current + 1 < len(pages):
                # Encode the next-page index in the URL so we can route it
                # back to the right page on the follow-up request.
                next_url = (
                    f"https://huggingface.co/api/datasets"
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

        if path.startswith("/api/datasets/"):
            if one_status != 200:
                return httpx.Response(one_status, json={"error": "missing"})
            return httpx.Response(200, json=one_payload or {})

        return httpx.Response(404, json={"error": "unknown route"})

    return httpx.MockTransport(handler)


# --------------------------------------------------------------------------
# Connector tests
# --------------------------------------------------------------------------


async def test_fetch_batch_returns_raw_datasets() -> None:
    transport = _make_handler([HF_BATCH_PAGE_1, HF_BATCH_PAGE_2])

    async with HttpClient(base_url="https://huggingface.co/api", transport=transport) as http:
        connector = HuggingFaceConnector(http, RateLimiter(rps=1000))
        ctx = ConnectorContext(source_id=uuid.uuid4())

        first = await connector.fetch_batch(ctx)
        assert len(first.datasets) == 2
        ids = [r.source_native_id for r in first.datasets]
        assert ids == ["stanfordnlp/imdb", "openai/whisper"]
        for raw in first.datasets:
            assert raw.source_platform == SourcePlatform.HUGGINGFACE
            assert str(raw.source_url).startswith("https://huggingface.co/datasets/")
        assert first.has_more is True
        assert first.next_cursor is not None
        assert "_page=1" in first.next_cursor


async def test_pagination_cursor_advances() -> None:
    transport = _make_handler([HF_BATCH_PAGE_1, HF_BATCH_PAGE_2])
    async with HttpClient(base_url="https://huggingface.co/api", transport=transport) as http:
        connector = HuggingFaceConnector(http, RateLimiter(rps=1000))
        ctx = ConnectorContext(source_id=uuid.uuid4())

        first = await connector.fetch_batch(ctx)
        assert first.has_more is True

        ctx = ctx.model_copy(update={"cursor": first.next_cursor})
        second = await connector.fetch_batch(ctx)
        assert [r.source_native_id for r in second.datasets] == ["tiny/example"]
        assert second.has_more is False


async def test_fetch_one_returns_none_on_404() -> None:
    transport = _make_handler([HF_BATCH_PAGE_1], one_status=404)
    async with HttpClient(base_url="https://huggingface.co/api", transport=transport) as http:
        connector = HuggingFaceConnector(http, RateLimiter(rps=1000))
        result = await connector.fetch_one("does/not/exist")
        assert result is None


async def test_fetch_one_returns_raw_for_real_repo() -> None:
    payload = HF_BATCH_PAGE_1[0]
    transport = _make_handler([HF_BATCH_PAGE_1], one_payload=payload)
    async with HttpClient(base_url="https://huggingface.co/api", transport=transport) as http:
        connector = HuggingFaceConnector(http, RateLimiter(rps=1000))
        result = await connector.fetch_one(payload["id"])
        assert result is not None
        assert result.source_native_id == payload["id"]


# --------------------------------------------------------------------------
# Adapter tests
# --------------------------------------------------------------------------


def _raw_for(item: dict[str, Any]) -> Any:
    from datacrawlr.connectors.base import RawDataset

    return RawDataset.model_validate(
        {
            "source_native_id": item["id"],
            "source_platform": SourcePlatform.HUGGINGFACE,
            "payload": item,
            "source_url": f"https://huggingface.co/datasets/{item['id']}",
        }
    )


def test_adapter_produces_dataset_with_required_fields() -> None:
    raw = _raw_for(HF_BATCH_PAGE_1[0])
    dataset = adapt(raw)

    assert dataset.slug == "hf-stanfordnlp-imdb"
    assert dataset.name == "stanfordnlp/imdb"
    assert dataset.organization == "stanfordnlp"
    assert dataset.source_platform == SourcePlatform.HUGGINGFACE.value
    assert dataset.modality == Modality.TEXT
    assert MLTask.CLASSIFICATION in dataset.ml_task
    assert "en" in dataset.language
    assert dataset.access_type == AccessType.PUBLIC.value
    assert dataset.api_available is True
    assert dataset.benchmark_available is True
    assert dataset.popularity_score > 0
    assert dataset.downloads_count == 250_000


def test_adapter_handles_gated_and_apache_license() -> None:
    raw = _raw_for(HF_BATCH_PAGE_1[1])
    dataset = adapt(raw)
    assert dataset.access_type == AccessType.GATED.value
    # normalize_license canonicalises the SPDX-ish identifier.
    assert dataset.license == "Apache-2.0"
    assert dataset.license_type == LicenseType.PERMISSIVE.value
    assert dataset.modality == Modality.AUDIO
    assert MLTask.ASR in dataset.ml_task
    assert {"en", "es"} <= set(dataset.language)


def test_adapter_handles_minimal_payload() -> None:
    raw = _raw_for(HF_BATCH_PAGE_2[0])
    dataset = adapt(raw)
    # No task tags → modality falls back to OTHER, ml_task list is empty.
    assert dataset.modality == Modality.OTHER.value
    assert dataset.ml_task == []
    assert dataset.access_type == AccessType.PUBLIC.value
    assert dataset.popularity_score == pytest.approx(
        # log10(7+1) * 18 ≈ 16.25
        16.25,
        rel=0.05,
    )
