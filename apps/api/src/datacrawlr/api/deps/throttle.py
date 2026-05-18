"""Per-IP soft rate limit for unauthenticated POST endpoints.

Backed by Redis ``INCR`` + ``EXPIRE`` against a key derived from the
client IP. The limit is *soft*: when Redis is unreachable we let the
request through (fail-open) so a Redis blip can't disable the public
intake. Operators see the per-key counts via ``redis-cli`` if abuse
shows up.

Usage:

    @router.post("/takedowns")
    async def submit(..., _throttle=Depends(throttle("takedown", 100, 3600))):
        ...
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable

import redis.asyncio as redis
from fastapi import HTTPException, Request, status

from datacrawlr.settings import get_settings
from datacrawlr.utils.logger import get_logger

log = get_logger(__name__)


_REDIS: redis.Redis | None = None


def _client() -> redis.Redis | None:
    """Process-wide async Redis client. ``None`` if init fails — every
    call site is responsible for treating that as "fail open"."""
    global _REDIS
    if _REDIS is not None:
        return _REDIS
    settings = get_settings()
    try:
        _REDIS = redis.Redis.from_url(
            str(settings.redis_url),
            decode_responses=True,
            socket_connect_timeout=1.0,
            socket_timeout=1.0,
        )
    except Exception as exc:  # pragma: no cover — malformed URL only
        log.warning("throttle_redis_init_failed", error=str(exc))
        _REDIS = None
    return _REDIS


def throttle(
    namespace: str,
    limit: int,
    window_seconds: int,
) -> Callable[[Request], Awaitable[None]]:
    """FastAPI dependency: 429s once the IP exceeds ``limit`` per window.

    Args:
        namespace: cache-key prefix, scopes the count to one endpoint.
        limit: maximum number of requests per window.
        window_seconds: TTL of the counter.
    """

    async def _dep(request: Request) -> None:
        ip = _client_ip(request)
        if ip is None:
            return  # behind a proxy with no useful headers; let through
        client = _client()
        if client is None:
            return  # fail open
        key = f"datacrawlr:throttle:{namespace}:{ip}"
        try:
            count = await client.incr(key)
            if count == 1:
                await client.expire(key, window_seconds)
        except Exception as exc:
            log.warning("throttle_check_failed", key=key, error=str(exc))
            return  # fail open
        if int(count) > limit:
            log.info(
                "throttle_exceeded",
                namespace=namespace,
                ip=ip,
                count=count,
                limit=limit,
            )
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Too many requests. Try again later.",
            )

    return _dep


def _client_ip(request: Request) -> str | None:
    """Resolve client IP, preferring ``X-Forwarded-For`` when present.

    Datacrawlr runs behind a reverse proxy in production; we trust the
    first hop in the comma-separated list. In dev the header is absent
    and we fall back to the socket peer.
    """
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        first = forwarded.split(",", 1)[0].strip()
        if first:
            return first
    client = request.client
    return client.host if client else None


__all__ = ["throttle"]
