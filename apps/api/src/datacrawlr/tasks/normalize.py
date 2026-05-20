"""Normalize raw connector payloads into canonical Dataset / Model rows.

Two Celery surfaces:

    * ``normalize.dataset`` — historic path, drives the dataset
      pipeline + enqueues index/enrich.
    * ``normalize.model``   — model lane sibling: dispatches the model
      adapter, upserts via :class:`ModelRepository`. Indexing /
      enrichment for models lands in later phases; this task stays
      narrow until then.

Both delegate to small async helpers that are testable without Celery.
"""

from __future__ import annotations

import asyncio
from typing import Any

from datacrawlr.connectors.base import RawDataset, RawModel
from datacrawlr.db.repositories.dataset import DatasetRepository
from datacrawlr.db.repositories.model import ModelRepository
from datacrawlr.db.session import get_sessionmaker
from datacrawlr.normalization.model_pipeline import ModelNormalizationPipeline
from datacrawlr.normalization.pipeline import NormalizationPipeline
from datacrawlr.normalization.relationships import RelationshipResolver
from datacrawlr.tasks._lifecycle import task_lifecycle
from datacrawlr.tasks.celery_app import app
from datacrawlr.utils.logger import get_logger

log = get_logger(__name__)


@app.task(name="normalize.dataset")  # type: ignore[untyped-decorator]
def normalize_dataset_task(raw_payload: dict[str, Any], source_platform: str) -> dict[str, Any]:
    return asyncio.run(_normalize_async(raw_payload, source_platform))


async def _normalize_async(
    raw_payload: dict[str, Any],
    source_platform: str,
) -> dict[str, Any]:
    async with task_lifecycle():
        return await _normalize_inner(raw_payload, source_platform)


async def _normalize_inner(
    raw_payload: dict[str, Any],
    source_platform: str,
) -> dict[str, Any]:
    raw = RawDataset.model_validate(raw_payload)
    pipeline = NormalizationPipeline()
    result = await pipeline.normalize(raw)

    # Surface non-error validation issues so dashboards can flag them.
    for issue in result.issues:
        if issue.severity == "warning":
            log.warning(
                "normalize_issue",
                source_platform=source_platform,
                source_native_id=raw.source_native_id,
                field=issue.field,
                message=issue.message,
            )

    if not result.success or result.dataset is None:
        log.warning(
            "normalize_failed",
            source_platform=source_platform,
            source_native_id=raw.source_native_id,
            errors=[i.model_dump() for i in result.issues if i.severity == "error"],
        )
        # Bucket the first error field as the ``error_kind`` label so
        # the dashboard's failure breakdown stays low-cardinality.
        from datacrawlr.observability.metrics import normalization_errors_total

        first_err = next(
            (i.field for i in result.issues if i.severity == "error"),
            "unknown",
        )
        normalization_errors_total.labels(
            source=source_platform, error_kind=first_err or "unknown"
        ).inc()
        return {
            "status": "skipped",
            "source_native_id": raw.source_native_id,
            "source_platform": source_platform,
            "issues": [i.model_dump() for i in result.issues],
        }

    canonical = result.dataset
    sm = get_sessionmaker()
    repo = DatasetRepository()
    relationships = 0
    async with sm() as session:
        row, was_created = await repo.upsert_by_source(session, canonical)
        # Resolve structural references (DOI lineage, citations) into the
        # ``dataset_relationships`` table. Resolution runs *before* the
        # commit so all writes land atomically.
        try:
            relationships = await RelationshipResolver().resolve(
                session, canonical, row.id
            )
        except Exception as exc:
            # Resolution is best-effort — never block a successful normalize
            # on graph-side bookkeeping.
            log.warning(
                "relationship_resolve_failed",
                slug=canonical.slug,
                dataset_id=str(row.id),
                error=str(exc),
            )
        await session.commit()
        dataset_id = row.id

    # Lazy imports: keep the worker import graph small until each task
    # actually runs.
    from datacrawlr.tasks.enrich import enrich_dataset_task
    from datacrawlr.tasks.index import index_dataset_task

    index_dataset_task.delay(str(dataset_id))
    enrich_dataset_task.delay(str(dataset_id))

    log.info(
        "normalize_done",
        source_platform=source_platform,
        source_native_id=raw.source_native_id,
        slug=canonical.slug,
        dataset_id=str(dataset_id),
        was_created=was_created,
        quality=canonical.metadata_quality_score,
        relationships=relationships,
        warnings=sum(1 for i in result.issues if i.severity == "warning"),
    )
    return {
        "status": "created" if was_created else "updated",
        "slug": canonical.slug,
        "dataset_id": str(dataset_id),
        "source_native_id": raw.source_native_id,
        "source_platform": source_platform,
        "quality": canonical.metadata_quality_score,
        "relationships": relationships,
        "warnings": [i.model_dump() for i in result.issues if i.severity == "warning"],
    }


# --------------------------------------------------------------------------
# Model lane
# --------------------------------------------------------------------------


@app.task(name="normalize.model")  # type: ignore[untyped-decorator]
def normalize_model_task(
    raw_payload: dict[str, Any], source_platform: str
) -> dict[str, Any]:
    return asyncio.run(_normalize_model_async(raw_payload, source_platform))


async def _normalize_model_async(
    raw_payload: dict[str, Any],
    source_platform: str,
) -> dict[str, Any]:
    async with task_lifecycle():
        return await _normalize_model_inner(raw_payload, source_platform)


async def _normalize_model_inner(
    raw_payload: dict[str, Any],
    source_platform: str,
) -> dict[str, Any]:
    raw = RawModel.model_validate(raw_payload)
    pipeline = ModelNormalizationPipeline()
    result = await pipeline.normalize(raw)

    for issue in result.issues:
        if issue.severity == "warning":
            log.warning(
                "normalize_model_issue",
                source_platform=source_platform,
                source_native_id=raw.source_native_id,
                field=issue.field,
                message=issue.message,
            )

    if not result.success or result.model is None:
        log.warning(
            "normalize_model_failed",
            source_platform=source_platform,
            source_native_id=raw.source_native_id,
            errors=[i.model_dump() for i in result.issues if i.severity == "error"],
        )
        from datacrawlr.observability.metrics import normalization_errors_total

        first_err = next(
            (i.field for i in result.issues if i.severity == "error"),
            "unknown",
        )
        normalization_errors_total.labels(
            source=source_platform, error_kind=first_err or "unknown"
        ).inc()
        return {
            "status": "skipped",
            "source_native_id": raw.source_native_id,
            "source_platform": source_platform,
            "issues": [i.model_dump() for i in result.issues],
        }

    canonical = result.model
    sm = get_sessionmaker()
    repo = ModelRepository()
    async with sm() as session:
        row, was_created = await repo.upsert_by_source(session, canonical)
        await session.commit()
        model_id = row.id

    log.info(
        "normalize_model_done",
        source_platform=source_platform,
        source_native_id=raw.source_native_id,
        slug=canonical.slug,
        model_id=str(model_id),
        was_created=was_created,
    )
    return {
        "status": "created" if was_created else "updated",
        "slug": canonical.slug,
        "model_id": str(model_id),
        "source_native_id": raw.source_native_id,
        "source_platform": source_platform,
    }


__all__ = ["normalize_dataset_task", "normalize_model_task"]
