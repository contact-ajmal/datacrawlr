"""Final-pass scoring after the rest of the enrichment chain runs.

Three scores in 0..100:

    metadata_quality_score
        Re-uses :func:`datacrawlr.normalization.quality.compute_quality_score`
        so the formula stays canonical. Now that license intelligence,
        refined modality, and additional ml_task values are in place the
        completeness component picks up more points.

    popularity_score
        log-scaled downloads + a citation bonus, normalised to 0..100.
        Sources with no downloads count fall back to 0 — they're just
        not popular yet.

    freshness_score
        How recently the source last updated the record. 100 for the
        current day, decaying linearly to 0 at 5 years.
"""

from __future__ import annotations

import math
from datetime import UTC, datetime
from typing import ClassVar

from datacrawlr.enrichment.pipeline import Enricher
from datacrawlr.models.dataset import Dataset
from datacrawlr.normalization.quality import compute_quality_score
from datacrawlr.utils.logger import get_logger

log = get_logger(__name__)

# Tunables
_FRESHNESS_HALF_DECAY_DAYS = 365 * 5  # zero after 5y
_POPULARITY_DOWNLOAD_REF = math.log10(1_000_000)  # 1M downloads → ~80
_CITATION_BONUS_PER = 1.5  # +1.5 pts per cited paper, capped


class QualityScorer(Enricher):
    """Compute final ``metadata_quality_score`` / ``popularity_score``
    / ``freshness_score`` once upstream enrichers have run."""

    name: ClassVar[str] = "quality_scorer"
    priority: ClassVar[int] = 40

    async def enrich(self, dataset: Dataset) -> Dataset:
        quality = compute_quality_score(dataset, issues=[])
        popularity = _popularity(dataset)
        freshness = _freshness(dataset)

        log.info(
            "quality_scored",
            slug=dataset.slug,
            quality=quality,
            popularity=popularity,
            freshness=freshness,
        )
        return dataset.model_copy(
            update={
                "metadata_quality_score": quality,
                "popularity_score": popularity,
                "freshness_score": freshness,
            }
        )


def _popularity(dataset: Dataset) -> float:
    """Log-scaled downloads + a citation bump, clamped to [0, 100]."""
    downloads = dataset.downloads_count or 0
    if downloads <= 0:
        download_score = 0.0
    else:
        # log10(downloads) / log10(1M) → 1.0 at 1M downloads, capped
        ratio = math.log10(max(1, downloads)) / _POPULARITY_DOWNLOAD_REF
        download_score = min(80.0, ratio * 80.0)

    citation_score = min(20.0, (dataset.citations_count or 0) * _CITATION_BONUS_PER)
    return round(min(100.0, download_score + citation_score), 2)


def _freshness(dataset: Dataset) -> float:
    """Linear decay over five years; missing ``updated_at`` → 0."""
    updated = dataset.updated_at
    if updated is None:
        return 0.0
    now = datetime.now(UTC)
    if updated.tzinfo is None:
        updated = updated.replace(tzinfo=UTC)
    age_days = max(0.0, (now - updated).total_seconds() / 86_400)
    if age_days >= _FRESHNESS_HALF_DECAY_DAYS:
        return 0.0
    return round(100.0 * (1 - age_days / _FRESHNESS_HALF_DECAY_DAYS), 2)


__all__ = ["QualityScorer"]
