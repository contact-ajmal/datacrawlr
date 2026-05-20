"""SQLAlchemy ORM models that mirror the canonical Pydantic schema.

The public surface (column names, field types, enum values) deliberately
matches ``datacrawlr.models.dataset`` so that ``Dataset.model_validate(row)``
works without translation.

PostgreSQL-specific types are used throughout: JSONB for nested objects,
ARRAY for repeated scalars, ENUM for closed-set strings, and pgvector's
``Vector`` for the dense embedding.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    func,
)
from sqlalchemy import (
    Enum as SAEnum,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from datacrawlr.db.base import Base, TimestampMixin, UUIDPrimaryKeyMixin
from datacrawlr.models.enums import (
    AccessType,
    BenchmarkName,
    BenchmarkSource,
    EdgeKind,
    LicenseType,
    MLTask,
    Modality,
    ModelAccessType,
    ModelRelationKind,
    ModelSourcePlatform,
    SourcePlatform,
)

#: Dense embedding dimensionality.
#:
#: Bumping this requires an Alembic migration that drops the HNSW index,
#: ALTERs the column to ``vector(N)`` (with ``USING NULL`` since old
#: vectors aren't dimension-compatible), and re-creates the index. After
#: the migration, run ``datacrawlr recompute-embeddings`` to populate.
EMBEDDING_DIM = 384

# Reusable enum types — naming them keeps the generated PostgreSQL type
# names stable across migrations.
_modality_enum = SAEnum(Modality, name="modality", values_callable=lambda e: [m.value for m in e])
_ml_task_enum = SAEnum(MLTask, name="ml_task", values_callable=lambda e: [m.value for m in e])
_license_type_enum = SAEnum(
    LicenseType, name="license_type", values_callable=lambda e: [m.value for m in e]
)
_access_type_enum = SAEnum(
    AccessType, name="access_type", values_callable=lambda e: [m.value for m in e]
)
_source_platform_enum = SAEnum(
    SourcePlatform, name="source_platform", values_callable=lambda e: [m.value for m in e]
)
_edge_kind_enum = SAEnum(EdgeKind, name="edge_kind", values_callable=lambda e: [m.value for m in e])

# Model-side enums. ``model_source_platform`` is a *separate* type from
# ``source_platform`` even though several values overlap — the model
# index and the dataset index evolve independently, and Postgres-level
# coupling would force lockstep migrations forever.
_model_source_platform_enum = SAEnum(
    ModelSourcePlatform,
    name="model_source_platform",
    values_callable=lambda e: [m.value for m in e],
)
_model_access_type_enum = SAEnum(
    ModelAccessType,
    name="model_access_type",
    values_callable=lambda e: [m.value for m in e],
)
_benchmark_name_enum = SAEnum(
    BenchmarkName,
    name="benchmark_name",
    values_callable=lambda e: [m.value for m in e],
)
_benchmark_source_enum = SAEnum(
    BenchmarkSource,
    name="benchmark_source",
    values_callable=lambda e: [m.value for m in e],
)
_model_relation_kind_enum = SAEnum(
    ModelRelationKind,
    name="model_relation_kind",
    values_callable=lambda e: [m.value for m in e],
)


class DatasetRow(UUIDPrimaryKeyMixin, Base):
    """One row per canonical dataset. Mirrors ``models.dataset.Dataset``."""

    __tablename__ = "datasets"

    # --- Identity ----------------------------------------------------------
    slug: Mapped[str] = mapped_column(String(255), nullable=False, unique=True)
    name: Mapped[str] = mapped_column(String(512), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    long_description: Mapped[str | None] = mapped_column(Text, nullable=True)

    # --- Source attribution ------------------------------------------------
    source_platform: Mapped[str] = mapped_column(String(64), nullable=False)
    source_url: Mapped[str] = mapped_column(Text, nullable=False)
    source_native_id: Mapped[str] = mapped_column(String(512), nullable=False)
    download_url: Mapped[str | None] = mapped_column(Text, nullable=True)

    # --- Licensing & access ------------------------------------------------
    license: Mapped[str | None] = mapped_column(String(255), nullable=True)
    license_type: Mapped[LicenseType | None] = mapped_column(_license_type_enum, nullable=True)
    license_intelligence: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    access_type: Mapped[AccessType] = mapped_column(_access_type_enum, nullable=False)

    # --- Citation & provenance ---------------------------------------------
    citation: Mapped[str | None] = mapped_column(Text, nullable=True)
    doi: Mapped[str | None] = mapped_column(String(255), nullable=True)
    creators: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, nullable=False, default=list, server_default="[]"
    )
    organization: Mapped[str | None] = mapped_column(String(255), nullable=True)

    # --- Content classification --------------------------------------------
    tags: Mapped[list[str]] = mapped_column(
        ARRAY(String), nullable=False, default=list, server_default="{}"
    )
    modality: Mapped[Modality] = mapped_column(_modality_enum, nullable=False)
    ml_task: Mapped[list[MLTask]] = mapped_column(
        ARRAY(_ml_task_enum), nullable=False, default=list, server_default="{}"
    )
    domain: Mapped[list[str]] = mapped_column(
        ARRAY(String), nullable=False, default=list, server_default="{}"
    )
    file_formats: Mapped[list[str]] = mapped_column(
        ARRAY(String), nullable=False, default=list, server_default="{}"
    )
    language: Mapped[list[str]] = mapped_column(
        ARRAY(String), nullable=False, default=list, server_default="{}"
    )
    geographic_scope: Mapped[list[str] | None] = mapped_column(ARRAY(String), nullable=True)

    # --- Size & shape ------------------------------------------------------
    # ``size_bytes``, ``num_rows`` and ``downloads_count`` outgrow int32 in
    # practice (many datasets are >2 GB; downloads can exceed 4 B over a
    # dataset's lifetime). ``num_files`` and ``citations_count`` are small.
    size_bytes: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    num_files: Mapped[int | None] = mapped_column(Integer, nullable=True)
    num_rows: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    schema: Mapped[list[dict[str, Any]] | None] = mapped_column(JSONB, nullable=True)

    # --- Temporal (source-reported, not row audit) -------------------------
    created_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    indexed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    # --- Versioning --------------------------------------------------------
    version: Mapped[str | None] = mapped_column(String(64), nullable=True)
    update_frequency: Mapped[str | None] = mapped_column(String(64), nullable=True)

    # --- Discovery signals -------------------------------------------------
    api_available: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    benchmark_available: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    checksum: Mapped[str | None] = mapped_column(String(255), nullable=True)

    # --- Quality & enrichment (computed) -----------------------------------
    metadata_quality_score: Mapped[float] = mapped_column(
        Float, nullable=False, default=0.0, server_default="0"
    )
    popularity_score: Mapped[float] = mapped_column(
        Float, nullable=False, default=0.0, server_default="0"
    )
    freshness_score: Mapped[float] = mapped_column(
        Float, nullable=False, default=0.0, server_default="0"
    )
    citations_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    downloads_count: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    embedding: Mapped[list[float] | None] = mapped_column(Vector(EMBEDDING_DIM), nullable=True)
    embedding_model_version: Mapped[str | None] = mapped_column(String(255), nullable=True)

    # --- AI enrichment (computed) ------------------------------------------
    ai_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    ai_insights: Mapped[list[str] | None] = mapped_column(JSONB, nullable=True)
    warnings: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, nullable=False, default=list, server_default="[]"
    )

    # --- Lineage -----------------------------------------------------------
    derived_from: Mapped[list[str]] = mapped_column(
        ARRAY(String), nullable=False, default=list, server_default="{}"
    )
    related_to: Mapped[list[str]] = mapped_column(
        ARRAY(String), nullable=False, default=list, server_default="{}"
    )

    __table_args__ = (
        UniqueConstraint("source_platform", "source_native_id", name="uq_dataset_source_native"),
        Index("ix_datasets_source_platform", "source_platform"),
        Index("ix_datasets_doi", "doi"),
        Index("ix_datasets_created_at", "created_at"),
        Index("ix_datasets_updated_at", "updated_at"),
        Index("ix_datasets_popularity_score", "popularity_score"),
    )

    @property
    def dataset_id(self) -> str:
        """String form of the row's UUID id; matches the Pydantic field."""
        return str(self.id)


class DatasetSourceLink(UUIDPrimaryKeyMixin, Base):
    """One row per (canonical-dataset, upstream-source) association.

    The denormalized ``source_platform`` / ``source_native_id`` / ``source_url``
    columns on :class:`DatasetRow` mirror the *primary* link's values for
    query speed; this table is the source of truth for *all* sources a
    dataset is known at.

    Invariants:
        - ``(source_platform, source_native_id)`` is globally unique — a
          given upstream record always resolves to exactly one canonical
          dataset.
        - At most one row per ``dataset_id`` has ``is_primary = TRUE``;
          enforced by a partial unique index in the migration.

    ``merged_from`` captures provenance for re-deduplication: when a
    dedup pass re-targets a link from one canonical dataset to another,
    we record the prior ``dataset_id`` here so the audit trail survives.
    """

    __tablename__ = "dataset_source_links"

    dataset_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("datasets.id", ondelete="CASCADE"),
        nullable=False,
    )
    source_platform: Mapped[str] = mapped_column(String(64), nullable=False)
    source_native_id: Mapped[str] = mapped_column(String(512), nullable=False)
    source_url: Mapped[str] = mapped_column(Text, nullable=False)
    is_primary: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    discovered_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )
    merged_from: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        nullable=True,
    )

    __table_args__ = (
        UniqueConstraint(
            "source_platform",
            "source_native_id",
            name="uq_dataset_source_link_native",
        ),
        Index("ix_dataset_source_links_dataset_id", "dataset_id"),
        Index("ix_dataset_source_links_platform", "source_platform"),
    )


class SourceRow(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Configured upstream sources (one per registered connector instance)."""

    __tablename__ = "sources"

    name: Mapped[str] = mapped_column(String(255), nullable=False, unique=True)
    platform: Mapped[SourcePlatform] = mapped_column(_source_platform_enum, nullable=False)
    base_url: Mapped[str] = mapped_column(Text, nullable=False)
    refresh_cadence_seconds: Mapped[int] = mapped_column(
        Integer, nullable=False, default=86_400, server_default="86400"
    )
    rate_limit_rps: Mapped[float] = mapped_column(
        Float, nullable=False, default=2.0, server_default="2"
    )
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_success_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    total_datasets: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="active", server_default="active"
    )
    config: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default="{}"
    )
    # What the source feeds — 'datasets' (historic default), 'models'
    # (HF/OpenRouter model registries), or 'benchmarks' (leaderboards
    # we only consume scores from). Stored as a plain string rather
    # than a Postgres enum so adding a new kind later doesn't require
    # an ALTER TYPE migration.
    kind: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default="datasets",
        server_default="datasets",
    )

    __table_args__ = (
        Index("ix_sources_platform", "platform"),
        Index("ix_sources_kind", "kind"),
    )


class CrawlLogRow(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """One row per crawl run, finished or in-flight."""

    __tablename__ = "crawl_logs"

    source_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("sources.id", ondelete="CASCADE"),
        nullable=False,
    )
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    datasets_seen: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    datasets_new: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    datasets_updated: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    errors_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    error_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    # ``metadata`` is reserved on Declarative, so we name the attribute ``meta``
    # while keeping the SQL column name ``metadata`` for downstream queries.
    meta: Mapped[dict[str, Any]] = mapped_column(
        "metadata",
        JSONB,
        nullable=False,
        default=dict,
        server_default="{}",
    )

    __table_args__ = (
        Index("ix_crawl_logs_source_id", "source_id"),
        Index("ix_crawl_logs_started_at", "started_at"),
    )


class DatasetRelationshipRow(UUIDPrimaryKeyMixin, Base):
    """One directed edge between two canonical datasets.

    The graph endpoint (Phase 7.2) reads this table directly; the
    normalization layer writes here whenever it can resolve a structural
    link (Zenodo ``related_identifiers``, DOI-derived lineage, HF
    benchmark pointers, etc.).

    Invariants:
        - At most one row per ``(source_dataset_id, target_dataset_id, kind)``
          — duplicate writes are upserts on confidence / weight, not new
          rows.
        - Self-edges are disallowed via a CHECK constraint (a dataset
          can't be derived from itself).
        - ``weight`` is a 0-1 confidence/strength scalar — the frontend
          uses it for edge thickness in the force layout.
        - ``kind`` is an :class:`EdgeKind` (``derived`` | ``similar`` |
          ``benchmark`` | ``cites``); the matching DB enum is declared
          inline (``edge_kind``).
        - ``discovered_via`` is free-form free-text that records *how*
          the edge was inferred (e.g. ``"zenodo:related_identifiers"``,
          ``"doi-match"``). Used for debugging + provenance.
    """

    __tablename__ = "dataset_relationships"

    source_dataset_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("datasets.id", ondelete="CASCADE"),
        nullable=False,
    )
    target_dataset_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("datasets.id", ondelete="CASCADE"),
        nullable=False,
    )
    kind: Mapped[EdgeKind] = mapped_column(_edge_kind_enum, nullable=False)
    weight: Mapped[float] = mapped_column(Float, nullable=False, default=1.0, server_default="1")
    discovered_via: Mapped[str] = mapped_column(String(64), nullable=False)
    discovered_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    __table_args__ = (
        UniqueConstraint(
            "source_dataset_id",
            "target_dataset_id",
            "kind",
            name="uq_dataset_relationship",
        ),
        Index("ix_dataset_relationships_source", "source_dataset_id"),
        Index("ix_dataset_relationships_target", "target_dataset_id"),
        Index("ix_dataset_relationships_kind", "kind"),
    )


class CuratorRow(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """One human collection-author shown on the marketing pages.

    Curators are first-class entities the operator manages directly —
    the front-end shows a portrait + bio next to each collection. We
    keep the avatar as a free-form URL string so the operator can drop
    in a CDN link without owning the asset pipeline.
    """

    __tablename__ = "curators"

    name: Mapped[str] = mapped_column(String(255), nullable=False)
    slug: Mapped[str] = mapped_column(String(255), nullable=False, unique=True)
    bio: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default="")
    avatar_url: Mapped[str | None] = mapped_column(Text, nullable=True)

    __table_args__ = (Index("ix_curators_slug", "slug"),)


class CollectionRow(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """A curator-authored selection of datasets shown under /collections.

    The selection itself lives in :class:`CollectionDatasetRow` so we can
    keep an explicit ordering — collections care about narrative flow,
    not insertion order or popularity.
    """

    __tablename__ = "collections"

    slug: Mapped[str] = mapped_column(String(255), nullable=False, unique=True)
    title: Mapped[str] = mapped_column(String(512), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    tag: Mapped[str] = mapped_column(String(64), nullable=False, default="", server_default="")
    note: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default="")
    curator_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("curators.id", ondelete="CASCADE"),
        nullable=False,
    )

    __table_args__ = (
        Index("ix_collections_slug", "slug"),
        Index("ix_collections_curator_id", "curator_id"),
        Index("ix_collections_tag", "tag"),
    )


class CollectionDatasetRow(UUIDPrimaryKeyMixin, Base):
    """Ordered M:N join between a collection and its datasets.

    ``position`` is an explicit integer so the curator's chosen sequence
    survives re-saves; lower numbers render first.
    """

    __tablename__ = "collection_datasets"

    collection_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("collections.id", ondelete="CASCADE"),
        nullable=False,
    )
    dataset_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("datasets.id", ondelete="CASCADE"),
        nullable=False,
    )
    position: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")

    __table_args__ = (
        UniqueConstraint("collection_id", "dataset_id", name="uq_collection_dataset"),
        Index("ix_collection_datasets_collection", "collection_id"),
        Index("ix_collection_datasets_dataset", "dataset_id"),
    )


class TakedownRow(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Compliance: takedown requests + license-violation flags.

    The table backs both the public takedown submission flow and the
    auto-flagging scanner. They share storage because the operator's
    triage view shows everything that needs human attention.

    Field roles:

        * ``requested_by``      — display name (kept for back-compat;
                                  populated from ``requester_name``)
        * ``requester_email``   — contact email, required for public
                                  submissions, ``None`` for auto-flags
        * ``requester_name``    — same display name as ``requested_by``;
                                  duplicated so future schemas can drop
                                  the legacy column cleanly
        * ``reason``            — short free-text used by Phase 7.3
        * ``reason_code``       — closed enum (``copyright`` |
                                  ``license_violation`` |
                                  ``incorrect_metadata`` |
                                  ``auto_license_flag`` | ``other``)
        * ``details``           — long-form explanation
        * ``evidence_url``      — link the submitter provides
        * ``status``            — ``pending`` | ``approved`` |
                                  ``rejected`` | ``open`` (legacy) |
                                  ``auto_flagged``
        * ``resolved_by``       — operator identifier on approve/reject
    """

    __tablename__ = "takedowns"

    dataset_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("datasets.id", ondelete="SET NULL"),
        nullable=True,
    )
    requested_by: Mapped[str] = mapped_column(String(255), nullable=False)
    requester_email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    requester_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    reason_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    details: Mapped[str | None] = mapped_column(Text, nullable=True)
    evidence_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="open", server_default="open"
    )
    requested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    resolved_by: Mapped[str | None] = mapped_column(String(255), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)

    __table_args__ = (
        Index("ix_takedowns_dataset_id", "dataset_id"),
        Index("ix_takedowns_status", "status"),
        Index("ix_takedowns_reason_code", "reason_code"),
    )


class ModelRow(UUIDPrimaryKeyMixin, Base):
    """One row per canonical model. Mirrors ``models.model_card.Model``.

    Layout intentionally parallels :class:`DatasetRow` — the enrichment
    pipeline, OpenSearch indexer and per-source diff repository can
    register this table with the same code path that handles datasets,
    one extra line each. Where the model schema diverges from the
    dataset schema (pricing, parameters, context_window, benchmark
    aggregates) the columns sit in their own block at the bottom.
    """

    __tablename__ = "models"

    # --- Identity ----------------------------------------------------------
    slug: Mapped[str] = mapped_column(String(255), nullable=False, unique=True)
    name: Mapped[str] = mapped_column(String(512), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    long_description: Mapped[str | None] = mapped_column(Text, nullable=True)

    # --- Source attribution ------------------------------------------------
    source_platform: Mapped[ModelSourcePlatform] = mapped_column(
        _model_source_platform_enum, nullable=False
    )
    source_url: Mapped[str] = mapped_column(Text, nullable=False)
    source_native_id: Mapped[str] = mapped_column(String(512), nullable=False)
    model_card_url: Mapped[str | None] = mapped_column(Text, nullable=True)

    # --- Licensing & access ------------------------------------------------
    license: Mapped[str | None] = mapped_column(String(255), nullable=True)
    license_type: Mapped[LicenseType | None] = mapped_column(_license_type_enum, nullable=True)
    license_intelligence: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    access_type: Mapped[AccessType] = mapped_column(
        _access_type_enum, nullable=False, server_default=AccessType.PUBLIC.value
    )
    model_access: Mapped[ModelAccessType] = mapped_column(
        _model_access_type_enum, nullable=False
    )

    # --- Provenance + authorship -----------------------------------------
    creators: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, nullable=False, default=list, server_default="[]"
    )
    organization: Mapped[str | None] = mapped_column(String(255), nullable=True)
    citation: Mapped[str | None] = mapped_column(Text, nullable=True)
    doi: Mapped[str | None] = mapped_column(String(255), nullable=True)
    paper_url: Mapped[str | None] = mapped_column(Text, nullable=True)

    # --- Classification --------------------------------------------------
    tags: Mapped[list[str]] = mapped_column(
        ARRAY(String), nullable=False, default=list, server_default="{}"
    )
    model_type: Mapped[str | None] = mapped_column(String(64), nullable=True)
    model_family: Mapped[str | None] = mapped_column(String(128), nullable=True)
    modalities_input: Mapped[list[str]] = mapped_column(
        ARRAY(String), nullable=False, default=list, server_default="{}"
    )
    modalities_output: Mapped[list[str]] = mapped_column(
        ARRAY(String), nullable=False, default=list, server_default="{}"
    )
    languages: Mapped[list[str]] = mapped_column(
        ARRAY(String), nullable=False, default=list, server_default="{}"
    )

    # --- Architecture ----------------------------------------------------
    parameters: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    active_parameters: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    context_window: Mapped[int | None] = mapped_column(Integer, nullable=True)
    max_output_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    architecture: Mapped[str | None] = mapped_column(String(64), nullable=True)
    quantizations: Mapped[list[str]] = mapped_column(
        ARRAY(String), nullable=False, default=list, server_default="{}"
    )

    # --- Lineage ---------------------------------------------------------
    base_model_slug: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # Stored as JSONB rather than ARRAY so the slug list can grow ordered
    # without ARRAY rewrites; rarely > 10 entries per model.
    trained_on_dataset_slugs: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, default=list, server_default="[]"
    )
    finetuned_on_dataset_slugs: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, default=list, server_default="[]"
    )
    # Cross-platform anchor: an "anthropic/claude-haiku-4-5" model on
    # OpenRouter and the matching HF mirror both populate this with
    # the same canonical HF repo id, so the dedup layer can collapse
    # them in one query.
    huggingface_repo: Mapped[str | None] = mapped_column(String(255), nullable=True)

    # --- Commercial pricing ----------------------------------------------
    pricing: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    free_tier_available: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )

    # --- Performance -----------------------------------------------------
    # Per-benchmark detail lives in :class:`BenchmarkScoreRow`; the two
    # columns below are the precomputed aggregates the trending /
    # leaderboard surfaces read at scrape time. ``composite_rank`` is
    # populated by the nightly ``enrich.recompute_composite_ranks``
    # batch — too expensive to maintain on every per-score upsert, so
    # the live composite_score lands first and the global rank
    # backfills once a day.
    composite_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    composite_rank: Mapped[int | None] = mapped_column(Integer, nullable=True)
    arena_elo: Mapped[int | None] = mapped_column(Integer, nullable=True)

    # --- Temporal --------------------------------------------------------
    released_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    indexed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    # --- Versioning ------------------------------------------------------
    version: Mapped[str | None] = mapped_column(String(64), nullable=True)
    deprecated: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    deprecation_notice: Mapped[str | None] = mapped_column(Text, nullable=True)

    # --- Quality & enrichment (computed) ---------------------------------
    metadata_quality_score: Mapped[float] = mapped_column(
        Float, nullable=False, default=0.0, server_default="0"
    )
    popularity_score: Mapped[float] = mapped_column(
        Float, nullable=False, default=0.0, server_default="0"
    )
    freshness_score: Mapped[float] = mapped_column(
        Float, nullable=False, default=0.0, server_default="0"
    )
    downloads_count: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    likes_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    embedding: Mapped[list[float] | None] = mapped_column(Vector(EMBEDDING_DIM), nullable=True)
    embedding_model_version: Mapped[str | None] = mapped_column(String(255), nullable=True)

    # --- AI enrichment (computed) ----------------------------------------
    ai_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    ai_insights: Mapped[list[str] | None] = mapped_column(JSONB, nullable=True)
    warnings: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, nullable=False, default=list, server_default="[]"
    )

    __table_args__ = (
        UniqueConstraint(
            "source_platform", "source_native_id", name="uq_model_source_native"
        ),
        Index("ix_models_source_platform", "source_platform"),
        Index("ix_models_parameters_desc", "parameters"),
        Index("ix_models_composite_score_desc", "composite_score"),
        Index("ix_models_composite_rank", "composite_rank"),
        Index("ix_models_popularity_score_desc", "popularity_score"),
        Index("ix_models_released_at_desc", "released_at"),
        Index("ix_models_model_family", "model_family"),
        Index("ix_models_huggingface_repo", "huggingface_repo"),
        # Tags need GIN for the @> contains-any operator the search
        # facets use; create_index in the migration uses postgresql_using="gin".
    )

    @property
    def model_id(self) -> str:
        """String form of the row's UUID id; matches the Pydantic field."""
        return str(self.id)


class ModelSourceLink(UUIDPrimaryKeyMixin, Base):
    """One row per (canonical-model, upstream-source) association.

    Mirrors :class:`DatasetSourceLink` on the model lane. The HF Models
    crawler and the OpenRouter crawler both write a row here; when the
    dedup layer realises they describe the same canonical model the
    second row is re-targeted to point at the same ``model_id``.

    Invariants:
        - ``(source_platform, source_native_id)`` is globally unique
          on the model index.
        - At most one row per ``model_id`` has ``is_primary = TRUE``
          (enforced by a partial unique index in the migration).
        - ``merged_from`` captures the prior canonical id when dedup
          re-targets a link.
    """

    __tablename__ = "model_source_links"

    model_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("models.id", ondelete="CASCADE"),
        nullable=False,
    )
    source_platform: Mapped[str] = mapped_column(String(64), nullable=False)
    source_native_id: Mapped[str] = mapped_column(String(512), nullable=False)
    source_url: Mapped[str] = mapped_column(Text, nullable=False)
    is_primary: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    discovered_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )
    merged_from: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        nullable=True,
    )

    __table_args__ = (
        UniqueConstraint(
            "source_platform",
            "source_native_id",
            name="uq_model_source_link_native",
        ),
        Index("ix_model_source_links_model_id", "model_id"),
        Index("ix_model_source_links_platform", "source_platform"),
    )


class BenchmarkScoreRow(UUIDPrimaryKeyMixin, Base):
    """One reported score for one ``(model, benchmark, source)`` triple.

    Multiple sources can report scores for the same model+benchmark;
    the UNIQUE constraint keys on the triple so each report is
    independently addressable. Score aggregation (the model's
    composite leaderboard rank) is computed during enrichment and
    stored on :attr:`ModelRow.composite_score`.
    """

    __tablename__ = "benchmark_scores"

    model_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("models.id", ondelete="CASCADE"),
        nullable=False,
    )
    benchmark: Mapped[BenchmarkName] = mapped_column(_benchmark_name_enum, nullable=False)
    score: Mapped[float] = mapped_column(Float, nullable=False)
    # 'percent' | 'pass-at-1' | 'elo' | 'raw' — see BenchmarkScore docs.
    score_format: Mapped[str] = mapped_column(
        String(32), nullable=False, default="percent", server_default="percent"
    )
    rank: Mapped[int | None] = mapped_column(Integer, nullable=True)
    measured_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    source: Mapped[BenchmarkSource] = mapped_column(_benchmark_source_enum, nullable=False)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)

    __table_args__ = (
        UniqueConstraint(
            "model_id", "benchmark", "source", name="uq_benchmark_score_model_bench_source"
        ),
        Index("ix_benchmark_scores_model_id", "model_id"),
        # Leaderboard read path: WHERE benchmark = ? ORDER BY score DESC.
        Index("ix_benchmark_scores_bench_score", "benchmark", "score"),
    )


class ModelDatasetLink(UUIDPrimaryKeyMixin, Base):
    """One row per (model, dataset, relation_kind) triple.

    Lineage edges between the model index and the dataset index.
    Bi-directional joins live here rather than on either side's row so
    we can add new relation kinds (``rl-trained-on``, ``preference-trained-on``)
    without schema migrations on the two large tables.

    ``confidence`` is a 0-1 scalar reflecting how strongly we trust the
    link's origin: ``1.0`` for an explicit dataset-id reference in a
    paper or HF README, ``0.5`` for a heuristic name match, ``0.2``
    for a tag-overlap inference.
    """

    __tablename__ = "model_dataset_links"

    model_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("models.id", ondelete="CASCADE"),
        nullable=False,
    )
    dataset_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("datasets.id", ondelete="CASCADE"),
        nullable=False,
    )
    relation_kind: Mapped[ModelRelationKind] = mapped_column(
        _model_relation_kind_enum, nullable=False
    )
    confidence: Mapped[float] = mapped_column(
        Float, nullable=False, default=1.0, server_default="1"
    )
    # How we discovered the link — "vendor-card", "hf-readme", "paper-doi",
    # "tag-overlap", etc. Free-form so future inference paths add
    # themselves without an ALTER TYPE.
    source: Mapped[str] = mapped_column(String(64), nullable=False)
    discovered_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    __table_args__ = (
        UniqueConstraint(
            "model_id", "dataset_id", "relation_kind", name="uq_model_dataset_link"
        ),
        Index("ix_model_dataset_links_model_id", "model_id"),
        Index("ix_model_dataset_links_dataset_id", "dataset_id"),
    )


__all__ = [
    "EMBEDDING_DIM",
    "BenchmarkScoreRow",
    "CollectionDatasetRow",
    "CollectionRow",
    "CrawlLogRow",
    "CuratorRow",
    "DatasetRelationshipRow",
    "DatasetRow",
    "DatasetSourceLink",
    "ModelDatasetLink",
    "ModelRow",
    "ModelSourceLink",
    "SourceRow",
    "TakedownRow",
]
