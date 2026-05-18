"""CKAN connector + adapter tests.

We exercise:

    * Construction guard — missing base_url raises ValueError.
    * Pagination via ``start`` offset; ``has_more`` flips off when
      ``start + page >= count``.
    * Portal name is threaded through to the adapter so two portals
      generate distinct slugs for identical package names.
    * Adapter: tags / groups / resources / license / modality inference,
      organization extraction, freshness from metadata_modified.
"""

from __future__ import annotations

import uuid
from typing import Any

import httpx
import pytest

from datacrawlr.compliance.rate_limit import RateLimiter
from datacrawlr.connectors.base import ConnectorContext, RawDataset
from datacrawlr.connectors.ckan import PORTAL_NAME_KEY, CKANConnector
from datacrawlr.models.enums import (
    AccessType,
    LicenseType,
    Modality,
    SourcePlatform,
)
from datacrawlr.normalization.adapters.ckan import adapt
from datacrawlr.utils.http import HttpClient

# --------------------------------------------------------------------------
# Fixtures
# --------------------------------------------------------------------------


def _package(
    *,
    name: str = "traffic-stats",
    title: str = "Traffic Stats",
    notes: str = "Long form **markdown** description of the dataset.",
    tags: list[Any] | None = None,
    groups: list[Any] | None = None,
    resources: list[dict[str, Any]] | None = None,
    license_id: str = "cc-by-4.0",
    organization: dict[str, Any] | str | None = None,
    metadata_created: str = "2024-01-02T03:04:05Z",
    metadata_modified: str = "2026-04-10T11:00:00Z",
    private: bool = False,
    extras: list[dict[str, str]] | None = None,
) -> dict[str, Any]:
    return {
        "name": name,
        "id": f"id-{name}",
        "title": title,
        "notes": notes,
        "tags": tags
        if tags is not None
        else [{"name": "transport"}, {"name": "city"}],
        "groups": groups
        if groups is not None
        else [{"title": "Transportation"}, {"title": "Urban"}],
        "resources": (
            resources
            if resources is not None
            else [
                {"format": "CSV", "url": "https://example.test/a.csv", "size": 100},
                {"format": "JSON", "url": "https://example.test/a.json", "size": 50},
            ]
        ),
        "license_id": license_id,
        "license_title": license_id.upper(),
        "organization": (
            organization
            if organization is not None
            else {"title": "City Open Data Office", "name": "city-open-data"}
        ),
        "metadata_created": metadata_created,
        "metadata_modified": metadata_modified,
        "private": private,
        "author": "Jane Doe",
        "maintainer": "Ops Team",
        "version": "2",
        "extras": extras
        if extras is not None
        else [
            {"key": "update_frequency", "value": "monthly"},
            {"key": "spatial", "value": "US"},
        ],
    }


def _search_response(packages: list[dict[str, Any]], total: int | None = None) -> dict[str, Any]:
    return {
        "success": True,
        "result": {
            "results": packages,
            "count": total if total is not None else len(packages),
        },
    }


# --------------------------------------------------------------------------
# Construction
# --------------------------------------------------------------------------


async def test_connector_requires_base_url() -> None:
    transport = httpx.MockTransport(
        lambda _: httpx.Response(200, json={"success": True, "result": {"results": []}})
    )
    async with HttpClient(base_url="https://catalog.data.gov", transport=transport) as http:
        with pytest.raises(ValueError, match="base_url"):
            CKANConnector(http, RateLimiter(rps=1000), source_config={})


async def test_connector_derives_portal_name_from_base_url() -> None:
    transport = httpx.MockTransport(
        lambda _: httpx.Response(200, json={"success": True, "result": {"results": []}})
    )
    async with HttpClient(base_url="https://catalog.data.gov", transport=transport) as http:
        connector = CKANConnector(
            http,
            RateLimiter(rps=1000),
            source_config={"base_url": "https://catalog.data.gov"},
        )
    assert connector.portal_name == "catalog-data-gov"


# --------------------------------------------------------------------------
# fetch_batch
# --------------------------------------------------------------------------


def _make_search_handler(
    pages: dict[int, list[dict[str, Any]]],
    total: int,
) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        assert "/api/3/action/package_search" in str(request.url)
        start = int(request.url.params.get("start", "0"))
        return httpx.Response(200, json=_search_response(pages.get(start, []), total=total))

    return httpx.MockTransport(handler)


async def test_fetch_batch_paginates_with_start_offset() -> None:
    transport = _make_search_handler(
        {0: [_package(name="a"), _package(name="b")]},
        total=5,
    )
    async with HttpClient(base_url="https://catalog.data.gov", transport=transport) as http:
        connector = CKANConnector(
            http,
            RateLimiter(rps=1000),
            source_config={
                "base_url": "https://catalog.data.gov",
                "portal_name": "data-gov",
            },
        )
        ctx = ConnectorContext(source_id=uuid.uuid4())
        result = await connector.fetch_batch(ctx, batch_size=2)

    assert len(result.datasets) == 2
    assert result.has_more is True
    assert result.next_cursor == "2"
    assert {r.source_native_id for r in result.datasets} == {"a", "b"}
    # Portal name is threaded through the raw payload.
    assert result.datasets[0].payload[PORTAL_NAME_KEY] == "data-gov"


async def test_fetch_batch_stops_when_consumed_total() -> None:
    transport = _make_search_handler(
        {0: [_package(name="only")]},
        total=1,
    )
    async with HttpClient(base_url="https://catalog.data.gov", transport=transport) as http:
        connector = CKANConnector(
            http,
            RateLimiter(rps=1000),
            source_config={
                "base_url": "https://catalog.data.gov",
                "portal_name": "data-gov",
            },
        )
        ctx = ConnectorContext(source_id=uuid.uuid4())
        result = await connector.fetch_batch(ctx, batch_size=2)
    assert result.has_more is False
    assert result.next_cursor is None


async def test_fetch_batch_accepts_singular_result_field() -> None:
    """Some CKAN portals (e.g. data.london.gov.uk) return packages under
    ``result.result`` instead of the standard ``result.results``. The
    connector accepts either shape."""

    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "success": True,
                "result": {
                    "count": 1,
                    # Note: ``result`` (singular) — the non-standard variant.
                    "result": [_package(name="london-traffic")],
                },
            },
        )

    transport = httpx.MockTransport(handler)
    async with HttpClient(base_url="https://data.london.gov.uk", transport=transport) as http:
        connector = CKANConnector(
            http,
            RateLimiter(rps=1000),
            source_config={
                "base_url": "https://data.london.gov.uk",
                "portal_name": "london",
            },
        )
        ctx = ConnectorContext(source_id=uuid.uuid4())
        result = await connector.fetch_batch(ctx, batch_size=2)
    assert len(result.datasets) == 1
    assert result.datasets[0].source_native_id == "london-traffic"


async def test_fetch_batch_handles_failure_envelope() -> None:
    """``success=False`` from CKAN → empty batch + log, never raise."""

    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"success": False, "error": {"message": "rate limit"}},
        )

    transport = httpx.MockTransport(handler)
    async with HttpClient(base_url="https://catalog.data.gov", transport=transport) as http:
        connector = CKANConnector(
            http,
            RateLimiter(rps=1000),
            source_config={
                "base_url": "https://catalog.data.gov",
                "portal_name": "data-gov",
            },
        )
        ctx = ConnectorContext(source_id=uuid.uuid4())
        result = await connector.fetch_batch(ctx, batch_size=2)
    assert result.datasets == []
    assert result.has_more is False


# --------------------------------------------------------------------------
# fetch_one
# --------------------------------------------------------------------------


async def test_fetch_one_404_returns_none() -> None:
    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(404, json={"success": False})

    transport = httpx.MockTransport(handler)
    async with HttpClient(base_url="https://catalog.data.gov", transport=transport) as http:
        connector = CKANConnector(
            http,
            RateLimiter(rps=1000),
            source_config={
                "base_url": "https://catalog.data.gov",
                "portal_name": "data-gov",
            },
        )
        assert await connector.fetch_one("does-not-exist") is None


# --------------------------------------------------------------------------
# Adapter
# --------------------------------------------------------------------------


def _raw_for(pkg: dict[str, Any], portal: str = "data-gov") -> RawDataset:
    pkg = dict(pkg)
    pkg[PORTAL_NAME_KEY] = portal
    return RawDataset.model_validate(
        {
            "source_native_id": str(pkg.get("name") or pkg["id"]),
            "source_platform": SourcePlatform.CKAN,
            "payload": pkg,
            "source_url": f"https://catalog.data.gov/dataset/{pkg.get('name')}",
        }
    )


def test_adapter_slug_namespaces_by_portal() -> None:
    dataset_us = adapt(_raw_for(_package(name="traffic-stats"), portal="data-gov"))
    dataset_uk = adapt(_raw_for(_package(name="traffic-stats"), portal="data-gov-uk"))
    assert dataset_us.slug == "ckan-data-gov-traffic-stats"
    assert dataset_uk.slug == "ckan-data-gov-uk-traffic-stats"
    # Different portals never produce the same canonical slug.
    assert dataset_us.slug != dataset_uk.slug


def test_adapter_basic_fields() -> None:
    dataset = adapt(_raw_for(_package()))
    assert dataset.source_platform == SourcePlatform.CKAN.value
    assert dataset.name == "Traffic Stats"
    assert dataset.organization == "City Open Data Office"
    assert dataset.license_type == LicenseType.PERMISSIVE.value
    assert dataset.access_type == AccessType.PUBLIC.value
    assert dataset.update_frequency == "monthly"
    # Spatial extra is short-token → geographic_scope populated.
    assert dataset.geographic_scope == ["US"]


def test_adapter_resources_into_file_formats_and_download_url() -> None:
    dataset = adapt(_raw_for(_package()))
    # Formats are deduped + lowercased.
    assert set(dataset.file_formats) == {"csv", "json"}
    assert dataset.num_files == 2
    # First non-empty resource URL becomes the canonical download_url.
    assert str(dataset.download_url) == "https://example.test/a.csv"
    assert dataset.size_bytes == 150


def test_adapter_modality_from_resource_format() -> None:
    pkg = _package(
        resources=[
            {"format": "JPEG", "url": "https://x/a.jpg", "size": 1},
            {"format": "PNG", "url": "https://x/b.png", "size": 1},
        ]
    )
    dataset = adapt(_raw_for(pkg))
    assert dataset.modality == Modality.IMAGE.value


def test_adapter_modality_multimodal_when_mixed() -> None:
    pkg = _package(
        resources=[
            {"format": "CSV", "url": "https://x/a.csv", "size": 1},
            {"format": "WAV", "url": "https://x/b.wav", "size": 1},
        ]
    )
    dataset = adapt(_raw_for(pkg))
    assert dataset.modality == Modality.MULTIMODAL.value


def test_adapter_modality_defaults_tabular_when_no_resources() -> None:
    pkg = _package(resources=[])
    dataset = adapt(_raw_for(pkg))
    assert dataset.modality == Modality.TABULAR.value
    assert dataset.num_files is None


def test_adapter_normalises_mime_style_formats() -> None:
    pkg = _package(
        resources=[
            {"format": "text/csv", "url": "https://x/a.csv", "size": 1},
            {"format": ".XLSX;charset=utf-8", "url": "https://x/b.xlsx", "size": 1},
        ]
    )
    dataset = adapt(_raw_for(pkg))
    assert set(dataset.file_formats) == {"csv", "xlsx"}


def test_adapter_groups_become_domains() -> None:
    dataset = adapt(_raw_for(_package()))
    assert dataset.domain == ["Transportation", "Urban"]


def test_adapter_creators_combine_author_and_maintainer() -> None:
    dataset = adapt(_raw_for(_package()))
    names = {c.name for c in dataset.creators}
    assert names == {"Jane Doe", "Ops Team"}


def test_adapter_skips_duplicate_creator_when_author_equals_maintainer() -> None:
    pkg = _package()
    pkg["maintainer"] = pkg["author"]
    dataset = adapt(_raw_for(pkg))
    assert len(dataset.creators) == 1
