"""Quality scorer for the Model index.

Mirrors the dataset-side :class:`QualityScorer` in spirit but uses a
model-shaped checklist: parameters declared, context window known,
license present, at least one benchmark score, pricing or
open-weights flag, model card body, organization, and training-data
citations. Each contribution is small enough that no single missing
field tanks the score; the sum maxes at 100 by construction.

Pure function — never touches the DB. The orchestrating task is
responsible for loading the benchmark scores onto
:attr:`Model.benchmark_scores` before invoking the pipeline, so the
scorer sees the same view the AI summary stage does.
"""

from __future__ import annotations

from typing import ClassVar

from datacrawlr.enrichment.model_pipeline import ModelEnricher
from datacrawlr.models.model_card import Model
from datacrawlr.utils.logger import get_logger

log = get_logger(__name__)


# Editorial weights — sum to 100 when every box is checked. Easy to
# tune; the only invariant the pipeline relies on is the 0-100 range.
_HAS_PARAMETERS = 10
_HAS_CONTEXT_WINDOW = 10
_HAS_LICENSE = 15
_HAS_ONE_BENCHMARK = 20
_HAS_THREE_BENCHMARKS = 10  # additional, layered on top of the 20
_HAS_PRICING_OR_WEIGHTS = 10
_HAS_LONG_DESCRIPTION = 10
_LONG_DESCRIPTION_MIN_CHARS = 500
_HAS_ORGANIZATION = 5
_HAS_TRAINING_DATA = 10


class ModelQualityScorer(ModelEnricher):
    """Set ``metadata_quality_score`` (0-100) from completeness signals."""

    name: ClassVar[str] = "model_quality_scorer"
    priority: ClassVar[int] = 70

    async def enrich(self, model: Model) -> Model:
        score = _compute(model)
        if score == model.metadata_quality_score:
            return model
        log.info(
            "model_quality_scored",
            slug=model.slug,
            score=score,
            previous=model.metadata_quality_score,
        )
        return model.model_copy(update={"metadata_quality_score": score})


def _compute(model: Model) -> float:
    score = 0.0
    if model.parameters and model.parameters > 0:
        score += _HAS_PARAMETERS
    if model.context_window and model.context_window > 0:
        score += _HAS_CONTEXT_WINDOW

    license_text = (model.license or "").strip().lower()
    license_type = str(model.license_type or "").strip().lower()
    has_real_license = bool(license_text or license_type) and license_type != "unknown"
    if has_real_license:
        score += _HAS_LICENSE

    n_benchmarks = len(model.benchmark_scores or [])
    if n_benchmarks >= 1:
        score += _HAS_ONE_BENCHMARK
    if n_benchmarks >= 3:
        score += _HAS_THREE_BENCHMARKS

    # Pricing OR open-weights flag — both count because they answer
    # "can I actually use this model?" from opposite sides of the
    # commercial / open divide.
    has_pricing = model.pricing is not None and (
        (model.pricing.input_per_million_usd or 0) > 0
        or (model.pricing.output_per_million_usd or 0) > 0
        or model.free_tier_available
    )
    has_weights = str(model.model_access or "").startswith("open")
    if has_pricing or has_weights:
        score += _HAS_PRICING_OR_WEIGHTS

    if (
        model.long_description
        and len(model.long_description) >= _LONG_DESCRIPTION_MIN_CHARS
    ):
        score += _HAS_LONG_DESCRIPTION

    if model.organization:
        score += _HAS_ORGANIZATION

    if model.trained_on_dataset_slugs or model.finetuned_on_dataset_slugs:
        score += _HAS_TRAINING_DATA

    return round(min(100.0, max(0.0, score)), 2)


__all__ = ["ModelQualityScorer"]
