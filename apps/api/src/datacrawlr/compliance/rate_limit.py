"""Per-host token-bucket rate limiter.

Each host gets its own bucket so a slow source doesn't starve a fast one.
Buckets are created lazily on first ``acquire`` and live for the lifetime
of the limiter instance.
"""

from __future__ import annotations

import asyncio
from collections import defaultdict
from urllib.parse import urlparse


class RateLimiter:
    """Async token bucket keyed by hostname.

    Use one limiter per process (cheap, in-memory). For multi-process or
    multi-host coordination use a Redis-backed limiter — out of scope here.
    """

    def __init__(self, rps: float = 2.0) -> None:
        if rps <= 0:
            raise ValueError("rps must be > 0")
        self._interval = 1.0 / rps
        self._next_available: dict[str, float] = defaultdict(float)
        self._locks: dict[str, asyncio.Lock] = defaultdict(asyncio.Lock)

    @staticmethod
    def host_of(url: str) -> str:
        parsed = urlparse(url)
        return parsed.hostname or url

    async def acquire(self, host: str) -> None:
        """Block until a token is available for this host, then advance."""
        async with self._locks[host]:
            loop = asyncio.get_running_loop()
            now = loop.time()
            scheduled = max(self._next_available[host], now)
            wait = scheduled - now
            if wait > 0:
                await asyncio.sleep(wait)
            self._next_available[host] = scheduled + self._interval

    async def acquire_for(self, url: str) -> None:
        """Convenience: derive the host from ``url`` and acquire."""
        await self.acquire(self.host_of(url))
