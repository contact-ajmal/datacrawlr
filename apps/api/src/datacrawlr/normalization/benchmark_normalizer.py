"""Benchmark score normalization.

Translates :class:`RawBenchmarkScore` into a persisted
:class:`BenchmarkScoreRow`, looking the model up by
``huggingface_repo`` (the cross-source key both the HF Models and
OpenRouter adapters write).

If no model matches the repo id, the score is silently dropped — the
benchmark connector ran before the model connector picked up the new
row, so we'll catch it on the next harvest.
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from datacrawlr.connectors.base import RawBenchmarkScore
from datacrawlr.db.repositories.model import BenchmarkScoreRepository
from datacrawlr.models.model_card import BenchmarkScore
from datacrawlr.models.orm import BenchmarkScoreRow, ModelRow
from datacrawlr.utils.logger import get_logger

log = get_logger(__name__)


class BenchmarkNormalizer:
    """Lookup-by-hf-repo + upsert into ``benchmark_scores``."""

    async def normalize(
        self, raw: RawBenchmarkScore, session: AsyncSession
    ) -> BenchmarkScoreRow | None:
        """Persist ``raw`` if the referenced model exists in the catalog.

        Returns the stored row on success, ``None`` when the model
        isn't indexed yet (silent skip — not an error). Caller owns
        the commit.
        """
        repo_value = (raw.model_huggingface_repo or "").lower()
        if not repo_value:
            return None

        stmt = (
            select(ModelRow)
            .where(ModelRow.huggingface_repo == repo_value)
            .limit(1)
        )
        model = (await session.execute(stmt)).scalar_one_or_none()
        if model is None:
            log.debug(
                "benchmark_unknown_model",
                repo=repo_value,
                benchmark=str(raw.benchmark),
            )
            return None

        score = BenchmarkScore(
            benchmark=raw.benchmark,
            score=raw.score,
            score_format=raw.score_format,
            source=raw.source,
            measured_at=raw.measured_at,
            notes=None,
        )
        repo = BenchmarkScoreRepository()
        row, _ = await repo.upsert(session, model.id, score)
        return row


__all__ = ["BenchmarkNormalizer"]
