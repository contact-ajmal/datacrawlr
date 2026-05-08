"""High-level indexing operations against OpenSearch.

The indexer takes canonical :class:`~datacrawlr.models.dataset.Dataset`
objects and writes them through to the configured OpenSearch index, or
reads them out of postgres for a bulk reindex. Embeddings are deliberately
**not** indexed — they live in pgvector and never make it to OpenSearch.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Iterable, Mapping
from typing import TYPE_CHECKING, Any

from opensearchpy._async.helpers.actions import async_bulk
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from datacrawlr.models.dataset import Dataset
from datacrawlr.models.orm import DatasetRow
from datacrawlr.search.index_definition import (
    INDEX_MAPPINGS,
    INDEX_NAME,
    INDEX_SETTINGS,
)
from datacrawlr.utils.logger import get_logger

if TYPE_CHECKING:  # pragma: no cover
    from opensearchpy._async.client import AsyncOpenSearch

log = get_logger(__name__)


# Fields the index doesn't carry (lives in pgvector or is ORM-only audit).
_OS_OMIT_FIELDS = frozenset({"embedding"})


def dataset_to_doc(dataset: Dataset) -> dict[str, Any]:
    """Render a Pydantic ``Dataset`` as the OpenSearch document body.

    Renames ``schema`` → ``schema_fields`` and ``metadata_quality_score``
    → ``quality_score`` to match the index mapping; drops fields the
    index intentionally omits (``embedding``).
    """
    payload = dataset.model_dump(mode="json")
    doc: dict[str, Any] = {}
    for key, value in payload.items():
        if key in _OS_OMIT_FIELDS:
            continue
        if key == "schema":
            doc["schema_fields"] = value
            continue
        if key == "metadata_quality_score":
            doc["quality_score"] = value
            continue
        doc[key] = value
    return doc


def row_to_dataset(row: DatasetRow) -> Dataset:
    """Validate an ORM row into a Pydantic ``Dataset``.

    ``DatasetRow.dataset_id`` is provided as a property so ``from_attributes``
    can satisfy the required ``Dataset.dataset_id: NonEmptyStr`` field.
    """
    return Dataset.model_validate(row, from_attributes=True)


class DatasetIndexer:
    """Write/read operations against the ``datacrawlr-datasets`` index."""

    def __init__(
        self,
        client: AsyncOpenSearch,
        index_name: str = INDEX_NAME,
    ) -> None:
        self.client = client
        self.index_name = index_name

    # ------------------------------------------------------------------
    # Index lifecycle
    # ------------------------------------------------------------------

    async def ensure_index(self) -> bool:
        """Create the index with our settings + mappings if it doesn't exist.

        Returns ``True`` if the index was created on this call, ``False``
        if it already existed.
        """
        if await self.client.indices.exists(index=self.index_name):
            return False
        await self.client.indices.create(
            index=self.index_name,
            body={"settings": INDEX_SETTINGS, "mappings": INDEX_MAPPINGS},
        )
        log.info("opensearch_index_created", index=self.index_name)
        return True

    async def drop_index(self) -> bool:
        """Drop the index if it exists. Used by ``--clean`` reindex."""
        if not await self.client.indices.exists(index=self.index_name):
            return False
        await self.client.indices.delete(index=self.index_name)
        log.info("opensearch_index_dropped", index=self.index_name)
        return True

    # ------------------------------------------------------------------
    # Single-doc operations
    # ------------------------------------------------------------------

    async def index_dataset(
        self, dataset: Dataset, refresh: bool | str = False
    ) -> Mapping[str, Any]:
        """Upsert a single dataset, keyed by slug."""
        doc = dataset_to_doc(dataset)
        result: Mapping[str, Any] = await self.client.index(
            index=self.index_name,
            id=dataset.slug,
            body=doc,
            refresh=refresh,
        )
        return result

    async def delete_dataset(self, slug: str, refresh: bool | str = False) -> bool:
        """Remove a dataset by slug. Returns ``True`` if a doc was removed."""
        try:
            await self.client.delete(index=self.index_name, id=slug, refresh=refresh)
        except Exception as exc:  # opensearchpy.exceptions.NotFoundError, etc.
            status = getattr(exc, "status_code", None)
            if status == 404:
                return False
            raise
        return True

    async def get_dataset(self, slug: str) -> Mapping[str, Any] | None:
        """Fetch the raw indexed doc by slug, or None if missing."""
        try:
            result = await self.client.get(index=self.index_name, id=slug)
        except Exception as exc:
            if getattr(exc, "status_code", None) == 404:
                return None
            raise
        source = result.get("_source")
        return dict(source) if isinstance(source, Mapping) else None

    # ------------------------------------------------------------------
    # Bulk
    # ------------------------------------------------------------------

    async def index_bulk(
        self,
        datasets: Iterable[Dataset],
        refresh: bool | str = False,
    ) -> tuple[int, int]:
        """Bulk-index a batch of datasets.

        Returns ``(success_count, error_count)``. The caller chooses
        ``refresh=True`` if it needs the docs queryable immediately
        (tests, dashboards) — never in production paths.
        """

        async def _actions() -> AsyncIterator[dict[str, Any]]:
            for dataset in datasets:
                yield {
                    "_op_type": "index",
                    "_index": self.index_name,
                    "_id": dataset.slug,
                    "_source": dataset_to_doc(dataset),
                }

        success, errors = await async_bulk(
            self.client,
            _actions(),
            refresh=refresh,
            raise_on_error=False,
            stats_only=False,
        )
        error_count = len(errors) if isinstance(errors, list) else int(errors)
        return success, error_count

    async def reindex_all(
        self,
        session: AsyncSession,
        batch_size: int = 500,
        refresh: bool | str = False,
    ) -> tuple[int, int]:
        """Stream every postgres row through the bulk indexer in batches.

        Returns the cumulative ``(success, error)`` counts across batches.
        """
        await self.ensure_index()
        total_success, total_errors = 0, 0
        offset = 0
        while True:
            stmt = select(DatasetRow).order_by(DatasetRow.id).limit(batch_size).offset(offset)
            rows = list((await session.execute(stmt)).scalars().all())
            if not rows:
                break

            datasets = [row_to_dataset(row) for row in rows]
            success, errors = await self.index_bulk(datasets, refresh=refresh)
            total_success += success
            total_errors += errors
            log.info(
                "opensearch_bulk_batch",
                offset=offset,
                count=len(rows),
                success=success,
                errors=errors,
            )
            if len(rows) < batch_size:
                break
            offset += batch_size
        return total_success, total_errors
