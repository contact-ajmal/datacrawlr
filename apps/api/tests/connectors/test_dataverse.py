"""Harvard Dataverse connector + adapter tests."""

from __future__ import annotations

import uuid
from typing import Any

import httpx
import pytest

from datacrawlr.compliance.rate_limit import RateLimiter
from datacrawlr.connectors.base import ConnectorContext, RawDataset
from datacrawlr.connectors.dataverse import (
    INSTANCE_NAME_KEY,
    DataverseConnector,
)
from datacrawlr.models.enums import (
    AccessType,
    LicenseType,
    Modality,
    SourcePlatform,
)
from datacrawlr.normalization.adapters.dataverse import adapt
from datacrawlr.utils.http import HttpClient

# --------------------------------------------------------------------------
# Fixtures
# --------------------------------------------------------------------------


def _item(
    *,
    global_id: str = "doi:10.7910/DVN/ABC123",
    name: str = "Replication data for: A Paper",
    description: str = "<p>Description with <em>HTML</em>.</p>",
    subjects: list[str] | None = None,
    keywords: list[str] | None = None,
    producers: list[Any] | None = None,
    publisher: str = "Harvard Dataverse",
    file_count: int = 3,
    published_at: str = "2024-09-01T00:00:00Z",
    updated_at: str = "2026-04-12T10:00:00Z",
) -> dict[str, Any]:
    return {
        "name": name,
        "type": "dataset",
        "url": f"https://doi.org/{global_id.removeprefix('doi:')}",
        "global_id": global_id,
        "description": description,
        "published_at": published_at,
        "publisher": publisher,
        "citation": f"{publisher}, {name}",
        "subjects": subjects if subjects is not None else ["Social Sciences", "Economics"],
        "keywords": keywords if keywords is not None else ["trade", "policy"],
        "producers": producers if producers is not None else ["Researcher A", "Researcher B"],
        "fileCount": file_count,
        "createdAt": "2024-08-15T00:00:00Z",
        "updatedAt": updated_at,
        "majorVersion": 1,
        "minorVersion": 2,
    }


def _search_response(items: list[dict[str, Any]], total: int | None = None) -> dict[str, Any]:
    return {
        "status": "OK",
        "data": {
            "q": "*",
            "total_count": total if total is not None else len(items),
            "start": 0,
            "items": items,
        },
    }


# --------------------------------------------------------------------------
# Construction
# --------------------------------------------------------------------------


async def test_connector_requires_base_url() -> None:
    transport = httpx.MockTransport(
        lambda _: httpx.Response(200, json={"status": "OK", "data": {"items": []}})
    )
    async with HttpClient(
        base_url="https://dataverse.harvard.edu", transport=transport
    ) as http:
        with pytest.raises(ValueError, match="base_url"):
            DataverseConnector(http, RateLimiter(rps=1000), source_config={})


async def test_connector_derives_instance_from_base_url() -> None:
    transport = httpx.MockTransport(
        lambda _: httpx.Response(200, json={"status": "OK", "data": {"items": []}})
    )
    async with HttpClient(
        base_url="https://dataverse.harvard.edu", transport=transport
    ) as http:
        connector = DataverseConnector(
            http,
            RateLimiter(rps=1000),
            source_config={"base_url": "https://dataverse.harvard.edu"},
        )
    assert connector.instance_name == "dataverse-harvard-edu"


# --------------------------------------------------------------------------
# fetch_batch
# --------------------------------------------------------------------------


def _make_search_handler(
    pages: dict[int, list[dict[str, Any]]],
    total: int,
) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        assert "/api/search" in str(request.url)
        start = int(request.url.params.get("start", "0"))
        return httpx.Response(200, json=_search_response(pages.get(start, []), total=total))

    return httpx.MockTransport(handler)


async def test_fetch_batch_paginates_with_start() -> None:
    transport = _make_search_handler(
        {0: [_item(global_id="doi:10.7910/DVN/A1"), _item(global_id="doi:10.7910/DVN/A2")]},
        total=5,
    )
    async with HttpClient(
        base_url="https://dataverse.harvard.edu", transport=transport
    ) as http:
        connector = DataverseConnector(
            http,
            RateLimiter(rps=1000),
            source_config={
                "base_url": "https://dataverse.harvard.edu",
                "instance_name": "harvard",
            },
        )
        ctx = ConnectorContext(source_id=uuid.uuid4())
        result = await connector.fetch_batch(ctx, batch_size=2)

    assert len(result.datasets) == 2
    assert result.has_more is True
    assert result.next_cursor == "2"
    # Instance is threaded for slug namespacing.
    assert result.datasets[0].payload[INSTANCE_NAME_KEY] == "harvard"
    assert {r.source_native_id for r in result.datasets} == {
        "doi:10.7910/DVN/A1",
        "doi:10.7910/DVN/A2",
    }


async def test_fetch_batch_stops_at_total() -> None:
    transport = _make_search_handler(
        {0: [_item(global_id="doi:10.7910/DVN/ONLY")]},
        total=1,
    )
    async with HttpClient(
        base_url="https://dataverse.harvard.edu", transport=transport
    ) as http:
        connector = DataverseConnector(
            http,
            RateLimiter(rps=1000),
            source_config={
                "base_url": "https://dataverse.harvard.edu",
                "instance_name": "harvard",
            },
        )
        ctx = ConnectorContext(source_id=uuid.uuid4())
        result = await connector.fetch_batch(ctx, batch_size=2)
    assert result.has_more is False
    assert result.next_cursor is None


async def test_fetch_batch_handles_failure_envelope() -> None:
    """``status != OK`` from Dataverse → empty batch + log, never raise."""

    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"status": "ERROR", "message": "rate limited"})

    transport = httpx.MockTransport(handler)
    async with HttpClient(
        base_url="https://dataverse.harvard.edu", transport=transport
    ) as http:
        connector = DataverseConnector(
            http,
            RateLimiter(rps=1000),
            source_config={
                "base_url": "https://dataverse.harvard.edu",
                "instance_name": "harvard",
            },
        )
        ctx = ConnectorContext(source_id=uuid.uuid4())
        result = await connector.fetch_batch(ctx, batch_size=2)
    assert result.datasets == []
    assert result.has_more is False


async def test_fetch_one_404() -> None:
    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(404, json={"status": "ERROR", "message": "not found"})

    transport = httpx.MockTransport(handler)
    async with HttpClient(
        base_url="https://dataverse.harvard.edu", transport=transport
    ) as http:
        connector = DataverseConnector(
            http,
            RateLimiter(rps=1000),
            source_config={
                "base_url": "https://dataverse.harvard.edu",
                "instance_name": "harvard",
            },
        )
        assert await connector.fetch_one("doi:10.7910/DVN/MISSING") is None


# --------------------------------------------------------------------------
# Adapter tests
# --------------------------------------------------------------------------


def _raw_for(item: dict[str, Any], instance: str = "harvard") -> RawDataset:
    item = dict(item)
    item[INSTANCE_NAME_KEY] = instance
    return RawDataset.model_validate(
        {
            "source_native_id": item["global_id"],
            "source_platform": SourcePlatform.DATAVERSE,
            "payload": item,
            "source_url": item.get("url"),
        }
    )


def test_adapter_slug_namespaces_by_instance() -> None:
    harvard = adapt(_raw_for(_item(global_id="doi:10.7910/DVN/ABC123"), instance="harvard"))
    other = adapt(_raw_for(_item(global_id="doi:10.7910/DVN/ABC123"), instance="other"))
    # Different instances produce different slugs even for the same DOI.
    assert harvard.slug != other.slug
    assert harvard.slug.startswith("dataverse-harvard-")


def test_adapter_extracts_doi_from_global_id() -> None:
    dataset = adapt(_raw_for(_item()))
    assert dataset.doi == "10.7910/DVN/ABC123"


def test_adapter_strips_html_from_description() -> None:
    dataset = adapt(_raw_for(_item(description="<p>plain <b>text</b></p>")))
    long_desc = dataset.long_description or ""
    assert "<" not in long_desc
    assert "plain text" in long_desc


def test_adapter_maps_subjects_to_domain_and_keywords_to_tags() -> None:
    dataset = adapt(_raw_for(_item()))
    assert dataset.domain == ["Social Sciences", "Economics"]
    assert dataset.tags == ["trade", "policy"]


def test_adapter_producers_become_creators() -> None:
    dataset = adapt(_raw_for(_item()))
    assert {c.name for c in dataset.creators} == {"Researcher A", "Researcher B"}


def test_adapter_modality_defaults_to_other_in_search_payload() -> None:
    """Search payload has no per-file info → modality defaults to OTHER.
    A later detail-fetch pass would upgrade this."""
    dataset = adapt(_raw_for(_item()))
    assert dataset.modality == Modality.OTHER.value
    assert dataset.num_files == 3


def test_adapter_version_combines_major_and_minor() -> None:
    dataset = adapt(_raw_for(_item()))
    assert dataset.version == "1.2"


def test_adapter_access_type_is_public() -> None:
    dataset = adapt(_raw_for(_item()))
    assert dataset.access_type == AccessType.PUBLIC.value


def test_adapter_handles_no_license() -> None:
    """The search row carries no license; the canonical layer flags it as
    ``UNKNOWN`` rather than ``None`` so the frontend has a stable bucket."""
    dataset = adapt(_raw_for(_item()))
    assert dataset.license is None
    assert dataset.license_type == LicenseType.UNKNOWN.value
