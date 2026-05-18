"""Figshare connector + adapter tests."""

from __future__ import annotations

import uuid
from typing import Any

import httpx

from datacrawlr.compliance.rate_limit import RateLimiter
from datacrawlr.connectors.base import ConnectorContext, RawDataset
from datacrawlr.connectors.figshare import FigshareConnector
from datacrawlr.models.enums import (
    AccessType,
    LicenseType,
    Modality,
    SourcePlatform,
)
from datacrawlr.normalization.adapters.figshare import adapt
from datacrawlr.utils.http import HttpClient

# --------------------------------------------------------------------------
# Fixtures
# --------------------------------------------------------------------------


def _stub(article_id: int) -> dict[str, Any]:
    """The thin shape Figshare returns from /v2/articles."""
    return {
        "id": article_id,
        "title": f"Stub {article_id}",
        "url": f"https://api.figshare.com/v2/articles/{article_id}",
        "url_public_html": f"https://figshare.com/articles/dataset/_/{article_id}",
    }


def _detail(
    article_id: int = 12345,
    *,
    title: str = "Dataset of whale acoustic recordings",
    description: str = (
        "<p>A <strong>marine biology</strong> dataset with annotations.</p>"
    ),
    authors: list[dict[str, Any]] | None = None,
    license_name: str = "cc-by-4.0",
    tags: list[str] | None = None,
    keywords: list[str] | None = None,
    categories: list[dict[str, Any]] | None = None,
    files: list[dict[str, Any]] | None = None,
    doi: str = "10.6084/m9.figshare.12345.v1",
    is_confidential: bool = False,
    is_embargoed: bool = False,
) -> dict[str, Any]:
    return {
        "id": article_id,
        "title": title,
        "description": description,
        "authors": authors
        if authors is not None
        else [
            {"full_name": "Jane Doe", "orcid_id": "0000-0001-2345-6789"},
            {"full_name": "John Smith", "orcid_id": ""},
        ],
        "license": {"name": license_name, "url": f"https://example.test/{license_name}"},
        "tags": tags if tags is not None else ["whales", "marine"],
        "keywords": keywords if keywords is not None else ["bioacoustics"],
        "categories": categories
        if categories is not None
        else [{"title": "Marine biology"}, {"title": "Acoustics"}],
        "files": files
        if files is not None
        else [
            {
                "id": 1,
                "name": "calls.wav",
                "size": 1024,
                "mimetype": "audio/wav",
                "download_url": "https://ndownloader.figshare.com/files/1",
            },
            {
                "id": 2,
                "name": "metadata.csv",
                "size": 512,
                "mimetype": "text/csv",
                "download_url": "https://ndownloader.figshare.com/files/2",
            },
        ],
        "doi": doi,
        "url": f"https://api.figshare.com/v2/articles/{article_id}",
        "url_public_html": f"https://figshare.com/articles/dataset/_/{article_id}",
        "created_date": "2024-06-01T10:00:00Z",
        "modified_date": "2026-05-01T11:00:00Z",
        "published_date": "2024-06-15T00:00:00Z",
        "version": 1,
        "is_confidential": is_confidential,
        "is_embargoed": is_embargoed,
        "size": 1536,
    }


# --------------------------------------------------------------------------
# Connector tests
# --------------------------------------------------------------------------


def _make_handler(
    pages: dict[int, list[dict[str, Any]]],
    details: dict[int, dict[str, Any]],
) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "/v2/articles?" in url:
            page = int(request.url.params.get("page", "1"))
            return httpx.Response(200, json=pages.get(page, []))
        # detail
        if "/v2/articles/" in url:
            article_id = int(url.rsplit("/", 1)[-1])
            if article_id in details:
                return httpx.Response(200, json=details[article_id])
            return httpx.Response(404, json={"error": "missing"})
        return httpx.Response(404, json={"error": "unknown"})

    return httpx.MockTransport(handler)


async def test_fetch_batch_hydrates_each_stub() -> None:
    transport = _make_handler(
        pages={1: [_stub(101), _stub(102)]},
        details={101: _detail(101), 102: _detail(102)},
    )
    async with HttpClient(base_url="https://api.figshare.com/v2", transport=transport) as http:
        connector = FigshareConnector(http, RateLimiter(rps=1000))
        ctx = ConnectorContext(source_id=uuid.uuid4())
        result = await connector.fetch_batch(ctx, batch_size=2)

    assert len(result.datasets) == 2
    for raw in result.datasets:
        assert raw.source_platform == SourcePlatform.FIGSHARE
        # The detail (not the stub) is what lands in the raw payload —
        # the stub only carries 4 keys, detail carries ~15.
        assert "authors" in raw.payload
        assert "license" in raw.payload


async def test_fetch_batch_skips_missing_details() -> None:
    """A detail 404 shouldn't tank the whole batch."""
    transport = _make_handler(
        pages={1: [_stub(101), _stub(999)]},  # 999 returns 404
        details={101: _detail(101)},
    )
    async with HttpClient(base_url="https://api.figshare.com/v2", transport=transport) as http:
        connector = FigshareConnector(http, RateLimiter(rps=1000))
        ctx = ConnectorContext(source_id=uuid.uuid4())
        result = await connector.fetch_batch(ctx, batch_size=10)

    assert {r.source_native_id for r in result.datasets} == {"101"}


async def test_pagination_advances_cursor() -> None:
    transport = _make_handler(
        pages={1: [_stub(i) for i in range(1, 3)]},
        details={i: _detail(i) for i in range(1, 3)},
    )
    async with HttpClient(base_url="https://api.figshare.com/v2", transport=transport) as http:
        connector = FigshareConnector(http, RateLimiter(rps=1000))
        ctx = ConnectorContext(source_id=uuid.uuid4())
        result = await connector.fetch_batch(ctx, batch_size=2)
    assert result.has_more is True
    assert result.next_cursor == "2"


async def test_fetch_one_404() -> None:
    transport = _make_handler(pages={}, details={})
    async with HttpClient(base_url="https://api.figshare.com/v2", transport=transport) as http:
        connector = FigshareConnector(http, RateLimiter(rps=1000))
        assert await connector.fetch_one("99999") is None


# --------------------------------------------------------------------------
# Adapter tests
# --------------------------------------------------------------------------


def _raw_for(detail: dict[str, Any]) -> RawDataset:
    return RawDataset.model_validate(
        {
            "source_native_id": str(detail["id"]),
            "source_platform": SourcePlatform.FIGSHARE,
            "payload": detail,
            "source_url": detail.get("url_public_html"),
        }
    )


def test_adapter_strips_html_from_description() -> None:
    dataset = adapt(_raw_for(_detail()))
    long_desc = dataset.long_description or ""
    assert "<" not in long_desc
    assert "marine biology" in long_desc


def test_adapter_slug_format() -> None:
    dataset = adapt(_raw_for(_detail(12345)))
    assert dataset.slug == "figshare-12345"


def test_adapter_basic_field_mapping() -> None:
    dataset = adapt(_raw_for(_detail()))
    assert dataset.source_platform == SourcePlatform.FIGSHARE.value
    assert dataset.doi == "10.6084/m9.figshare.12345.v1"
    assert {c.name for c in dataset.creators} == {"Jane Doe", "John Smith"}
    assert any(c.orcid for c in dataset.creators)
    # Tags + keywords merge without duplication.
    assert set(dataset.tags) == {"whales", "marine", "bioacoustics"}
    assert dataset.domain == ["Marine biology", "Acoustics"]
    assert dataset.license_type == LicenseType.PERMISSIVE.value
    assert dataset.size_bytes == 1024 + 512
    assert dataset.num_files == 2


def test_adapter_modality_multimodal_mix() -> None:
    dataset = adapt(_raw_for(_detail()))
    # Audio + tabular CSV → multimodal.
    assert dataset.modality == Modality.MULTIMODAL.value


def test_adapter_modality_image_only() -> None:
    files = [
        {"name": "a.jpg", "size": 1, "mimetype": "image/jpeg", "download_url": "https://x/1"},
        {"name": "b.png", "size": 1, "mimetype": "image/png", "download_url": "https://x/2"},
    ]
    dataset = adapt(_raw_for(_detail(files=files)))
    assert dataset.modality == Modality.IMAGE.value


def test_adapter_access_restricted_when_embargoed() -> None:
    dataset = adapt(_raw_for(_detail(is_embargoed=True)))
    assert dataset.access_type == AccessType.RESTRICTED.value


def test_adapter_handles_missing_license() -> None:
    """An empty license block degrades to ``license_type=UNKNOWN`` (the
    canonical "we couldn't tell" bucket), not a hard ``None``."""
    detail = _detail()
    detail["license"] = {}
    dataset = adapt(_raw_for(detail))
    assert dataset.license is None
    assert dataset.license_type == LicenseType.UNKNOWN.value
