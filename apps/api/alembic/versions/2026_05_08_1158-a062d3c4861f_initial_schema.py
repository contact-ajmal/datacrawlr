"""initial schema

Revision ID: a062d3c4861f
Revises:
Create Date: 2026-05-08 11:58:28.192725+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import pgvector.sqlalchemy
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "a062d3c4861f"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


# Reusable enum definitions so we can create + drop them as named PG types.
_LICENSE_TYPE = sa.Enum(
    "permissive",
    "copyleft",
    "non_commercial",
    "restrictive",
    "proprietary",
    "public_domain",
    "unknown",
    name="license_type",
)
_ACCESS_TYPE = sa.Enum("public", "gated", "requires_auth", "restricted", name="access_type")
_MODALITY = sa.Enum(
    "text",
    "image",
    "audio",
    "video",
    "tabular",
    "multimodal",
    "graph",
    "time_series",
    "other",
    name="modality",
)
_ML_TASK = sa.Enum(
    "classification",
    "regression",
    "clustering",
    "generation",
    "summarization",
    "translation",
    "qa",
    "ner",
    "object_detection",
    "segmentation",
    "asr",
    "tts",
    "reinforcement_learning",
    "other",
    name="ml_task",
)
_SOURCE_PLATFORM = sa.Enum(
    "huggingface",
    "kaggle",
    "openml",
    "zenodo",
    "figshare",
    "dataverse",
    "ckan",
    "github",
    "schema_org",
    "arxiv",
    "other",
    name="source_platform",
)


def upgrade() -> None:
    # pgvector must exist before any column references the Vector type.
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")

    op.create_table(
        "datasets",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("slug", sa.String(length=255), nullable=False),
        sa.Column("name", sa.String(length=512), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("long_description", sa.Text(), nullable=True),
        sa.Column("source_platform", sa.String(length=64), nullable=False),
        sa.Column("source_url", sa.Text(), nullable=False),
        sa.Column("source_native_id", sa.String(length=512), nullable=False),
        sa.Column("download_url", sa.Text(), nullable=True),
        sa.Column("license", sa.String(length=255), nullable=True),
        sa.Column("license_type", _LICENSE_TYPE, nullable=True),
        sa.Column("license_intelligence", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("access_type", _ACCESS_TYPE, nullable=False),
        sa.Column("citation", sa.Text(), nullable=True),
        sa.Column("doi", sa.String(length=255), nullable=True),
        sa.Column(
            "creators",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default="[]",
            nullable=False,
        ),
        sa.Column("organization", sa.String(length=255), nullable=True),
        sa.Column(
            "tags",
            postgresql.ARRAY(sa.String()),
            server_default="{}",
            nullable=False,
        ),
        sa.Column("modality", _MODALITY, nullable=False),
        sa.Column(
            "ml_task",
            postgresql.ARRAY(_ML_TASK),
            server_default="{}",
            nullable=False,
        ),
        sa.Column("domain", postgresql.ARRAY(sa.String()), server_default="{}", nullable=False),
        sa.Column(
            "file_formats",
            postgresql.ARRAY(sa.String()),
            server_default="{}",
            nullable=False,
        ),
        sa.Column(
            "language",
            postgresql.ARRAY(sa.String()),
            server_default="{}",
            nullable=False,
        ),
        sa.Column("geographic_scope", postgresql.ARRAY(sa.String()), nullable=True),
        sa.Column("size_bytes", sa.Integer(), nullable=True),
        sa.Column("num_files", sa.Integer(), nullable=True),
        sa.Column("num_rows", sa.Integer(), nullable=True),
        sa.Column("schema", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("indexed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("version", sa.String(length=64), nullable=True),
        sa.Column("update_frequency", sa.String(length=64), nullable=True),
        sa.Column("api_available", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("benchmark_available", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("checksum", sa.String(length=255), nullable=True),
        sa.Column("metadata_quality_score", sa.Float(), server_default="0", nullable=False),
        sa.Column("popularity_score", sa.Float(), server_default="0", nullable=False),
        sa.Column("freshness_score", sa.Float(), server_default="0", nullable=False),
        sa.Column("citations_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("downloads_count", sa.Integer(), nullable=True),
        sa.Column("embedding", pgvector.sqlalchemy.Vector(dim=768), nullable=True),
        sa.Column("ai_summary", sa.Text(), nullable=True),
        sa.Column("ai_insights", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column(
            "warnings",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default="[]",
            nullable=False,
        ),
        sa.Column(
            "derived_from",
            postgresql.ARRAY(sa.String()),
            server_default="{}",
            nullable=False,
        ),
        sa.Column(
            "related_to",
            postgresql.ARRAY(sa.String()),
            server_default="{}",
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("slug"),
        sa.UniqueConstraint("source_platform", "source_native_id", name="uq_dataset_source_native"),
    )
    op.create_index("ix_datasets_created_at", "datasets", ["created_at"], unique=False)
    op.create_index("ix_datasets_doi", "datasets", ["doi"], unique=False)
    op.create_index("ix_datasets_popularity_score", "datasets", ["popularity_score"], unique=False)
    op.create_index("ix_datasets_source_platform", "datasets", ["source_platform"], unique=False)
    op.create_index("ix_datasets_updated_at", "datasets", ["updated_at"], unique=False)

    op.create_table(
        "sources",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("platform", _SOURCE_PLATFORM, nullable=False),
        sa.Column("base_url", sa.Text(), nullable=False),
        sa.Column(
            "refresh_cadence_seconds",
            sa.Integer(),
            server_default="86400",
            nullable=False,
        ),
        sa.Column("rate_limit_rps", sa.Float(), server_default="2", nullable=False),
        sa.Column("last_run_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_success_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("total_datasets", sa.Integer(), server_default="0", nullable=False),
        sa.Column("status", sa.String(length=32), server_default="active", nullable=False),
        sa.Column(
            "config",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default="{}",
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("name"),
    )
    op.create_index("ix_sources_platform", "sources", ["platform"], unique=False)

    op.create_table(
        "crawl_logs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("source_id", sa.Uuid(), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("datasets_seen", sa.Integer(), server_default="0", nullable=False),
        sa.Column("datasets_new", sa.Integer(), server_default="0", nullable=False),
        sa.Column("datasets_updated", sa.Integer(), server_default="0", nullable=False),
        sa.Column("errors_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("error_summary", sa.Text(), nullable=True),
        sa.Column(
            "metadata",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default="{}",
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["source_id"], ["sources.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_crawl_logs_source_id", "crawl_logs", ["source_id"], unique=False)
    op.create_index("ix_crawl_logs_started_at", "crawl_logs", ["started_at"], unique=False)

    op.create_table(
        "takedowns",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("dataset_id", sa.Uuid(), nullable=True),
        sa.Column("requested_by", sa.String(length=255), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("status", sa.String(length=32), server_default="open", nullable=False),
        sa.Column("requested_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["dataset_id"], ["datasets.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_takedowns_dataset_id", "takedowns", ["dataset_id"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_takedowns_dataset_id", table_name="takedowns")
    op.drop_table("takedowns")
    op.drop_index("ix_crawl_logs_started_at", table_name="crawl_logs")
    op.drop_index("ix_crawl_logs_source_id", table_name="crawl_logs")
    op.drop_table("crawl_logs")
    op.drop_index("ix_sources_platform", table_name="sources")
    op.drop_table("sources")
    op.drop_index("ix_datasets_updated_at", table_name="datasets")
    op.drop_index("ix_datasets_source_platform", table_name="datasets")
    op.drop_index("ix_datasets_popularity_score", table_name="datasets")
    op.drop_index("ix_datasets_doi", table_name="datasets")
    op.drop_index("ix_datasets_created_at", table_name="datasets")
    op.drop_table("datasets")

    bind = op.get_bind()
    _SOURCE_PLATFORM.drop(bind, checkfirst=True)
    _ML_TASK.drop(bind, checkfirst=True)
    _MODALITY.drop(bind, checkfirst=True)
    _ACCESS_TYPE.drop(bind, checkfirst=True)
    _LICENSE_TYPE.drop(bind, checkfirst=True)
