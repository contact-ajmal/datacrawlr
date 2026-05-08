"""Celery tasks that drive OpenSearch indexing.

These thin wrappers exist so crawl/normalize pipelines can fan out
indexing without blocking on the search cluster, and so a single bulk
reindex can be scheduled or kicked off from the CLI.
"""

from __future__ import annotations

import asyncio
import uuid
from typing import Any

from celery import shared_task

from datacrawlr.db.session import get_sessionmaker
from datacrawlr.models.orm import DatasetRow
from datacrawlr.search.indexer import DatasetIndexer, row_to_dataset
from datacrawlr.search.opensearch_client import (
    close_opensearch_client,
    get_opensearch_client,
)
from datacrawlr.utils.logger import get_logger

log = get_logger(__name__)


@shared_task(name="datacrawlr.search.index_dataset", bind=False)  # type: ignore[untyped-decorator]
def index_dataset_task(dataset_id: str) -> dict[str, Any]:
    """Fetch the dataset row by id (UUID string) and re-index it."""
    return asyncio.run(_index_one(dataset_id))


@shared_task(name="datacrawlr.search.bulk_reindex", bind=False)  # type: ignore[untyped-decorator]
def bulk_reindex_task(batch_size: int = 500) -> dict[str, int]:
    """Reindex every postgres row into OpenSearch."""
    success, errors = asyncio.run(_reindex_all(batch_size))
    return {"success": success, "errors": errors}


# --------------------------------------------------------------------------
# Helpers (separated so they're testable without spinning up Celery)
# --------------------------------------------------------------------------


async def _index_one(dataset_id: str) -> dict[str, Any]:
    sm = get_sessionmaker()
    client = get_opensearch_client()
    indexer = DatasetIndexer(client)
    try:
        async with sm() as session:
            row = await session.get(DatasetRow, uuid.UUID(dataset_id))
            if row is None:
                log.warning("index_dataset_missing", dataset_id=dataset_id)
                return {"status": "missing", "dataset_id": dataset_id}
            dataset = row_to_dataset(row)
            await indexer.index_dataset(dataset)
            return {"status": "indexed", "dataset_id": dataset_id, "slug": dataset.slug}
    finally:
        await close_opensearch_client()


async def _reindex_all(batch_size: int) -> tuple[int, int]:
    sm = get_sessionmaker()
    client = get_opensearch_client()
    indexer = DatasetIndexer(client)
    try:
        async with sm() as session:
            return await indexer.reindex_all(session, batch_size=batch_size)
    finally:
        await close_opensearch_client()
