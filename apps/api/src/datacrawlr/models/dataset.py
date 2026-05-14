"""Canonical Pydantic models for Datacrawlr.

The ``Dataset`` model is the single source of truth that every connector
normalizes to via its source-specific adapter. Field semantics are documented
in ``docs/02-backend-deployment-guide.md`` §1.2.

Notes:
    - ``Warning`` deliberately shadows the Python builtin within this module.
      Import as ``from datacrawlr.models.dataset import Warning as DatasetWarning``
      if you need to disambiguate at the call site.
    - ``created_at`` / ``updated_at`` reflect *source-reported* timestamps.
      ``indexed_at`` / ``last_seen_at`` are *our* timestamps.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, HttpUrl, StringConstraints

from datacrawlr.models.enums import AccessType, LicenseType, MLTask, Modality, WarningLevel

NonEmptyStr = Annotated[str, StringConstraints(min_length=1)]


class Creator(BaseModel):
    name: str
    affiliation: str | None = None
    orcid: str | None = None


class SchemaField(BaseModel):
    name: str
    type: str
    description: str | None = None
    nullable: bool = False


class Warning(BaseModel):
    level: WarningLevel
    title: str
    body: str


class Citation(BaseModel):
    title: str
    authors: list[str] = Field(default_factory=list)
    venue: str | None = None
    year: int | None = None
    url: str | None = None
    doi: str | None = None


class LicenseIntelligence(BaseModel):
    """Computed insights about the license terms (Phase 5 enrichment)."""

    commercial_use: bool | None = None
    attribution_required: bool | None = None
    redistribution_allowed: bool | None = None
    modification_allowed: bool | None = None
    risk_level: str  # 'low' | 'medium' | 'high' | 'unknown'
    notes: str | None = None


class Dataset(BaseModel):
    """Canonical dataset metadata.

    Every connector emits raw source JSON; the matching adapter in
    ``datacrawlr.normalization.adapters`` translates that JSON into one of
    these. Anything the search index, API, or frontend needs lives here.
    """

    model_config = ConfigDict(from_attributes=True, use_enum_values=True)

    # --- Identity ----------------------------------------------------------
    dataset_id: NonEmptyStr  # internal canonical ID (UUID rendered as string)
    slug: NonEmptyStr  # URL-safe identifier
    name: NonEmptyStr
    description: str  # 1-line summary
    long_description: str | None = None  # full markdown description

    # --- Source attribution ------------------------------------------------
    source_platform: NonEmptyStr  # 'huggingface', 'kaggle', ...
    source_url: HttpUrl  # canonical landing page on source
    source_native_id: NonEmptyStr  # ID on the source platform
    download_url: HttpUrl | None = None  # link to data; never used to download

    # --- Licensing & access ------------------------------------------------
    license: str | None = None  # raw license string from source
    license_type: LicenseType | None = None  # normalized
    license_intelligence: LicenseIntelligence | None = None
    access_type: AccessType  # 'public' | 'gated' | 'requires_auth' | 'restricted'

    # --- Citation & provenance ---------------------------------------------
    citation: str | None = None
    doi: str | None = None
    creators: list[Creator] = Field(default_factory=list)
    organization: str | None = None

    # --- Content classification --------------------------------------------
    tags: list[str] = Field(default_factory=list)
    modality: Modality
    ml_task: list[MLTask] = Field(default_factory=list)
    domain: list[str] = Field(default_factory=list)  # medical, finance, ...
    file_formats: list[str] = Field(default_factory=list)  # csv, parquet, json
    language: list[str] = Field(default_factory=list)  # ISO 639-1 codes
    geographic_scope: list[str] | None = None  # ISO 3166-1 codes

    # --- Size & shape ------------------------------------------------------
    size_bytes: int | None = None
    num_files: int | None = None
    num_rows: int | None = None
    # ``schema`` shadows BaseModel.schema (deprecated v1 alias for
    # model_json_schema). The field name is mandated by the canonical spec;
    # the warning is filtered in pytest config.
    schema: list[SchemaField] | None = None  # type: ignore[assignment]

    # --- Temporal ----------------------------------------------------------
    created_at: datetime | None = None  # source-reported creation
    updated_at: datetime | None = None  # source-reported update
    indexed_at: datetime  # when we first indexed
    last_seen_at: datetime  # last successful re-fetch

    # --- Versioning --------------------------------------------------------
    version: str | None = None
    update_frequency: str | None = None  # 'daily', 'weekly', ...

    # --- Discovery signals -------------------------------------------------
    api_available: bool = False
    benchmark_available: bool = False
    checksum: str | None = None

    # --- Quality & enrichment (computed) -----------------------------------
    metadata_quality_score: float = 0.0  # 0-100
    popularity_score: float = 0.0  # 0-100
    freshness_score: float = 0.0  # 0-100
    citations_count: int = 0
    downloads_count: int | None = None
    embedding: list[float] | None = None  # 384-dim (BAAI/bge-small-en-v1.5)
    embedding_model_version: str | None = None  # which model produced ``embedding``

    # --- AI enrichment (computed) ------------------------------------------
    ai_summary: str | None = None
    ai_insights: list[str] | None = None
    warnings: list[Warning] = Field(default_factory=list)

    # --- Lineage -----------------------------------------------------------
    derived_from: list[str] = Field(default_factory=list)  # dataset_ids
    related_to: list[str] = Field(default_factory=list)  # dataset_ids
