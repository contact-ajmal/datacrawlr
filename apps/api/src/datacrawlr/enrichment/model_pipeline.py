"""Model-side enrichment pipeline.

Parallel to :mod:`datacrawlr.enrichment.pipeline` for the Model
index lane. We don't reuse the dataset ``Enricher`` ABC because its
signature pins to :class:`Dataset` — Model and Dataset diverge on
enough fields that a single generic chain would just push the
discriminator into every enricher anyway.

Same isolation semantics as the dataset chain: a stage that raises
is logged + skipped; the next stage receives the *last successful*
Model state. The pipeline owns no session and doesn't touch the
database — that's the orchestrating Celery task's job.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import ClassVar

from datacrawlr.models.model_card import Model
from datacrawlr.utils.logger import get_logger

log = get_logger(__name__)


class ModelEnricher(ABC):
    """Base class for one stage in the model enrichment chain."""

    name: ClassVar[str]
    priority: ClassVar[int] = 100

    @abstractmethod
    async def enrich(self, model: Model) -> Model:
        """Return ``model`` with this enricher's contributions applied."""


class ModelEnrichmentPipeline:
    """Run a list of model enrichers in priority order, isolating failures."""

    def __init__(self, enrichers: list[ModelEnricher]) -> None:
        # Stable sort so ties keep the caller's declared ordering.
        self._enrichers = sorted(enrichers, key=lambda e: e.priority)

    @property
    def enrichers(self) -> list[ModelEnricher]:
        return list(self._enrichers)

    async def run(self, model: Model) -> Model:
        current = model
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
                    "model_enricher_failed",
                    enricher=enricher.name,
                    model_id=getattr(current, "model_id", None),
                    slug=getattr(current, "slug", None),
                    error=str(exc),
                    error_type=type(exc).__name__,
                )
        return current


__all__ = ["ModelEnricher", "ModelEnrichmentPipeline"]
