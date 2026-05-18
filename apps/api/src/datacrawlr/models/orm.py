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
    EdgeKind,
    LicenseType,
    MLTask,
    Modality,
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

    __table_args__ = (Index("ix_sources_platform", "platform"),)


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


__all__ = [
    "EMBEDDING_DIM",
    "CollectionDatasetRow",
    "CollectionRow",
    "CrawlLogRow",
    "CuratorRow",
    "DatasetRelationshipRow",
    "DatasetRow",
    "DatasetSourceLink",
    "SourceRow",
    "TakedownRow",
]
