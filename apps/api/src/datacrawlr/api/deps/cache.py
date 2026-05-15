"""Redis-backed JSON cache for hot API paths.

Two tiny helpers — :func:`cache_get_json` and :func:`cache_set_json` —
that handlers call directly. Keeping the surface small avoids the usual
caching-decorator pitfalls (response-body capture, mismatched
serialisation, exception flow) at the cost of one explicit line per
endpoint:

    cached = await cache_get_json(key)
    if cached is not None:
        return cached
    payload = ...  # compute
    await cache_set_json(key, payload, ttl_seconds=300)
    return payload

Redis being down is non-fatal — every helper degrades to a no-op and
logs at WARNING.
"""

from __future__ import annotations

import json
from typing import Any

import redis.asyncio as redis

from datacrawlr.settings import get_settings
from datacrawlr.utils.logger import get_logger

log = get_logger(__name__)


_REDIS: redis.Redis | None = None


def _client() -> redis.Redis | None:
    """Lazy, process-wide async Redis client. ``None`` if init fails."""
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
    except Exception as exc:  # pragma: no cover — only on malformed URL
        log.warning("cache_redis_init_failed", error=str(exc))
        _REDIS = None
    return _REDIS


def cache_key(namespace: str, *parts: object) -> str:
    """Build a stable cache key from a namespace + ordered parts.

    Example: ``cache_key("trending", limit, source)``.
    """
    suffix = ":".join(str(p) for p in parts) if parts else "_"
    return f"datacrawlr:api:{namespace}:{suffix}"


async def cache_get_json(key: str) -> Any | None:
    """Fetch + deserialize a JSON value from Redis. ``None`` on miss/error."""
    client = _client()
    if client is None:
        return None
    try:
        raw = await client.get(key)
    except Exception as exc:
        log.warning("cache_get_failed", key=key, error=str(exc))
        return None
    if raw is None:
        return None
    text = raw if isinstance(raw, str) else raw.decode("utf-8")
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return None


async def cache_set_json(key: str, value: Any, *, ttl_seconds: int) -> None:
    """Serialize + store a JSON value with a TTL. Silently degrades on failure."""
    client = _client()
    if client is None:
        return
    try:
        encoded = json.dumps(value, default=str)
    except (TypeError, ValueError) as exc:
        log.warning("cache_encode_failed", key=key, error=str(exc))
        return
    try:
        await client.set(key, encoded, ex=ttl_seconds)
    except Exception as exc:
        log.warning("cache_set_failed", key=key, error=str(exc))


async def cache_invalidate(key: str) -> None:
    """Drop one key. Use when an upstream write makes the cached row stale."""
    client = _client()
    if client is None:
        return
    try:
        await client.delete(key)
    except Exception as exc:
        log.warning("cache_invalidate_failed", key=key, error=str(exc))


__all__ = [
    "cache_get_json",
    "cache_invalidate",
    "cache_key",
    "cache_set_json",
]
