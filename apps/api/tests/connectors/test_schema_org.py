"""Schema.org JSON-LD discovery connector + adapter tests.

We stub the HTTP layer with ``httpx.MockTransport`` (serves sitemap XML
and HTML) and the robots cache with a minimal shim. The connector then
walks a sitemap, fetches each page, and extracts JSON-LD Datasets —
all offline.
"""

from __future__ import annotations

import uuid
from typing import Any

import httpx
import pytest

from datacrawlr.compliance.rate_limit import RateLimiter
from datacrawlr.connectors.base import ConnectorContext, RawDataset
from datacrawlr.connectors.schema_org import (
    PORTAL_NAME_KEY,
    SOURCE_URL_KEY,
    SchemaOrgConnector,
)
from datacrawlr.models.enums import LicenseType, Modality, SourcePlatform
from datacrawlr.normalization.adapters.schema_org import adapt
from datacrawlr.utils.http import HttpClient

# --------------------------------------------------------------------------
# Stub robots cache — opt-in deny list per test.
# --------------------------------------------------------------------------


class _StubRobots:
    def __init__(self, deny: set[str] | None = None) -> None:
        self.deny = deny or set()
        self.calls: list[str] = []

    async def can_fetch(self, url: str, user_agent: str) -> bool:
        self.calls.append(url)
        return url not in self.deny


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------


def _urlset(*urls: str) -> str:
    locs = "".join(f"<url><loc>{u}</loc></url>" for u in urls)
    return (
        '<?xml version="1.0"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
        + locs
        + "</urlset>"
    )


def _page_with_dataset(name: str, *, doi: str = "10.5281/zenodo.555") -> str:
    return (
        "<html><head>"
        '<script type="application/ld+json">'
        + '{"@context":"https://schema.org","@type":"Dataset",'
        + f'"name":"{name}",'
        + '"description":"A sample dataset for testing.",'
        + '"creator":[{"name":"Alice","identifier":"https://orcid.org/0000-0001-2345-6789"}],'
        + '"license":{"name":"CC-BY-4.0"},'
        + '"keywords":["benchmarks","testing"],'
        + '"datePublished":"2024-08-15T00:00:00Z",'
        + '"dateModified":"2026-04-12T10:00:00Z",'
        + f'"identifier":"doi:{doi}",'
        + '"distribution":[{"encodingFormat":"text/csv","contentUrl":"https://x/a.csv","contentSize":1024}],'
        + '"includedInDataCatalog":{"name":"Example Catalog"}'
        + "}"
        "</script>"
        "</head><body>page</body></html>"
    )


def _make_transport(
    *,
    sitemap_url: str,
    sitemap_body: str,
    pages: dict[str, str],
) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url == sitemap_url:
            return httpx.Response(
                200,
                text=sitemap_body,
                headers={"content-type": "application/xml"},
            )
        if url in pages:
            return httpx.Response(
                200, text=pages[url], headers={"content-type": "text/html"}
            )
        return httpx.Response(404, text="not found")

    return httpx.MockTransport(handler)


# --------------------------------------------------------------------------
# Construction
# --------------------------------------------------------------------------


async def test_connector_requires_seed_sitemaps() -> None:
    transport = httpx.MockTransport(lambda _: httpx.Response(200, text=""))
    async with HttpClient(base_url="https://example.test", transport=transport) as http:
        with pytest.raises(ValueError, match="seed_sitemaps"):
            SchemaOrgConnector(http, RateLimiter(rps=1000), source_config={})


async def test_connector_derives_portal_name_from_first_seed() -> None:
    transport = httpx.MockTransport(lambda _: httpx.Response(200, text=""))
    async with HttpClient(base_url="https://example.test", transport=transport) as http:
        connector = SchemaOrgConnector(
            http,
            RateLimiter(rps=1000),
            source_config={"seed_sitemaps": ["https://example.test/sitemap.xml"]},
            robots=_StubRobots(),
        )
    assert connector.portal_name  # non-empty derived hash


# --------------------------------------------------------------------------
# fetch_batch
# --------------------------------------------------------------------------


async def test_fetch_batch_extracts_datasets_from_pages() -> None:
    transport = _make_transport(
        sitemap_url="https://example.test/sitemap.xml",
        sitemap_body=_urlset(
            "https://example.test/datasets/whale",
            "https://example.test/datasets/forest",
        ),
        pages={
            "https://example.test/datasets/whale": _page_with_dataset("Whale Sounds"),
            "https://example.test/datasets/forest": _page_with_dataset(
                "Forest Imagery"
            ),
        },
    )
    async with HttpClient(
        base_url="https://example.test", transport=transport
    ) as http:
        connector = SchemaOrgConnector(
            http,
            RateLimiter(rps=1000),
            source_config={
                "seed_sitemaps": ["https://example.test/sitemap.xml"],
                "portal_name": "examplelab",
            },
            robots=_StubRobots(),
        )
        ctx = ConnectorContext(source_id=uuid.uuid4())
        result = await connector.fetch_batch(ctx, batch_size=10)

    assert len(result.datasets) == 2
    names = {r.payload["name"] for r in result.datasets}
    assert names == {"Whale Sounds", "Forest Imagery"}
    # Portal threaded for the adapter.
    assert result.datasets[0].payload[PORTAL_NAME_KEY] == "examplelab"
    # source_url is the landing page URL.
    assert result.datasets[0].payload[SOURCE_URL_KEY].startswith(
        "https://example.test/datasets/"
    )


async def test_robots_blocked_pages_are_skipped() -> None:
    blocked = "https://example.test/datasets/restricted"
    allowed = "https://example.test/datasets/whale"
    transport = _make_transport(
        sitemap_url="https://example.test/sitemap.xml",
        sitemap_body=_urlset(blocked, allowed),
        pages={
            blocked: _page_with_dataset("Should never appear"),
            allowed: _page_with_dataset("Whale Sounds"),
        },
    )
    robots = _StubRobots(deny={blocked})
    async with HttpClient(
        base_url="https://example.test", transport=transport
    ) as http:
        connector = SchemaOrgConnector(
            http,
            RateLimiter(rps=1000),
            source_config={
                "seed_sitemaps": ["https://example.test/sitemap.xml"],
                "portal_name": "examplelab",
            },
            robots=robots,
        )
        ctx = ConnectorContext(source_id=uuid.uuid4())
        result = await connector.fetch_batch(ctx, batch_size=10)

    assert len(result.datasets) == 1
    assert result.datasets[0].payload["name"] == "Whale Sounds"


async def test_pagination_advances_cursor_within_sitemap() -> None:
    """When more pages remain on the sitemap, the cursor advances within it."""
    urls = [f"https://example.test/d/{i}" for i in range(5)]
    transport = _make_transport(
        sitemap_url="https://example.test/sitemap.xml",
        sitemap_body=_urlset(*urls),
        pages={u: _page_with_dataset(f"Dataset {i}") for i, u in enumerate(urls)},
    )
    async with HttpClient(
        base_url="https://example.test", transport=transport
    ) as http:
        connector = SchemaOrgConnector(
            http,
            RateLimiter(rps=1000),
            source_config={
                "seed_sitemaps": ["https://example.test/sitemap.xml"],
                "portal_name": "examplelab",
            },
            robots=_StubRobots(),
        )
        ctx = ConnectorContext(source_id=uuid.uuid4())
        result = await connector.fetch_batch(ctx, batch_size=2)

    assert result.has_more is True
    assert result.next_cursor == "0:2"


async def test_pagination_rolls_to_next_sitemap_when_done() -> None:
    transport = _make_transport(
        sitemap_url="https://example.test/sitemap-1.xml",
        sitemap_body=_urlset("https://example.test/d/1"),
        pages={"https://example.test/d/1": _page_with_dataset("D1")},
    )
    # Second sitemap returns 404 via the transport; the cursor still
    # advances so the next batch tries it.
    async with HttpClient(
        base_url="https://example.test", transport=transport
    ) as http:
        connector = SchemaOrgConnector(
            http,
            RateLimiter(rps=1000),
            source_config={
                "seed_sitemaps": [
                    "https://example.test/sitemap-1.xml",
                    "https://example.test/sitemap-2.xml",
                ],
                "portal_name": "examplelab",
            },
            robots=_StubRobots(),
        )
        ctx = ConnectorContext(source_id=uuid.uuid4())
        result = await connector.fetch_batch(ctx, batch_size=100)

    assert result.next_cursor == "1:0"
    assert result.has_more is True


async def test_fetch_one_respects_robots_and_extracts_dataset() -> None:
    page_url = "https://example.test/datasets/whale"
    transport = _make_transport(
        sitemap_url="unused",
        sitemap_body="",
        pages={page_url: _page_with_dataset("Whale Sounds")},
    )
    async with HttpClient(
        base_url="https://example.test", transport=transport
    ) as http:
        connector = SchemaOrgConnector(
            http,
            RateLimiter(rps=1000),
            source_config={"seed_sitemaps": ["https://example.test/sitemap.xml"]},
            robots=_StubRobots(),
        )
        raw = await connector.fetch_one(page_url)
        assert raw is not None
        assert raw.payload["name"] == "Whale Sounds"


async def test_fetch_one_blocked_by_robots_returns_none() -> None:
    page_url = "https://example.test/datasets/whale"
    transport = _make_transport(
        sitemap_url="unused",
        sitemap_body="",
        pages={page_url: _page_with_dataset("Whale Sounds")},
    )
    async with HttpClient(
        base_url="https://example.test", transport=transport
    ) as http:
        connector = SchemaOrgConnector(
            http,
            RateLimiter(rps=1000),
            source_config={"seed_sitemaps": ["https://example.test/sitemap.xml"]},
            robots=_StubRobots(deny={page_url}),
        )
        raw = await connector.fetch_one(page_url)
        assert raw is None


# --------------------------------------------------------------------------
# Adapter
# --------------------------------------------------------------------------


def _raw_for(jsonld: dict[str, Any], page_url: str = "https://example.test/d") -> RawDataset:
    payload = dict(jsonld)
    payload[PORTAL_NAME_KEY] = "examplelab"
    payload[SOURCE_URL_KEY] = page_url
    return RawDataset.model_validate(
        {
            "source_native_id": page_url,
            "source_platform": SourcePlatform.SCHEMA_ORG,
            "payload": payload,
            "source_url": page_url,
        }
    )


def test_adapter_slug_namespaces_by_portal() -> None:
    page = "https://example.test/datasets/whale"
    a = adapt(_raw_for({"@type": "Dataset", "name": "Whale"}, page_url=page))
    assert a.slug.startswith("schemaorg-examplelab-")
    # Same URL produces the same slug.
    b = adapt(_raw_for({"@type": "Dataset", "name": "Whale"}, page_url=page))
    assert a.slug == b.slug


def test_adapter_license_normalises() -> None:
    dataset = adapt(
        _raw_for({"@type": "Dataset", "name": "x", "license": {"name": "CC-BY-4.0"}})
    )
    assert dataset.license_type == LicenseType.PERMISSIVE.value


def test_adapter_creators_handle_array_and_orcid() -> None:
    dataset = adapt(
        _raw_for(
            {
                "@type": "Dataset",
                "name": "x",
                "creator": [
                    {
                        "name": "Alice",
                        "identifier": "https://orcid.org/0000-0001-2345-6789",
                    },
                    "Bob",
                ],
            }
        )
    )
    names = {c.name for c in dataset.creators}
    assert names == {"Alice", "Bob"}
    assert any(c.orcid == "0000-0001-2345-6789" for c in dataset.creators)


def test_adapter_keywords_comma_string_split() -> None:
    dataset = adapt(
        _raw_for({"@type": "Dataset", "name": "x", "keywords": "a, b, c"})
    )
    assert dataset.tags == ["a", "b", "c"]


def test_adapter_distribution_modality_and_download_url() -> None:
    dataset = adapt(
        _raw_for(
            {
                "@type": "Dataset",
                "name": "x",
                "distribution": [
                    {
                        "encodingFormat": "text/csv",
                        "contentUrl": "https://x/a.csv",
                        "contentSize": 1024,
                    },
                    {
                        "encodingFormat": "image/png",
                        "contentUrl": "https://x/b.png",
                        "contentSize": 512,
                    },
                ],
            }
        )
    )
    assert dataset.modality == Modality.MULTIMODAL.value
    assert dataset.size_bytes == 1024 + 512
    assert str(dataset.download_url) == "https://x/a.csv"


def test_adapter_extracts_doi_from_identifier_string() -> None:
    dataset = adapt(
        _raw_for(
            {
                "@type": "Dataset",
                "name": "x",
                "identifier": "https://doi.org/10.5281/zenodo.123",
            }
        )
    )
    assert dataset.doi == "10.5281/zenodo.123"


def test_adapter_organization_from_data_catalog_block() -> None:
    dataset = adapt(
        _raw_for(
            {
                "@type": "Dataset",
                "name": "x",
                "includedInDataCatalog": {"name": "Example Catalog"},
            }
        )
    )
    assert dataset.organization == "Example Catalog"
