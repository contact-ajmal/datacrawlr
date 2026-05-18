"""Enrichment pipeline.

After normalization the canonical ``Dataset`` is *correct* but thin —
license intelligence, ML-task classification, refined modality, and the
final quality / popularity / freshness scores all live in this layer.

Design:

    Enricher                immutable, stateless. Each takes a Dataset
                            and returns a (possibly new) Dataset with
                            its contributions applied.

    EnrichmentPipeline      orchestrates the chain in priority order.
                            One enricher failing must not break the
                            chain — we log + skip and feed the
                            *pre-failure* dataset into the next stage.

Enrichers are deterministic, side-effect-free with respect to anything
outside the returned Dataset, and safe to run in any order beyond their
priority ordering (lower priority first). The pipeline does not own a
session and does not touch the database — that's the orchestrating
Celery task's job.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import ClassVar

from datacrawlr.models.dataset import Dataset
from datacrawlr.utils.logger import get_logger

log = get_logger(__name__)


class Enricher(ABC):
    """Base class for one stage in the enrichment chain.

    Subclasses must declare ``name`` (used in logs + telemetry) and may
    override ``priority`` (lower runs first). Implementations should
    return a *new* Dataset rather than mutating ``dataset`` in place —
    Pydantic's ``model_copy(update=...)`` is the idiomatic shortcut.
    """

    name: ClassVar[str]
    priority: ClassVar[int] = 100

    @abstractmethod
    async def enrich(self, dataset: Dataset) -> Dataset:
        """Return ``dataset`` with this enricher's fields populated."""


class EnrichmentPipeline:
    """Run a list of enrichers in priority order, isolating failures."""

    def __init__(self, enrichers: list[Enricher]) -> None:
        # Stable sort so ties keep the caller's declared ordering.
        self._enrichers = sorted(enrichers, key=lambda e: e.priority)

    @property
    def enrichers(self) -> list[Enricher]:
        return list(self._enrichers)

    async def run(self, dataset: Dataset) -> Dataset:
        """Thread ``dataset`` through every enricher.

        If an individual enricher raises, the exception is logged and
        the chain continues with the *last successful* dataset state.
        """
        current = dataset
        for enricher in self._enrichers:
            try:
                current = await enricher.enrich(current)
            except Exception as exc:
                # Imported here to avoid pulling prometheus_client into
                # every enricher's import path.
                from datacrawlr.observability.metrics import (
                    enrichment_errors_total,
                )

                enrichment_errors_total.labels(enricher=enricher.name).inc()
                log.error(
                    "enricher_failed",
                    enricher=enricher.name,
                    dataset_id=getattr(current, "dataset_id", None),
                    slug=getattr(current, "slug", None),
                    error=str(exc),
                    error_type=type(exc).__name__,
                )
        return current


__all__ = ["Enricher", "EnrichmentPipeline"]
