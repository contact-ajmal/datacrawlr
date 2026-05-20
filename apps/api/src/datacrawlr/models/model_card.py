"""Canonical Pydantic schema for the Model entity.

Models live alongside datasets as a top-level resource. The shape mirrors
:mod:`datacrawlr.models.dataset` everywhere it can — identity, source
attribution, licensing, AI enrichment, embeddings — so the surrounding
infrastructure (enrichment pipeline, OpenSearch indexer, repository
diffing) can be reused with one extra registration line.

Compliance principle (same as datasets): METADATA ONLY. We track names,
parameter counts, license text, pricing, and benchmark *scores*. We
NEVER mirror weights, NEVER scrape behind gated access, and ALWAYS
link to the original source page.

The class name ``Model`` collides with Pydantic's own usage of the
word but stays inside this module under that name because (a) the
canonical noun matches the spec and (b) we set
``protected_namespaces = ()`` on the model_config so fields like
``model_type`` / ``model_family`` don't trip Pydantic's
``model_*`` reservation. Import as
``from datacrawlr.models.model_card import Model as ModelCard`` if you
need to disambiguate at a call site.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, HttpUrl, StringConstraints

from datacrawlr.models.dataset import (
    Creator,
    LicenseIntelligence,
    Warning,
)
from datacrawlr.models.enums import (
    AccessType,
    BenchmarkName,
    BenchmarkSource,
    LicenseType,
    Modality,
    ModelAccessType,
    ModelSourcePlatform,
)

NonEmptyStr = Annotated[str, StringConstraints(min_length=1)]


class ModelPricing(BaseModel):
    """Per-token (or per-request) pricing for a commercial-API model.

    Numbers are USD; ``None`` means the dimension isn't billed (a free
    open-weights model has every field ``None``). ``per_million``
    flags the input/output rates as $/Mtok so we don't have to do unit
    arithmetic at the call site.
    """

    model_config = ConfigDict(use_enum_values=True)

    input_per_million_usd: float | None = None
    output_per_million_usd: float | None = None
    cached_input_per_million_usd: float | None = None
    image_per_image_usd: float | None = None
    audio_per_minute_usd: float | None = None
    request_per_million_usd: float | None = None
    currency: str = "USD"
    effective_at: datetime | None = None
    source_url: HttpUrl | None = None


class BenchmarkScore(BaseModel):
    """One reported score for one ``(model, benchmark)`` pair.

    The same model can carry multiple rows for the same benchmark when
    sourced from different harnesses (vendor-reported vs leaderboard) —
    the storage layer uniques on ``(model, benchmark, source)`` to keep
    every report addressable.

    ``score_format`` describes the numeric scale so the UI can render
    appropriate units (``%`` vs ``pass@1`` vs raw Elo).
    """

    model_config = ConfigDict(use_enum_values=True)

    benchmark: BenchmarkName
    score: float
    score_format: str = Field(
        default="percent",
        description="One of 'percent' | 'pass-at-1' | 'elo' | 'raw'.",
    )
    rank: int | None = None
    measured_at: datetime | None = None
    source: BenchmarkSource
    notes: str | None = None


class Model(BaseModel):
    """Canonical model metadata.

    Field semantics mirror :class:`~datacrawlr.models.dataset.Dataset`
    everywhere a one-to-one analogue exists; the model-specific
    fields cluster around architecture (``parameters``, ``context_window``,
    ``architecture``), provenance (``base_model_slug``, ``training_data``),
    pricing (``pricing``), and benchmark performance (``benchmark_scores``).

    ``model_config.protected_namespaces`` is emptied because Pydantic
    reserves attributes starting with ``model_`` and the model-domain
    fields (``model_type``, ``model_family``, ``model_card_url``)
    legitimately need that prefix.
    """

    model_config = ConfigDict(
        from_attributes=True,
        use_enum_values=True,
        protected_namespaces=(),
    )

    # --- Identity ---------------------------------------------------------
    model_id: NonEmptyStr  # internal UUID as string
    slug: NonEmptyStr  # URL-safe identifier (e.g. "anthropic-claude-haiku-4-5")
    name: NonEmptyStr  # display name (e.g. "Claude Haiku 4.5")
    description: str  # 1-line summary
    long_description: str | None = None  # markdown body for detail page

    # --- Source attribution ----------------------------------------------
    source_platform: ModelSourcePlatform
    source_url: HttpUrl  # canonical landing page
    source_native_id: NonEmptyStr  # ID on the upstream registry
    model_card_url: HttpUrl | None = None  # link to a model card / spec doc

    # --- Licensing & access ----------------------------------------------
    license: str | None = None  # raw license text from the source
    license_type: LicenseType | None = None  # normalized class
    license_intelligence: LicenseIntelligence | None = None  # computed insight
    access_type: AccessType = AccessType.PUBLIC  # gating on the *metadata*
    model_access: ModelAccessType  # gating on the *weights* / model itself

    # --- Provenance + authorship -----------------------------------------
    creators: list[Creator] = Field(default_factory=list)
    organization: str | None = None  # vendor or research org
    citation: str | None = None
    doi: str | None = None
    paper_url: HttpUrl | None = None

    # --- Classification ---------------------------------------------------
    tags: list[str] = Field(default_factory=list)
    model_type: str | None = None  # "llm" | "vlm" | "embedding" | "stt" | ...
    model_family: str | None = None  # "claude" | "gpt" | "llama" | "qwen" | ...
    modalities_input: list[Modality] = Field(default_factory=list)
    modalities_output: list[Modality] = Field(default_factory=list)
    languages: list[str] = Field(default_factory=list)  # ISO 639-1

    # --- Architecture -----------------------------------------------------
    parameters: int | None = None  # total params; None when undisclosed
    active_parameters: int | None = None  # MoE active count
    context_window: int | None = None  # input tokens
    max_output_tokens: int | None = None
    architecture: str | None = None  # "transformer-decoder", "moe", ...
    quantizations: list[str] = Field(default_factory=list)  # ["fp16", "int8"]

    # --- Lineage ---------------------------------------------------------
    base_model_slug: str | None = None  # parent / pre-finetune model
    trained_on_dataset_slugs: list[str] = Field(default_factory=list)
    finetuned_on_dataset_slugs: list[str] = Field(default_factory=list)
    # Canonical HuggingFace repo id (``"meta-llama/Llama-3.3-70B-Instruct"``).
    # Lets the dedup layer collapse the same model across providers — it's
    # the strongest cross-source key we have when an open-weights model
    # is also exposed via an inference API.
    huggingface_repo: str | None = None

    # --- Commercial pricing ----------------------------------------------
    pricing: ModelPricing | None = None
    # Convenience boolean — True when the model has a $0/token tier
    # (OpenRouter ``:free`` suffix, HF inference-API free model, etc).
    # The price still lives on :attr:`pricing` set to all-zero; this
    # flag exists so the UI can chip the row without dereferencing.
    free_tier_available: bool = False

    # --- Performance -----------------------------------------------------
    benchmark_scores: list[BenchmarkScore] = Field(default_factory=list)
    # Aggregated, computed in the enrichment phase. 0-100, weighted
    # across the trusted leaderboards. ``composite_rank`` is the
    # nightly batch result — 1 = best — so a freshly-indexed model
    # gets a score immediately and a rank on the next nightly tick.
    composite_score: float | None = None
    composite_rank: int | None = None
    arena_elo: int | None = None

    # --- Temporal --------------------------------------------------------
    released_at: datetime | None = None  # source-reported release / publish
    created_at: datetime | None = None  # source-reported creation
    updated_at: datetime | None = None  # source-reported update
    indexed_at: datetime  # our first index
    last_seen_at: datetime  # last successful re-fetch

    # --- Versioning ------------------------------------------------------
    version: str | None = None
    deprecated: bool = False
    deprecation_notice: str | None = None

    # --- Quality & enrichment (computed) ---------------------------------
    metadata_quality_score: float = 0.0  # 0-100
    popularity_score: float = 0.0  # 0-100
    freshness_score: float = 0.0  # 0-100
    downloads_count: int | None = None  # HF / OpenRouter monthly count
    likes_count: int | None = None  # HF likes
    embedding: list[float] | None = None  # 384-dim (BAAI/bge-small-en-v1.5)
    embedding_model_version: str | None = None

    # --- AI enrichment (computed) ----------------------------------------
    ai_summary: str | None = None
    ai_insights: list[str] | None = None
    warnings: list[Warning] = Field(default_factory=list)


__all__ = [
    "BenchmarkScore",
    "Model",
    "ModelPricing",
]
