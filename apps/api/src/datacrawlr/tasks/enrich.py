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

from sqlalchemy import select

from datacrawlr.db.session import get_sessionmaker
from datacrawlr.enrichment import default_model_pipeline, default_pipeline
from datacrawlr.models.dataset import Dataset
from datacrawlr.models.model_card import BenchmarkScore, Model
from datacrawlr.models.orm import BenchmarkScoreRow, DatasetRow, ModelRow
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
    cosmetic dict / model differences.

    Also coerces pgvector / numpy array-like values into plain
    ``list[float]`` so equality comparison against the Pydantic
    ``embedding`` field's JSON dump doesn't blow up on
    ``ValueError: truth value of an array...``.
    """
    if value is None:
        return None
    if hasattr(value, "model_dump"):
        return value.model_dump(mode="json")
    # numpy / pgvector arrays expose ``.tolist()``; lists themselves do too.
    if hasattr(value, "tolist") and not isinstance(value, list):
        return [float(x) for x in value.tolist()]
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


# --------------------------------------------------------------------------
# Model enrichment
# --------------------------------------------------------------------------


# Fields the model enrichment chain may touch — same shape as the
# dataset-side list so the diff stays narrow.
_MODEL_ENRICHED_FIELDS: tuple[str, ...] = (
    "license_intelligence",
    "embedding",
    "embedding_model_version",
    "metadata_quality_score",
    "ai_summary",
    "ai_insights",
    "warnings",
)


@app.task(name="enrich.model")  # type: ignore[untyped-decorator]
def enrich_model_task(model_id: str) -> dict[str, Any]:
    """Run the model enrichment chain over one ``models`` row."""
    return asyncio.run(_enrich_model_async(model_id))


async def _enrich_model_async(model_id: str) -> dict[str, Any]:
    async with task_lifecycle():
        return await _enrich_model_inner(model_id)


async def _enrich_model_inner(model_id: str) -> dict[str, Any]:
    sm = get_sessionmaker()
    async with sm() as session:
        row = await session.get(ModelRow, uuid.UUID(model_id))
        if row is None:
            log.warning("enrich_model_missing", model_id=model_id)
            return {"status": "missing", "model_id": model_id}

        # Attach benchmark scores so the quality + AI-summary stages
        # see them. The ORM row carries scores in a separate table;
        # the Pydantic Model takes them inline.
        scores_stmt = select(BenchmarkScoreRow).where(
            BenchmarkScoreRow.model_id == row.id
        )
        score_rows = list((await session.execute(scores_stmt)).scalars().all())

        model = Model.model_validate(row, from_attributes=True)
        if score_rows:
            model = model.model_copy(
                update={
                    "benchmark_scores": [
                        BenchmarkScore(
                            benchmark=s.benchmark,
                            score=s.score,
                            score_format=s.score_format,
                            rank=s.rank,
                            measured_at=s.measured_at,
                            source=s.source,
                            notes=s.notes,
                        )
                        for s in score_rows
                    ]
                }
            )

        pipeline = default_model_pipeline()
        enriched = await pipeline.run(model)

        changes = _diff_apply_model(row, enriched)

        # Link the enriched model into the dataset graph. The linker
        # writes ``model_dataset_links`` rows directly; we commit
        # together with the in-row changes so a failure in either
        # rolls the whole pass back.
        from datacrawlr.enrichment.dataset_linker import ModelDatasetLinker

        links_written = 0
        try:
            links_written = await ModelDatasetLinker().link(
                enriched, session, model_row_id=row.id
            )
        except Exception as exc:  # pragma: no cover — defensive
            log.warning(
                "model_dataset_linker_failed",
                model_id=model_id,
                error=str(exc),
                error_type=type(exc).__name__,
            )

        if changes or links_written:
            await session.commit()
        else:
            await session.rollback()

    log.info(
        "enrich_model_done",
        model_id=model_id,
        slug=enriched.slug,
        changed=list(changes.keys()),
        quality=enriched.metadata_quality_score,
        dataset_links=links_written,
    )
    return {
        "status": "enriched" if changes or links_written else "noop",
        "model_id": model_id,
        "slug": enriched.slug,
        "changed_fields": list(changes.keys()),
        "metadata_quality_score": enriched.metadata_quality_score,
        "dataset_links": links_written,
    }


# --------------------------------------------------------------------------
# Standalone link-only tasks
#
# ``enrich.link_model_datasets`` runs the linker against one model row
# without touching the rest of the in-row enrichment chain. The Monday
# batch ``enrich.relink_all_models`` walks every model so newly-indexed
# datasets get a chance to attach to older model rows the next time
# round.
# --------------------------------------------------------------------------


@app.task(name="enrich.link_model_datasets")  # type: ignore[untyped-decorator]
def link_model_datasets_task(model_id: str) -> dict[str, Any]:
    """Run the dataset linker over one model row."""
    return asyncio.run(_link_model_datasets_async(model_id))


async def _link_model_datasets_async(model_id: str) -> dict[str, Any]:
    async with task_lifecycle():
        return await _link_model_datasets_inner(model_id)


async def _link_model_datasets_inner(model_id: str) -> dict[str, Any]:
    from datacrawlr.enrichment.dataset_linker import ModelDatasetLinker

    sm = get_sessionmaker()
    async with sm() as session:
        row = await session.get(ModelRow, uuid.UUID(model_id))
        if row is None:
            return {"status": "missing", "model_id": model_id}
        model = Model.model_validate(row, from_attributes=True)
        written = await ModelDatasetLinker().link(
            model, session, model_row_id=row.id
        )
        if written:
            await session.commit()
        else:
            await session.rollback()
    log.info(
        "link_model_datasets_done",
        model_id=model_id,
        slug=row.slug,
        links_written=written,
    )
    return {
        "status": "ok",
        "model_id": model_id,
        "slug": row.slug,
        "links_written": written,
    }


@app.task(name="enrich.relink_all_models")  # type: ignore[untyped-decorator]
def relink_all_models_task() -> dict[str, Any]:
    """Re-run the dataset linker over every model row."""
    return asyncio.run(_relink_all_models_async())


async def _relink_all_models_async() -> dict[str, Any]:
    async with task_lifecycle():
        return await _relink_all_models_inner()


async def _relink_all_models_inner() -> dict[str, Any]:
    """Pull every model id then queue per-model linker tasks.

    Per-model fan-out keeps the linker's working set small and lets
    Celery's retry policy isolate failures one row at a time.
    """
    from sqlalchemy import select as _select

    sm = get_sessionmaker()
    async with sm() as session:
        stmt = _select(ModelRow.id)
        ids = list((await session.execute(stmt)).scalars().all())

    queued = 0
    for model_id in ids:
        link_model_datasets_task.delay(str(model_id))
        queued += 1
    log.info("relink_all_models_enqueued", count=queued)
    return {"queued": queued}


def _diff_apply_model(row: ModelRow, enriched: Model) -> dict[str, Any]:
    """Write only the columns whose value actually changed.

    Same diff semantics as the dataset-side ``_diff_apply``: dump the
    Pydantic Model in JSON mode, compare against the ORM-side value
    rendered with :func:`_dump`, set + record changes per field.
    """
    payload = enriched.model_dump(mode="json", include=set(_MODEL_ENRICHED_FIELDS))
    changes: dict[str, Any] = {}
    for field in _MODEL_ENRICHED_FIELDS:
        new_value = payload.get(field)
        current = getattr(row, field)
        current_dump = _dump(current)
        if current_dump != new_value:
            setattr(row, field, new_value)
            changes[field] = new_value
    return changes


__all__ = [
    "ai_summary_task",
    "app",
    "embed_dataset_task",
    "enrich_dataset_task",
    "enrich_model_task",
    "link_model_datasets_task",
    "relink_all_models_task",
]
