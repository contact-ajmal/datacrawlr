"""Benchmark-score normalize + composite-rank recompute tasks.

Two surfaces:

    * ``normalize.benchmark`` — runs per :class:`RawBenchmarkScore`
      emitted by a benchmark connector. Persists the score, then
      kicks off a small per-model composite-score recompute so the
      on-row aggregate stays current.
    * ``enrich.recompute_composite_ranks`` — nightly batch that
      ranks every model by composite_score and writes
      ``models.composite_rank``. Cheap to schedule, expensive to
      run per row, so it lives off the hot path.
"""

from __future__ import annotations

import asyncio
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from datacrawlr.connectors.base import RawBenchmarkScore
from datacrawlr.db.session import get_sessionmaker
from datacrawlr.enrichment.composite_score import compute_composite_score
from datacrawlr.models.orm import BenchmarkScoreRow, ModelRow
from datacrawlr.normalization.benchmark_normalizer import BenchmarkNormalizer
from datacrawlr.tasks._lifecycle import task_lifecycle
from datacrawlr.tasks.celery_app import app
from datacrawlr.utils.logger import get_logger

log = get_logger(__name__)


# --------------------------------------------------------------------------
# Per-score normalize task
# --------------------------------------------------------------------------


@app.task(name="normalize.benchmark")  # type: ignore[untyped-decorator]
def normalize_benchmark_task(raw_payload: dict[str, Any]) -> dict[str, Any]:
    return asyncio.run(_normalize_benchmark_async(raw_payload))


async def _normalize_benchmark_async(
    raw_payload: dict[str, Any],
) -> dict[str, Any]:
    async with task_lifecycle():
        return await _normalize_benchmark_inner(raw_payload)


async def _normalize_benchmark_inner(
    raw_payload: dict[str, Any],
) -> dict[str, Any]:
    raw = RawBenchmarkScore.model_validate(raw_payload)
    normalizer = BenchmarkNormalizer()
    sm = get_sessionmaker()
    async with sm() as session:
        row = await normalizer.normalize(raw, session)
        if row is None:
            await session.commit()
            return {
                "status": "skipped_unknown_model",
                "repo": raw.model_huggingface_repo,
                "benchmark": str(raw.benchmark),
            }
        # Refresh the per-model composite from the full benchmark set
        # so the on-row aggregate matches the persisted scores.
        score = await _recompute_one_model_composite(session, row.model_id)
        await session.commit()

    log.info(
        "benchmark_normalized",
        repo=raw.model_huggingface_repo,
        benchmark=str(raw.benchmark),
        score=raw.score,
        composite=score,
    )
    return {
        "status": "ok",
        "repo": raw.model_huggingface_repo,
        "benchmark": str(raw.benchmark),
        "score": raw.score,
        "composite_score": score,
    }


async def _recompute_one_model_composite(
    session: AsyncSession,
    model_id: Any,
) -> float | None:
    """Re-derive composite_score for one model after a score change."""
    rows = list(
        (
            await session.execute(
                select(BenchmarkScoreRow).where(
                    BenchmarkScoreRow.model_id == model_id
                )
            )
        )
        .scalars()
        .all()
    )
    new_score = compute_composite_score((r.benchmark, r.score) for r in rows)
    model = await session.get(ModelRow, model_id)
    if model is not None and model.composite_score != new_score:
        model.composite_score = new_score
        await session.flush()
    return new_score


# --------------------------------------------------------------------------
# Nightly rank recompute
# --------------------------------------------------------------------------


@app.task(name="enrich.recompute_composite_ranks")  # type: ignore[untyped-decorator]
def recompute_composite_ranks_task() -> dict[str, Any]:
    return asyncio.run(_recompute_composite_ranks_async())


async def _recompute_composite_ranks_async() -> dict[str, Any]:
    async with task_lifecycle():
        return await _recompute_composite_ranks_inner()


async def _recompute_composite_ranks_inner() -> dict[str, Any]:
    sm = get_sessionmaker()
    async with sm() as session:
        # Pull every model with a composite score. ORDER BY DESC NULLS
        # LAST keeps unscored models off the ranking but still
        # addressable when we clear their stale composite_rank below.
        stmt = (
            select(ModelRow)
            .where(ModelRow.composite_score.is_not(None))
            .order_by(
                ModelRow.composite_score.desc(),
                # Tie-break on parameters so a smaller model that
                # ties a bigger one comes second — more impressive.
                ModelRow.parameters.asc().nulls_last(),
                ModelRow.id.asc(),
            )
        )
        ranked = list((await session.execute(stmt)).scalars().all())

        ranked_ids: list[Any] = []
        for index, row in enumerate(ranked, start=1):
            if row.composite_rank != index:
                row.composite_rank = index
            ranked_ids.append(row.id)

        # Clear ranks on models whose composite_score went None since
        # the last pass — a deletion of all their benchmark scores
        # shouldn't leave a stale rank behind.
        unranked_stmt = select(ModelRow).where(
            ModelRow.composite_score.is_(None),
            ModelRow.composite_rank.is_not(None),
        )
        cleared = 0
        for stale in (await session.execute(unranked_stmt)).scalars().all():
            stale.composite_rank = None
            cleared += 1

        await session.commit()

    log.info(
        "composite_ranks_recomputed",
        ranked=len(ranked_ids),
        cleared=cleared,
    )
    return {
        "ranked": len(ranked_ids),
        "cleared_stale": cleared,
    }


__all__ = [
    "_normalize_benchmark_async",
    "_recompute_composite_ranks_async",
    "normalize_benchmark_task",
    "recompute_composite_ranks_task",
]
