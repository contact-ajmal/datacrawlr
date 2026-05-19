"""Enrichment Celery tasks.

The normalize task fans out an ``enrich.dataset`` per upserted row.
This task:

    1. Loads the canonical row from Postgres.
    2. Validates it into a Pydantic ``Dataset``.
    3. Runs the enrichment chain (ml_task → modality → license → quality).
    4. Diff-updates the row with the enriched fields.
    5. Enqueues a re-index so OpenSearch reflects the new scores.

Per-enricher exceptions are isolated inside :class:`EnrichmentPipeline`;
this task's only failure mode is row not found or database connectivity.
"""

from __future__ import annotations

import asyncio
import uuid
from typing import Any

from datacrawlr.db.session import get_sessionmaker
from datacrawlr.enrichment import default_pipeline
from datacrawlr.models.dataset import Dataset
from datacrawlr.models.orm import DatasetRow
from datacrawlr.tasks._lifecycle import task_lifecycle
from datacrawlr.tasks.celery_app import app
from datacrawlr.utils.logger import get_logger

log = get_logger(__name__)


# Fields the enrichment chain may touch. Listed here so the diff-apply
# step doesn't blow away rows the enrichment didn't address (e.g.
# size_bytes, source attribution, schema).
_ENRICHED_FIELDS: tuple[str, ...] = (
    "ml_task",
    "modality",
    "license_intelligence",
    "embedding",
    "embedding_model_version",
    "metadata_quality_score",
    "popularity_score",
    "freshness_score",
    "ai_summary",
    "ai_insights",
)


@app.task(name="enrich.dataset")  # type: ignore[untyped-decorator]
def enrich_dataset_task(dataset_id: str) -> dict[str, Any]:
    """Synchronous Celery entry point. See module docstring."""
    return asyncio.run(_enrich_async(dataset_id))


async def _enrich_async(dataset_id: str) -> dict[str, Any]:
    async with task_lifecycle():
        return await _enrich_inner(dataset_id)


async def _enrich_inner(dataset_id: str) -> dict[str, Any]:
    sm = get_sessionmaker()
    async with sm() as session:
        row = await session.get(DatasetRow, uuid.UUID(dataset_id))
        if row is None:
            log.warning("enrich_dataset_missing", dataset_id=dataset_id)
            return {"status": "missing", "dataset_id": dataset_id}

        dataset = Dataset.model_validate(row, from_attributes=True)
        pipeline = default_pipeline()
        enriched = await pipeline.run(dataset)

        changes = _diff_apply(row, enriched)
        if changes:
            await session.commit()
        else:
            await session.rollback()

    # Re-index so the new quality / popularity / modality reach OpenSearch.
    # Lazy import to avoid pulling the opensearch client into the worker
    # boot path unless a task actually fires.
    from datacrawlr.tasks.index import index_dataset_task

    if changes:
        index_dataset_task.delay(dataset_id)

    log.info(
        "enrich_done",
        dataset_id=dataset_id,
        slug=enriched.slug,
        changed=list(changes.keys()),
        quality=enriched.metadata_quality_score,
        popularity=enriched.popularity_score,
        freshness=enriched.freshness_score,
    )
    return {
        "status": "enriched" if changes else "noop",
        "dataset_id": dataset_id,
        "slug": enriched.slug,
        "changed_fields": list(changes.keys()),
        "metadata_quality_score": enriched.metadata_quality_score,
        "popularity_score": enriched.popularity_score,
        "freshness_score": enriched.freshness_score,
    }


def _diff_apply(row: DatasetRow, enriched: Dataset) -> dict[str, Any]:
    """Set only the columns whose value actually changed.

    Returns a dict of ``{column: new_value}`` for telemetry; an empty
    dict means the pipeline was a no-op and the caller can skip the
    commit.
    """
    payload = enriched.model_dump(mode="json", include=set(_ENRICHED_FIELDS))
    changes: dict[str, Any] = {}
    for field in _ENRICHED_FIELDS:
        new_value = payload.get(field)
        current = getattr(row, field)
        # Pydantic dump renders nested models as dicts; ORM stores them
        # as JSONB. Compare via the dumped form.
        current_dump = _dump(current)
        if current_dump != new_value:
            setattr(row, field, new_value)
            changes[field] = new_value
    return changes


def _dump(value: Any) -> Any:
    """Render an ORM-side value into the same shape Pydantic's
    ``model_dump(mode='json')`` produces — so the diff doesn't trip on
    cosmetic dict / model differences."""
    if value is None:
        return None
    if hasattr(value, "model_dump"):
        return value.model_dump(mode="json")
    if isinstance(value, list):
        return [_dump(v) for v in value]
    if hasattr(value, "value"):  # StrEnum
        return value.value
    return value


# --------------------------------------------------------------------------
# Standalone embedding task
# --------------------------------------------------------------------------


@app.task(name="enrich.embed")  # type: ignore[untyped-decorator]
def embed_dataset_task(
    dataset_id: str,
    model_name: str | None = None,
) -> dict[str, Any]:
    """Recompute the embedding for one dataset and re-index it.

    Useful for backfills (``recompute-embeddings``), model upgrades, and
    one-off recomputations from the CLI. Bypasses the rest of the
    enrichment chain.
    """
    return asyncio.run(_embed_async(dataset_id, model_name=model_name))


async def _embed_async(
    dataset_id: str,
    *,
    model_name: str | None,
) -> dict[str, Any]:
    async with task_lifecycle():
        return await _embed_inner(dataset_id, model_name=model_name)


async def _embed_inner(
    dataset_id: str,
    *,
    model_name: str | None,
) -> dict[str, Any]:
    # Imported here so the worker doesn't pay sentence-transformers'
    # import cost until an embed task actually fires.
    from datacrawlr.enrichment.embedding import DEFAULT_MODEL, EmbeddingEnricher

    sm = get_sessionmaker()
    async with sm() as session:
        row = await session.get(DatasetRow, uuid.UUID(dataset_id))
        if row is None:
            log.warning("embed_dataset_missing", dataset_id=dataset_id)
            return {"status": "missing", "dataset_id": dataset_id}

        dataset = Dataset.model_validate(row, from_attributes=True)
        enricher = EmbeddingEnricher(model_name or DEFAULT_MODEL)
        enriched = await enricher.enrich(dataset)

        if enriched.embedding is None:
            return {"status": "skipped", "dataset_id": dataset_id}

        row.embedding = enriched.embedding
        row.embedding_model_version = enriched.embedding_model_version
        await session.commit()

    from datacrawlr.tasks.index import index_dataset_task

    index_dataset_task.delay(dataset_id)
    return {
        "status": "embedded",
        "dataset_id": dataset_id,
        "dim": len(enriched.embedding),
        "model": enriched.embedding_model_version,
    }


# --------------------------------------------------------------------------
# Standalone AI summary task
# --------------------------------------------------------------------------


@app.task(  # type: ignore[untyped-decorator]
    name="enrich.ai_summary",
    # Match the LLMBudget per-minute ceiling (default 18/min). The
    # request-count budget is the source of truth; this is the second
    # belt — Celery declines work past 18/min/worker even if the
    # caller batched.
    rate_limit="18/m",
    bind=True,
    max_retries=3,
    # Transient httpx + asyncio.Timeout failures get backoff-retried;
    # 4xx ValueErrors from the budget gate are *not* retried — they
    # mean "drop this work and let the next scheduled run try again
    # after the window resets".
    autoretry_for=(ConnectionError, TimeoutError),
    retry_backoff=True,
    retry_jitter=True,
)
def ai_summary_task(self: Any, dataset_id: str) -> dict[str, Any]:
    """Generate ``ai_summary`` + ``ai_insights`` for one dataset.

    Rate-limited at 60/min/worker so a backfill can't accidentally drain
    the daily LLM budget in a single burst.
    """
    return asyncio.run(_ai_summary_async(dataset_id))


async def _ai_summary_async(dataset_id: str) -> dict[str, Any]:
    async with task_lifecycle():
        return await _ai_summary_inner(dataset_id)


async def _ai_summary_inner(dataset_id: str) -> dict[str, Any]:
    from datacrawlr.enrichment.ai_summary import AISummaryEnricher

    sm = get_sessionmaker()
    async with sm() as session:
        row = await session.get(DatasetRow, uuid.UUID(dataset_id))
        if row is None:
            log.warning("ai_summary_dataset_missing", dataset_id=dataset_id)
            return {"status": "missing", "dataset_id": dataset_id}

        dataset = Dataset.model_validate(row, from_attributes=True)
        enricher = AISummaryEnricher()
        enriched = await enricher.enrich(dataset)

        summary_changed = enriched.ai_summary != row.ai_summary
        insights_changed = enriched.ai_insights != row.ai_insights
        if not (summary_changed or insights_changed):
            return {"status": "noop", "dataset_id": dataset_id}

        row.ai_summary = enriched.ai_summary
        row.ai_insights = enriched.ai_insights
        await session.commit()

    from datacrawlr.tasks.index import index_dataset_task

    index_dataset_task.delay(dataset_id)
    return {
        "status": "summarized",
        "dataset_id": dataset_id,
        "slug": enriched.slug,
        "summary_len": len(enriched.ai_summary or ""),
        "insight_count": len(enriched.ai_insights or []),
    }


__all__ = [
    "ai_summary_task",
    "app",
    "embed_dataset_task",
    "enrich_dataset_task",
]
