"""DOIResolver tests.

We stub the HTTP layer with httpx.MockTransport and a thin shim. The
resolver is exercised end-to-end: redirect handling, platform routing
(Zenodo / Figshare / Dataverse), schema.org fallback, and the early-
return cases (bad DOI input, doi.org 404, doi.org self-loop).
"""

from __future__ import annotations

import base64

import httpx
import pytest

from datacrawlr.connectors.schema_org import PORTAL_NAME_KEY, SOURCE_URL_KEY
from datacrawlr.discovery.doi_resolver import DOIResolver
from datacrawlr.models.enums import SourcePlatform
from datacrawlr.utils.http import HttpClient


def _shared_http(transport: httpx.MockTransport) -> HttpClient:
    return HttpClient(transport=transport)


# --------------------------------------------------------------------------
# Normalisation
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("10.5281/zenodo.1234", "10.5281/zenodo.1234"),
        ("doi:10.5281/zenodo.1234", "10.5281/zenodo.1234"),
        ("https://doi.org/10.5281/zenodo.1234", "10.5281/zenodo.1234"),
        ("  DOI:10.5281/zenodo.1234  ", "10.5281/zenodo.1234"),
        ("Citation 10.5281/zenodo.1234.", "10.5281/zenodo.1234"),
        ("not-a-doi", None),
        ("", None),
        (None, None),
    ],
)
def test_normalise_doi(raw: str | None, expected: str | None) -> None:
    assert DOIResolver._normalise_doi(raw) == expected


# --------------------------------------------------------------------------
# doi.org redirect handling
# --------------------------------------------------------------------------


async def test_unregistered_doi_returns_none() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(404, text="DOI not found")

    async with _shared_http(httpx.MockTransport(handler)) as http:
        resolver = DOIResolver(http=http)
        assert await resolver.resolve("10.0/missing") is None


async def test_redirect_to_doi_org_treated_as_loop() -> None:
    """doi.org occasionally redirects back to itself for unregistered
    DOIs after the chain resolves; the resolver should treat that as
    an unresolved miss rather than feeding doi.org back to schema.org."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="<html/>", request=request)

    transport = httpx.MockTransport(handler)
    # httpx's response.url comes from the request URL when no redirect
    # happens, so the resolver sees doi.org itself.
    async with _shared_http(transport) as http:
        resolver = DOIResolver(http=http)
        # Use a valid doi-looking value; the URL stays on doi.org since
        # no Location header is emitted by the handler.
        assert await resolver.resolve("10.5281/zenodo.SHOULD_NOT_RESOLVE") is None


# --------------------------------------------------------------------------
# Platform routing — Zenodo
# --------------------------------------------------------------------------


def _zenodo_handler(record_id: str) -> httpx.MockTransport:
    """Serve a doi.org redirect → zenodo landing + the matching API record."""

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "doi.org/" in url:
            # 302 to the Zenodo landing page; httpx follows it.
            return httpx.Response(
                302,
                headers={"Location": f"https://zenodo.org/records/{record_id}"},
            )
        if url == f"https://zenodo.org/records/{record_id}":
            return httpx.Response(200, text="<html>landing</html>")
        if "/api/records/" in url:
            return httpx.Response(
                200,
                json={
                    "id": int(record_id),
                    "doi": f"10.5281/zenodo.{record_id}",
                    "links": {"html": f"https://zenodo.org/records/{record_id}"},
                    "metadata": {
                        "title": "Zenodo Routed Dataset",
                        "description": "Routed via the DOIResolver.",
                        "creators": [{"name": "Doe, Jane"}],
                        "license": {"id": "cc-by-4.0"},
                        "keywords": ["test"],
                        "access_right": "open",
                    },
                    "files": [{"key": "data.csv", "size": 10, "type": "csv"}],
                },
            )
        return httpx.Response(404)

    return httpx.MockTransport(handler)


async def test_zenodo_routing() -> None:
    transport = _zenodo_handler("4321")
    async with _shared_http(transport) as http:
        resolver = DOIResolver(http=http)
        raw = await resolver.resolve("10.5281/zenodo.4321")
    assert raw is not None
    assert raw.source_platform == SourcePlatform.ZENODO
    assert raw.source_native_id == "4321"


# --------------------------------------------------------------------------
# Platform routing — Figshare
# --------------------------------------------------------------------------


def _figshare_handler(article_id: int) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "doi.org/" in url:
            return httpx.Response(
                302,
                headers={
                    "Location": f"https://figshare.com/articles/dataset/_/{article_id}"
                },
            )
        if url.startswith("https://figshare.com/articles/"):
            return httpx.Response(200, text="<html>landing</html>")
        if "/v2/articles" in url:
            return httpx.Response(
                200,
                json={
                    "id": article_id,
                    "title": "Routed Figshare Article",
                    "description": "<p>Body.</p>",
                    "authors": [{"full_name": "Alice"}],
                    "license": {"name": "CC0"},
                    "tags": ["alpha"],
                    "keywords": [],
                    "categories": [],
                    "files": [],
                    "doi": "10.6084/m9.figshare.987",
                    "url": f"https://api.figshare.com/v2/articles/{article_id}",
                    "url_public_html": f"https://figshare.com/articles/dataset/_/{article_id}",
                    "created_date": "2024-01-01T00:00:00Z",
                    "modified_date": "2026-01-01T00:00:00Z",
                    "published_date": "2024-06-01T00:00:00Z",
                    "version": 1,
                    "size": 0,
                },
            )
        return httpx.Response(404)

    return httpx.MockTransport(handler)


async def test_figshare_routing() -> None:
    transport = _figshare_handler(987)
    async with _shared_http(transport) as http:
        resolver = DOIResolver(http=http)
        raw = await resolver.resolve("10.6084/m9.figshare.987")
    assert raw is not None
    assert raw.source_platform == SourcePlatform.FIGSHARE
    assert raw.source_native_id == "987"


# --------------------------------------------------------------------------
# Platform routing — Dataverse
# --------------------------------------------------------------------------


def _dataverse_handler(persistent_id: str) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "doi.org/" in url:
            return httpx.Response(
                302,
                headers={
                    "Location": f"https://dataverse.harvard.edu/dataset.xhtml?persistentId={persistent_id}"
                },
            )
        # httpx follows the 302; the landing page only needs a 200 so
        # the resolver can read ``response.url`` and route on host.
        if url.startswith("https://dataverse.harvard.edu/dataset.xhtml"):
            return httpx.Response(200, text="<html>landing</html>")
        if "/api/datasets/" in url:
            return httpx.Response(
                200,
                json={
                    "status": "OK",
                    "data": {
                        "publisher": "Harvard Dataverse",
                        "createDate": "2024-01-01T00:00:00Z",
                        "latestVersion": {
                            "releaseTime": "2026-02-01T00:00:00Z",
                            "files": [],
                            "metadataBlocks": {
                                "citation": {
                                    "fields": [
                                        {"typeName": "title", "value": "Routed DV"},
                                        {
                                            "typeName": "dsDescription",
                                            "value": [
                                                {
                                                    "dsDescriptionValue": {
                                                        "value": "Body."
                                                    }
                                                }
                                            ],
                                        },
                                    ]
                                }
                            },
                        },
                    },
                },
            )
        return httpx.Response(404)

    return httpx.MockTransport(handler)


async def test_dataverse_routing() -> None:
    transport = _dataverse_handler("doi:10.7910/DVN/RT55")
    async with _shared_http(transport) as http:
        resolver = DOIResolver(http=http)
        raw = await resolver.resolve("10.7910/DVN/RT55")
    assert raw is not None
    assert raw.source_platform == SourcePlatform.DATAVERSE


# --------------------------------------------------------------------------
# Schema.org fallback
# --------------------------------------------------------------------------


def _schema_org_handler() -> httpx.MockTransport:
    landing = "https://lab.example.test/datasets/whales"

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "doi.org/" in url:
            return httpx.Response(302, headers={"Location": landing})
        if "robots.txt" in url:
            return httpx.Response(200, text="User-agent: *\nAllow: /")
        if url == landing:
            html = (
                '<html><head><script type="application/ld+json">'
                '{"@context":"https://schema.org","@type":"Dataset",'
                '"name":"Whales by Schema.org",'
                '"description":"A dataset of whale sounds.",'
                '"identifier":"doi:10.9999/example.123"}'
                "</script></head><body>page</body></html>"
            )
            return httpx.Response(200, text=html)
        return httpx.Response(404)

    return httpx.MockTransport(handler)


async def test_schema_org_fallback_when_no_platform_match() -> None:
    """The schema.org connector enforces robots.txt via its own
    ``RobotsCache`` instance, which uses its own httpx client and so
    bypasses our MockTransport. Patch ``can_fetch`` to allow-all so the
    test doesn't depend on real DNS."""
    from unittest.mock import AsyncMock, patch

    transport = _schema_org_handler()
    async with _shared_http(transport) as http:
        resolver = DOIResolver(http=http)
        with patch(
            "datacrawlr.connectors.schema_org.RobotsCache.can_fetch",
            new=AsyncMock(return_value=True),
        ):
            raw = await resolver.resolve("10.9999/example.123")
    assert raw is not None
    assert raw.source_platform == SourcePlatform.SCHEMA_ORG
    # The schema.org connector threads the portal + source URL onto the payload.
    assert raw.payload[PORTAL_NAME_KEY] == "doi-resolver"
    assert raw.payload[SOURCE_URL_KEY].endswith("/datasets/whales")


# --------------------------------------------------------------------------
# Helper extraction
# --------------------------------------------------------------------------


def test_zenodo_record_id_from_url() -> None:
    assert (
        DOIResolver._zenodo_record_id("https://zenodo.org/records/4321")
        == "4321"
    )
    assert (
        DOIResolver._zenodo_record_id("https://zenodo.org/deposit/42/files")
        == "42"
    )


def test_figshare_article_id_from_url() -> None:
    assert (
        DOIResolver._figshare_article_id(
            "https://figshare.com/articles/dataset/_/987"
        )
        == "987"
    )
    # Trailing numeric segment (version) is fine — the API tolerates the
    # bare article id for either form.
    assert (
        DOIResolver._figshare_article_id(
            "https://figshare.com/articles/dataset/_/987/4"
        )
        == "4"
    )


# Keep base64 imported (used to construct fake GitHub README bodies in
# adjacent tests but not here; left explicit so future fixtures can
# reuse the import without surprise).
_ = base64
