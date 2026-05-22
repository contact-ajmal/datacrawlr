"""Public response schemas for the /v1/models endpoints.

The wire shape matches ``apps/web/lib/types.ts::Model`` — every field
is serialised camelCase via the project's ``to_camel`` alias
generator, snake_case stays inside Python.

A canonical :class:`~datacrawlr.models.orm.ModelRow` carries the
full set of columns the index needs for filtering and ranking. The
:meth:`ModelResponse.from_row` projection trims that to the surface
the frontend reads.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel

from datacrawlr.models.dataset import Creator
from datacrawlr.models.dataset import Warning as ModelWarning
from datacrawlr.models.enums import LicenseType, ModelAccessType
from datacrawlr.models.orm import BenchmarkScoreRow, ModelRow


def _camel_config() -> ConfigDict:
    return ConfigDict(
        alias_generator=to_camel,
        populate_by_name=True,
        from_attributes=True,
        protected_namespaces=(),
    )


# --------------------------------------------------------------------------
# Pricing
# --------------------------------------------------------------------------


class ModelPricingResponse(BaseModel):
    """Per-million-token pricing, matching ``types.ts::ModelPricing``.

    The wire shape names match the frontend's expectation
    (``inputPerMillionTokens`` etc) even though the ORM/Pydantic
    layer stores them as ``input_per_million_usd``. The
    :meth:`from_row` projector handles the rename.
    """

    model_config = _camel_config()

    input_per_million_tokens: float | None = Field(default=None, alias="inputPerMillionTokens")
    output_per_million_tokens: float | None = Field(default=None, alias="outputPerMillionTokens")
    cached_input_per_million_tokens: float | None = Field(
        default=None, alias="cachedInputPerMillionTokens"
    )
    image_per_million: float | None = Field(default=None, alias="imagePerMillion")
    provider: str = ""
    currency: str = "USD"
    free_tier_available: bool = False
    free_tier_notes: str | None = None


# --------------------------------------------------------------------------
# Benchmark score
# --------------------------------------------------------------------------


class BenchmarkScoreResponse(BaseModel):
    """One scored benchmark row attached to a model."""

    model_config = _camel_config()

    benchmark: str
    score: float
    score_format: str = "percent"
    rank: int | None = None
    measured_at: datetime | None = None
    source: str
    notes: str | None = None


# --------------------------------------------------------------------------
# Model
# --------------------------------------------------------------------------


class ModelResponse(BaseModel):
    """Wire shape mirroring ``apps/web/lib/types.ts::Model``."""

    model_config = _camel_config()

    model_id: str
    slug: str
    name: str
    short_description: str
    long_description: str | None = None
    source_platform: str
    source_url: str
    huggingface_repo: str | None = None
    paper_url: str | None = None
    blog_url: str | None = None
    architecture: str | None = None
    parameters: int | None = None
    active_parameters: int | None = None
    context_window: int | None = None
    max_output_tokens: int | None = None
    modalities_input: list[str] = []
    modalities_output: list[str] = []
    languages: list[str] = []
    creators: list[Creator] = []
    organization: str | None = None
    base_model: str | None = None
    trained_on_dataset_slugs: list[str] = []
    finetuned_on_dataset_slugs: list[str] = []
    released_at: datetime | None = None
    last_updated: datetime | None = None
    access_type: str
    license: str | None = None
    license_type: str
    license_intelligence: dict[str, Any] | None = None
    commercial_use_allowed: bool | None = None
    weights_available: bool
    weights_url: str | None = None
    pricing: ModelPricingResponse | None = None
    benchmark_scores: list[BenchmarkScoreResponse] = []
    composite_score: float | None = None
    composite_rank: int | None = None
    downloads_count: int | None = None
    likes_count: int | None = None
    popularity_score: float = 0.0
    quality_score: float = 0.0
    freshness_score: float = 0.0
    ai_summary: str | None = None
    ai_insights: list[str] = []
    warnings: list[ModelWarning] = []
    tags: list[str] = []
    indexed_at: datetime
    last_seen_at: datetime

    @classmethod
    def from_row(
        cls,
        row: ModelRow,
        *,
        benchmark_rows: list[BenchmarkScoreRow] | None = None,
    ) -> ModelResponse:
        """Project a :class:`ModelRow` (plus optional benchmark rows)
        onto the public wire shape.

        ``benchmark_scores`` are loaded by the caller and attached
        via the keyword arg — the endpoint level decides whether the
        per-model detail or a leaner list-view shape is needed.
        """
        platform = (
            row.source_platform.value
            if hasattr(row.source_platform, "value")
            else str(row.source_platform)
        )
        access = (
            row.model_access.value
            if hasattr(row.model_access, "value")
            else str(row.model_access)
        )
        license_type = (
            row.license_type.value
            if row.license_type is not None
            and hasattr(row.license_type, "value")
            else (row.license_type or LicenseType.UNKNOWN.value)
        )
        weights_available = access in {
            ModelAccessType.OPEN_WEIGHTS.value,
            ModelAccessType.OPEN_SOURCE.value,
        }
        pricing = _build_pricing(row, platform=platform)
        creators = [
            Creator.model_validate(c) if isinstance(c, dict) else c
            for c in (row.creators or [])
        ]
        warnings = [
            ModelWarning.model_validate(w) if isinstance(w, dict) else w
            for w in (row.warnings or [])
        ]
        bench = [
            BenchmarkScoreResponse.model_validate(
                {
                    "benchmark": (
                        b.benchmark.value
                        if hasattr(b.benchmark, "value")
                        else str(b.benchmark)
                    ),
                    "score": float(b.score),
                    "score_format": b.score_format,
                    "rank": b.rank,
                    "measured_at": b.measured_at,
                    "source": (
                        b.source.value
                        if hasattr(b.source, "value")
                        else str(b.source)
                    ),
                    "notes": b.notes,
                }
            )
            for b in (benchmark_rows or [])
        ]
        commercial_use: bool | None = None
        if isinstance(row.license_intelligence, dict):
            commercial_use = row.license_intelligence.get("commercial_use")

        return cls.model_validate(
            {
                "model_id": str(row.id),
                "slug": row.slug,
                "name": row.name,
                "short_description": row.description or "",
                "long_description": row.long_description,
                "source_platform": platform,
                "source_url": row.source_url,
                "huggingface_repo": row.huggingface_repo,
                "paper_url": row.paper_url,
                "architecture": row.architecture,
                "parameters": row.parameters,
                "active_parameters": row.active_parameters,
                "context_window": row.context_window,
                "max_output_tokens": row.max_output_tokens,
                "modalities_input": list(row.modalities_input or []),
                "modalities_output": list(row.modalities_output or []),
                "languages": list(row.languages or []),
                "creators": creators,
                "organization": row.organization,
                "base_model": row.base_model_slug,
                "trained_on_dataset_slugs": list(
                    row.trained_on_dataset_slugs or []
                ),
                "finetuned_on_dataset_slugs": list(
                    row.finetuned_on_dataset_slugs or []
                ),
                "released_at": row.released_at,
                "last_updated": row.updated_at,
                "access_type": access,
                "license": row.license,
                "license_type": license_type,
                "license_intelligence": row.license_intelligence,
                "commercial_use_allowed": commercial_use,
                "weights_available": weights_available,
                "pricing": pricing,
                "benchmark_scores": bench,
                "composite_score": row.composite_score,
                "composite_rank": row.composite_rank,
                "downloads_count": row.downloads_count,
                "likes_count": row.likes_count,
                "popularity_score": float(row.popularity_score or 0.0),
                "quality_score": float(row.metadata_quality_score or 0.0),
                "freshness_score": float(row.freshness_score or 0.0),
                "ai_summary": row.ai_summary,
                "ai_insights": list(row.ai_insights or []),
                "warnings": warnings,
                "tags": list(row.tags or []),
                "indexed_at": row.indexed_at,
                "last_seen_at": row.last_seen_at,
            }
        )


def _build_pricing(
    row: ModelRow, *, platform: str
) -> ModelPricingResponse | None:
    """Translate ``ModelRow.pricing`` JSONB into the wire shape.

    The ORM stores ``input_per_million_usd`` / ``output_per_million_usd``;
    the frontend type renames those to ``inputPerMillionTokens``.
    Camera also gets ``provider`` (defaults to the model's source
    platform) and a `freeTierAvailable` mirror for convenience.
    """
    if row.pricing is None and not row.free_tier_available:
        return None
    pricing = row.pricing or {}
    return ModelPricingResponse.model_validate(
        {
            "input_per_million_tokens": pricing.get("input_per_million_usd"),
            "output_per_million_tokens": pricing.get(
                "output_per_million_usd"
            ),
            "cached_input_per_million_tokens": pricing.get(
                "cached_input_per_million_usd"
            ),
            "image_per_million": pricing.get("image_per_image_usd"),
            "provider": platform,
            "currency": pricing.get("currency") or "USD",
            "free_tier_available": bool(row.free_tier_available),
            "free_tier_notes": pricing.get("free_tier_notes"),
        }
    )


# --------------------------------------------------------------------------
# Aggregate wire shapes
# --------------------------------------------------------------------------


class ModelListResponse(BaseModel):
    """``{items, total}`` shape the /v1/models list endpoint returns."""

    model_config = _camel_config()

    items: list[ModelResponse] = []
    total: int = 0


class LeaderboardEntryResponse(BaseModel):
    """One row in /v1/models/leaderboard."""

    model_config = _camel_config()

    rank: int
    model: ModelResponse
    score: float
    score_format: str = "percent"
    rank_delta: int | None = None


class LeaderboardResponse(BaseModel):
    """Reply to /v1/models/leaderboard."""

    model_config = _camel_config()

    items: list[LeaderboardEntryResponse] = []


class TopBenchmarkStat(BaseModel):
    """One row of the ``topBenchmarks`` aggregate on /v1/stats/models."""

    model_config = _camel_config()

    benchmark: str
    median_score: float
    top_score: float


class ModelStatsResponse(BaseModel):
    """Reply to /v1/stats/models."""

    model_config = _camel_config()

    total_models: int = 0
    by_access_type: dict[str, int] = {}
    by_organization: dict[str, int] = {}
    top_benchmarks: list[TopBenchmarkStat] = []
    last_updated_at: datetime | None = None


class ModelTrainingLinkResponse(BaseModel):
    """One row of /v1/datasets/{slug}/models — reverse lineage view."""

    model_config = _camel_config()

    model_slug: str
    model_name: str
    organization: str | None = None
    relation: str
    confidence: str
    composite_score: float | None = None
    access_type: str


class ModelTrainingLinksResponse(BaseModel):
    """``{items}`` envelope for the reverse-lineage endpoint."""

    model_config = _camel_config()

    items: list[ModelTrainingLinkResponse] = []


class CrossSearchResponse(BaseModel):
    """Combined dataset + model suggestion payload."""

    model_config = _camel_config()

    datasets: list[Any] = []
    models: list[ModelResponse] = []


__all__ = [
    "BenchmarkScoreResponse",
    "CrossSearchResponse",
    "LeaderboardEntryResponse",
    "LeaderboardResponse",
    "ModelListResponse",
    "ModelPricingResponse",
    "ModelResponse",
    "ModelStatsResponse",
    "ModelTrainingLinkResponse",
    "ModelTrainingLinksResponse",
    "TopBenchmarkStat",
]
