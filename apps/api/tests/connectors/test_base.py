"""Tests for the connector framework: HTTP retry, rate limiting, robots, registry."""

from __future__ import annotations

import asyncio
import time

import httpx
import pytest

from datacrawlr.compliance.rate_limit import RateLimiter
from datacrawlr.compliance.robots import RobotsCache
from datacrawlr.connectors import (
    BaseConnector,
    ConnectorContext,
    ConnectorRegistrationError,
    ConnectorResult,
    RawDataset,
    get_connector,
    list_connectors,
)
from datacrawlr.models.enums import SourcePlatform
from datacrawlr.utils.http import HttpClient

# asyncio_mode = "auto" in pyproject.toml auto-marks async tests; sync
# tests in this module do not need a marker.


# ---------------------------------------------------------------------------
# HttpClient
# ---------------------------------------------------------------------------


def _scripted_transport(responses: list[httpx.Response]) -> httpx.MockTransport:
    """Build a MockTransport that hands out ``responses`` in order, popping each."""
    queue = list(responses)

    def handler(request: httpx.Request) -> httpx.Response:
        if not queue:
            return httpx.Response(500, text="exhausted")
        return queue.pop(0)

    return httpx.MockTransport(handler)


async def test_http_client_retries_on_503_then_succeeds(monkeypatch: pytest.MonkeyPatch) -> None:
    # Skip the exponential backoff so the test is fast.
    monkeypatch.setattr(
        "datacrawlr.utils.http.wait_exponential_jitter", lambda **_: lambda *_a, **_kw: 0
    )

    transport = _scripted_transport(
        [
            httpx.Response(503, text="busy"),
            httpx.Response(200, json={"ok": True}),
        ]
    )
    async with HttpClient(base_url="https://example.test", transport=transport) as http:
        response = await http.get("/v1/x")
        assert response.status_code == 200
        assert response.json() == {"ok": True}


async def test_http_client_does_not_retry_on_404(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = {"count": 0}

    def handler(_: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        return httpx.Response(404, text="missing")

    transport = httpx.MockTransport(handler)
    async with HttpClient(base_url="https://example.test", transport=transport) as http:
        response = await http.get("/v1/missing")
        assert response.status_code == 404
        assert calls["count"] == 1  # no retry on 4xx (other than 429)
        with pytest.raises(httpx.HTTPStatusError):
            await http.get_json("/v1/missing")
        # get_json should also have made exactly one new call (still no retry).
        assert calls["count"] == 2


# ---------------------------------------------------------------------------
# RateLimiter
# ---------------------------------------------------------------------------


async def test_rate_limiter_spaces_requests() -> None:
    rps = 5.0  # ~0.2s between tokens
    limiter = RateLimiter(rps=rps)
    started = time.perf_counter()
    for _ in range(3):
        await limiter.acquire("api.example")
    elapsed = time.perf_counter() - started
    # 3 acquires at rps=5 → first is free, next two pay 0.2s each → ~0.4s.
    assert elapsed >= 2 / rps - 0.05


async def test_rate_limiter_buckets_per_host() -> None:
    limiter = RateLimiter(rps=2.0)  # 0.5s between tokens per host
    # Two different hosts in parallel — neither should block the other.
    started = time.perf_counter()
    await asyncio.gather(
        limiter.acquire("a.example"),
        limiter.acquire("b.example"),
    )
    elapsed = time.perf_counter() - started
    assert elapsed < 0.1  # both should be effectively free


# ---------------------------------------------------------------------------
# RobotsCache
# ---------------------------------------------------------------------------


_ROBOTS_TXT = """
User-agent: *
Disallow: /private
Allow: /public
Crawl-delay: 1
"""


async def test_robots_cache_respects_disallow() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text=_ROBOTS_TXT)
        return httpx.Response(404)

    transport = httpx.MockTransport(handler)
    client = httpx.AsyncClient(transport=transport, timeout=5.0)
    try:
        cache = RobotsCache(client=client)
        assert await cache.can_fetch("https://example.test/private/x", "datacrawlr") is False
        assert await cache.can_fetch("https://example.test/public/y", "datacrawlr") is True
        delay = await cache.crawl_delay("https://example.test/", "datacrawlr")
        assert delay == 1.0
    finally:
        await client.aclose()


async def test_robots_cache_fail_closed_on_connection_error() -> None:
    def handler(_: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("nope")

    transport = httpx.MockTransport(handler)
    client = httpx.AsyncClient(transport=transport, timeout=5.0)
    try:
        cache = RobotsCache(client=client)
        # Connection error → deny.
        assert await cache.can_fetch("https://broken.test/anything", "datacrawlr") is False
    finally:
        await client.aclose()


async def test_robots_cache_404_treated_as_allow() -> None:
    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(404)

    transport = httpx.MockTransport(handler)
    client = httpx.AsyncClient(transport=transport, timeout=5.0)
    try:
        cache = RobotsCache(client=client)
        assert await cache.can_fetch("https://norules.test/a", "datacrawlr") is True
    finally:
        await client.aclose()


# ---------------------------------------------------------------------------
# Connector registry
# ---------------------------------------------------------------------------


def _make_concrete_connector_cls(platform: SourcePlatform, name: str) -> type[BaseConnector]:
    """Define a concrete BaseConnector subclass at runtime."""

    class _Connector(BaseConnector):
        source_platform = platform
        source_name = name

        async def fetch_batch(
            self, ctx: ConnectorContext, batch_size: int = 100
        ) -> ConnectorResult:
            return ConnectorResult(datasets=[], next_cursor=None, has_more=False)

        async def fetch_one(self, source_native_id: str) -> RawDataset | None:
            return None

    _Connector.__name__ = f"_TestConnector_{name}"
    _Connector.__qualname__ = _Connector.__name__
    return _Connector


@pytest.mark.usefixtures("isolated_registry")
def test_registry_auto_registers_concrete_subclasses() -> None:
    cls = _make_concrete_connector_cls(SourcePlatform.OTHER, "auto-register")
    assert get_connector(SourcePlatform.OTHER) is cls
    assert SourcePlatform.OTHER in list_connectors()


@pytest.mark.usefixtures("isolated_registry")
def test_registry_does_not_register_intermediate_abstract() -> None:
    # Intermediate ABC: still has an abstract method → must NOT register.
    class _Intermediate(BaseConnector):
        source_platform = SourcePlatform.ARXIV
        source_name = "abstract-intermediate"

        async def fetch_batch(
            self, ctx: ConnectorContext, batch_size: int = 100
        ) -> ConnectorResult:
            return ConnectorResult()

        # fetch_one not implemented → still abstract.

    _ = _Intermediate  # silence unused
    with pytest.raises(ConnectorRegistrationError):
        get_connector(SourcePlatform.ARXIV)
