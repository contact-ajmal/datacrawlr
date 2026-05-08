"""Fixtures for OpenSearch indexer tests.

Tests are skipped if no OpenSearch cluster is reachable on
``OPENSEARCH_URL`` / ``http://localhost:9200``. Each test gets a freshly
named index that is dropped on teardown so suites can run in parallel
or against a shared dev cluster without polluting state.
"""

from __future__ import annotations

import os
import uuid
from collections.abc import AsyncIterator

import pytest
import pytest_asyncio
from opensearchpy._async.client import AsyncOpenSearch

from datacrawlr.search.indexer import DatasetIndexer

DEFAULT_OS_URL = "http://localhost:9200"


def _resolve_url() -> str:
    return os.getenv("OPENSEARCH_URL", DEFAULT_OS_URL)


@pytest_asyncio.fixture
async def os_client() -> AsyncIterator[AsyncOpenSearch]:
    client = AsyncOpenSearch(
        hosts=[_resolve_url()],
        verify_certs=False,
        ssl_show_warn=False,
        timeout=10,
    )
    try:
        await client.ping()
    except Exception as exc:
        await client.close()
        pytest.skip(f"opensearch not reachable for indexer tests: {exc!s}")

    try:
        yield client
    finally:
        await client.close()


@pytest_asyncio.fixture
async def indexer(os_client: AsyncOpenSearch) -> AsyncIterator[DatasetIndexer]:
    """A DatasetIndexer pointed at a unique throwaway index."""
    index_name = f"datacrawlr-test-{uuid.uuid4().hex[:8]}"
    idx = DatasetIndexer(os_client, index_name=index_name)
    try:
        yield idx
    finally:
        if await os_client.indices.exists(index=index_name):
            await os_client.indices.delete(index=index_name)
