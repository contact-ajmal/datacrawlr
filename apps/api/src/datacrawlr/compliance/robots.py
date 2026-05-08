"""robots.txt enforcement for web-crawler-style connectors.

Datacrawlr's first-party connectors talk to documented public APIs and
don't need this — the API contract *is* the agreement. Schema.org / JSON-LD
discovery and the long-tail web crawler in later phases will, and that's
when this module earns its keep.

Failure semantics:
    - HTTP 404 / 410 → no rules published → allow.
    - HTTP 200 → parse via ``protego`` and apply.
    - Any connection error or other 4xx/5xx → fail closed (deny). Better
      to skip a host than to crawl one that's actually saying "no" but
      whose robots.txt is temporarily unreachable.
"""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass
from typing import TYPE_CHECKING
from urllib.parse import urlparse

import httpx
from protego import Protego

from datacrawlr.utils.logger import get_logger

if TYPE_CHECKING:  # pragma: no cover
    pass

log = get_logger(__name__)

_ALLOW_ALL = Protego.parse("")


@dataclass
class _CachedRobots:
    parser: Protego
    fetched_at: float


class RobotsCache:
    """Caches and enforces ``/robots.txt`` per origin."""

    def __init__(
        self,
        ttl_seconds: int = 3600,
        client: httpx.AsyncClient | None = None,
        timeout: float = 10.0,
    ) -> None:
        self._ttl = ttl_seconds
        self._cache: dict[str, _CachedRobots] = {}
        self._locks: dict[str, asyncio.Lock] = {}
        self._timeout = timeout
        # If the caller passes a client we keep using it; otherwise we
        # build (and tear down) one per call so the cache has no
        # background lifetime to manage.
        self._client = client

    async def can_fetch(self, url: str, user_agent: str) -> bool:
        parser = await self._get_parser(url)
        if parser is None:
            return False
        return parser.can_fetch(url, user_agent)

    async def crawl_delay(self, url: str, user_agent: str) -> float | None:
        parser = await self._get_parser(url)
        if parser is None:
            return None
        delay = parser.crawl_delay(user_agent)
        return float(delay) if delay is not None else None

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------

    async def _get_parser(self, url: str) -> Protego | None:
        origin = self._origin_of(url)
        if origin is None:
            return None

        cached = self._cache.get(origin)
        if cached is not None and time.monotonic() - cached.fetched_at < self._ttl:
            return cached.parser

        lock = self._locks.setdefault(origin, asyncio.Lock())
        async with lock:
            # Double-check after lock — another waiter may have populated.
            cached = self._cache.get(origin)
            if cached is not None and time.monotonic() - cached.fetched_at < self._ttl:
                return cached.parser
            parser = await self._fetch(origin, user_agent_for_log=url)
            self._cache[origin] = _CachedRobots(parser=parser, fetched_at=time.monotonic())
            return parser

    @staticmethod
    def _origin_of(url: str) -> str | None:
        parsed = urlparse(url)
        if not parsed.scheme or not parsed.netloc:
            return None
        return f"{parsed.scheme}://{parsed.netloc}"

    async def _fetch(self, origin: str, user_agent_for_log: str) -> Protego:
        robots_url = origin.rstrip("/") + "/robots.txt"
        try:
            if self._client is not None:
                response = await self._client.get(robots_url, timeout=self._timeout)
            else:
                async with httpx.AsyncClient(timeout=self._timeout) as client:
                    response = await client.get(robots_url)
        except Exception as exc:
            # Fail closed: connection errors leave us unsure, so deny.
            log.warning(
                "robots_fetch_failed",
                origin=origin,
                url=user_agent_for_log,
                error=str(exc),
            )
            return _disallow_all()

        if response.status_code in (404, 410):
            log.info("robots_absent", origin=origin, status=response.status_code)
            return _ALLOW_ALL
        if response.status_code != 200:
            log.warning("robots_unexpected_status", origin=origin, status=response.status_code)
            return _disallow_all()
        return Protego.parse(response.text)


def _disallow_all() -> Protego:
    return Protego.parse("User-agent: *\nDisallow: /\n")
