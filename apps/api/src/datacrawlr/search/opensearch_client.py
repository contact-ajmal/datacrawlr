"""Async OpenSearch client factory.

A single ``AsyncOpenSearch`` instance is cached per process. Tests build
their own clients with a different host/index, so callers that need
custom config should construct directly rather than mutating the cache.
"""

from __future__ import annotations

from functools import lru_cache

from opensearchpy._async.client import AsyncOpenSearch

from datacrawlr.settings import get_settings


@lru_cache(maxsize=1)
def get_opensearch_client() -> AsyncOpenSearch:
    """Process-wide async OpenSearch client.

    The connection is built lazily; each request reuses the underlying
    aiohttp pool. ``opensearch-py`` reconnects automatically on transient
    failures.
    """
    settings = get_settings()
    auth: tuple[str, str] | None = None
    if settings.opensearch_username and settings.opensearch_password:
        auth = (settings.opensearch_username, settings.opensearch_password)

    return AsyncOpenSearch(
        hosts=[str(settings.opensearch_url)],
        http_auth=auth,
        timeout=10,
        max_retries=3,
        retry_on_timeout=True,
        verify_certs=False,
        ssl_show_warn=False,
        http_compress=True,
    )


async def close_opensearch_client() -> None:
    """Close the cached client. Call from app shutdown."""
    if get_opensearch_client.cache_info().currsize:
        client = get_opensearch_client()
        await client.close()
        get_opensearch_client.cache_clear()
