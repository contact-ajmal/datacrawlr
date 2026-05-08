"""Celery-task resource lifecycle helpers.

Each Celery task runs ``asyncio.run(...)`` to drive an async helper. That
opens a fresh event loop per call. The cached SQLAlchemy engine + cached
OpenSearch client are loop-bound — reusing them across loops raises
``RuntimeError: ... attached to a different loop``.

``dispose_loop_bound_caches`` should be awaited from each task helper's
``finally`` so the next invocation in the same worker process starts with
an empty cache and reconstructs against the new loop.
"""

from __future__ import annotations

import contextlib
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from datacrawlr.db.session import get_engine, get_sessionmaker


async def dispose_loop_bound_caches() -> None:
    """Close + clear loop-bound singletons before the loop is torn down."""
    try:
        if get_engine.cache_info().currsize > 0:
            engine = get_engine()
            with contextlib.suppress(Exception):
                await engine.dispose()
    finally:
        get_engine.cache_clear()
        get_sessionmaker.cache_clear()

    # Lazy-imported so importing this module doesn't pull opensearchpy.
    try:
        from datacrawlr.search.opensearch_client import (
            close_opensearch_client,
            get_opensearch_client,
        )
    except Exception:  # pragma: no cover — opensearch deps optional in some paths
        return

    if get_opensearch_client.cache_info().currsize > 0:
        with contextlib.suppress(Exception):
            await close_opensearch_client()


@asynccontextmanager
async def task_lifecycle() -> AsyncIterator[None]:
    """Use as ``async with task_lifecycle():`` around the body of every task helper."""
    try:
        yield
    finally:
        await dispose_loop_bound_caches()
