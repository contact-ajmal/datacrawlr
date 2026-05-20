"""Add models, benchmark_scores, and model_dataset_links tables.

Three tables that together back the new Model index alongside the
existing dataset catalog. Layout parallels datasets so the
enrichment / indexer / repository code can be reused with one
extra registration line per surface.

Tables:
    * ``models`` — canonical model metadata. pgvector(384) embedding
      column with an HNSW(cosine) index for similarity reads; GIN
      index on ``tags`` for the @>-contains filter; B-tree indexes
      on the four read-path columns (source_platform, parameters,
      composite_score, popularity_score, released_at, model_family).
    * ``benchmark_scores`` — one row per (model, benchmark, source)
      triple. UNIQUE on the triple; composite B-tree on
      ``(benchmark, score DESC)`` for leaderboard reads.
    * ``model_dataset_links`` — bidirectional lineage between the two
      indexes. UNIQUE on (model, dataset, relation_kind); B-tree on
      both FK columns for the join lookups.

Postgres enum types are pre-created so SQLAlchemy's ENUM emit doesn't
race with the column declarations:
    * model_source_platform, model_access_type
    * benchmark_name, benchmark_source
    * model_relation_kind

Revision ID: d9e0f1a2b3c4
Revises: c8d9e0f1a2b3
Create Date: 2026-05-20 09:30
"""

from __future__ import annotations

from collections.abc import Sequence

import pgvector.sqlalchemy
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql
from sqlalchemy.dialects.postgresql import ARRAY, JSONB

# revision identifiers, used by Alembic.
revision: str = "d9e0f1a2b3c4"
down_revision: str | None = "c8d9e0f1a2b3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


_MODEL_SOURCE_PLATFORM_VALUES = (
    "huggingface",
    "openrouter",
    "anthropic",
    "openai",
    "google",
    "meta",
    "mistral",
    "deepseek",
    "qwen",
    "other",
)
_MODEL_ACCESS_TYPE_VALUES = (
    "open-weights",
    "open-source",
    "commercial-api",
    "closed-weights",
)
_BENCHMARK_NAME_VALUES = (
    "mmlu-pro",
    "gpqa",
    "humaneval",
    "math",
    "ifeval",
    "musr",
    "bfcl",
    "arena-elo",
    "mmlu",
    "aime",
    "swe-bench-verified",
    "livecodebench",
)
_BENCHMARK_SOURCE_VALUES = (
    "open-llm-leaderboard",
    "artificial-analysis",
    "lmsys-arena",
    "vendor-reported",
    "paper-reported",
    "other",
)
_MODEL_RELATION_KIND_VALUES = (
    "trained-on",
    "finetuned-on",
    "evaluated-on",
    "distilled-from",
)


def upgrade() -> None:
    # SQLAlchemy auto-creates ENUM types from the column references the
    # first time a table referencing them is created — so each type is
    # declared inline below and we don't need a pre-create loop. Each
    # enum is referenced from exactly one table to avoid the
    # "CREATE TYPE already exists" collision a second create_table call
    # would trigger.
    model_source_platform = sa.Enum(
        *_MODEL_SOURCE_PLATFORM_VALUES, name="model_source_platform"
    )
    model_access_type = sa.Enum(*_MODEL_ACCESS_TYPE_VALUES, name="model_access_type")
    benchmark_name = sa.Enum(*_BENCHMARK_NAME_VALUES, name="benchmark_name")
    benchmark_source = sa.Enum(*_BENCHMARK_SOURCE_VALUES, name="benchmark_source")
    model_relation_kind = sa.Enum(
        *_MODEL_RELATION_KIND_VALUES, name="model_relation_kind"
    )

    # --- models ---------------------------------------------------------
    op.create_table(
        "models",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        # Identity
        sa.Column("slug", sa.String(255), nullable=False, unique=True),
        sa.Column("name", sa.String(512), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("long_description", sa.Text(), nullable=True),
        # Source attribution
        sa.Column("source_platform", model_source_platform, nullable=False),
        sa.Column("source_url", sa.Text(), nullable=False),
        sa.Column("source_native_id", sa.String(512), nullable=False),
        sa.Column("model_card_url", sa.Text(), nullable=True),
        # Licensing
        sa.Column("license", sa.String(255), nullable=True),
        sa.Column(
            "license_type",
            postgresql.ENUM(
                "permissive",
                "copyleft",
                "non_commercial",
                "restrictive",
                "proprietary",
                "public_domain",
                "unknown",
                name="license_type",
                create_type=False,
            ),
            nullable=True,
        ),
        sa.Column("license_intelligence", JSONB(), nullable=True),
        sa.Column(
            "access_type",
            postgresql.ENUM(
                "public",
                "gated",
                "requires_auth",
                "restricted",
                name="access_type",
                create_type=False,
            ),
            nullable=False,
            server_default="public",
        ),
        sa.Column("model_access", model_access_type, nullable=False),
        # Provenance
        sa.Column(
            "creators",
            JSONB(),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column("organization", sa.String(255), nullable=True),
        sa.Column("citation", sa.Text(), nullable=True),
        sa.Column("doi", sa.String(255), nullable=True),
        sa.Column("paper_url", sa.Text(), nullable=True),
        # Classification
        sa.Column(
            "tags",
            ARRAY(sa.String()),
            nullable=False,
            server_default=sa.text("'{}'::text[]"),
        ),
        sa.Column("model_type", sa.String(64), nullable=True),
        sa.Column("model_family", sa.String(128), nullable=True),
        sa.Column(
            "modalities_input",
            ARRAY(sa.String()),
            nullable=False,
            server_default=sa.text("'{}'::text[]"),
        ),
        sa.Column(
            "modalities_output",
            ARRAY(sa.String()),
            nullable=False,
            server_default=sa.text("'{}'::text[]"),
        ),
        sa.Column(
            "languages",
            ARRAY(sa.String()),
            nullable=False,
            server_default=sa.text("'{}'::text[]"),
        ),
        # Architecture
        sa.Column("parameters", sa.BigInteger(), nullable=True),
        sa.Column("active_parameters", sa.BigInteger(), nullable=True),
        sa.Column("context_window", sa.Integer(), nullable=True),
        sa.Column("max_output_tokens", sa.Integer(), nullable=True),
        sa.Column("architecture", sa.String(64), nullable=True),
        sa.Column(
            "quantizations",
            ARRAY(sa.String()),
            nullable=False,
            server_default=sa.text("'{}'::text[]"),
        ),
        # Lineage
        sa.Column("base_model_slug", sa.String(255), nullable=True),
        sa.Column(
            "trained_on_dataset_slugs",
            JSONB(),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column(
            "finetuned_on_dataset_slugs",
            JSONB(),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        # Pricing
        sa.Column("pricing", JSONB(), nullable=True),
        # Performance aggregates
        sa.Column("composite_score", sa.Float(), nullable=True),
        sa.Column("arena_elo", sa.Integer(), nullable=True),
        # Temporal
        sa.Column("released_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("indexed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False),
        # Versioning
        sa.Column("version", sa.String(64), nullable=True),
        sa.Column(
            "deprecated",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
        sa.Column("deprecation_notice", sa.Text(), nullable=True),
        # Quality + enrichment
        sa.Column(
            "metadata_quality_score",
            sa.Float(),
            nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column(
            "popularity_score",
            sa.Float(),
            nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column(
            "freshness_score",
            sa.Float(),
            nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column("downloads_count", sa.BigInteger(), nullable=True),
        sa.Column("likes_count", sa.Integer(), nullable=True),
        sa.Column("embedding", pgvector.sqlalchemy.Vector(dim=384), nullable=True),
        sa.Column("embedding_model_version", sa.String(255), nullable=True),
        # AI enrichment
        sa.Column("ai_summary", sa.Text(), nullable=True),
        sa.Column("ai_insights", JSONB(), nullable=True),
        sa.Column(
            "warnings",
            JSONB(),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.UniqueConstraint(
            "source_platform",
            "source_native_id",
            name="uq_model_source_native",
        ),
    )

    # B-tree indexes for the API read paths.
    op.create_index("ix_models_source_platform", "models", ["source_platform"])
    op.create_index(
        "ix_models_parameters_desc", "models", [sa.text("parameters DESC")]
    )
    op.create_index(
        "ix_models_composite_score_desc",
        "models",
        [sa.text("composite_score DESC")],
    )
    op.create_index(
        "ix_models_popularity_score_desc",
        "models",
        [sa.text("popularity_score DESC")],
    )
    op.create_index(
        "ix_models_released_at_desc", "models", [sa.text("released_at DESC")]
    )
    op.create_index("ix_models_model_family", "models", ["model_family"])
    # GIN on tags for @>-contains lookups (facet filtering).
    op.create_index(
        "ix_models_tags_gin", "models", ["tags"], postgresql_using="gin"
    )
    # HNSW(cosine) on the embedding column for similarity queries.
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_models_embedding_hnsw "
        "ON models USING hnsw (embedding vector_cosine_ops)"
    )

    # --- benchmark_scores ----------------------------------------------
    op.create_table(
        "benchmark_scores",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column(
            "model_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("models.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("benchmark", benchmark_name, nullable=False),
        sa.Column("score", sa.Float(), nullable=False),
        sa.Column(
            "score_format",
            sa.String(32),
            nullable=False,
            server_default="percent",
        ),
        sa.Column("rank", sa.Integer(), nullable=True),
        sa.Column("measured_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("source", benchmark_source, nullable=False),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.UniqueConstraint(
            "model_id",
            "benchmark",
            "source",
            name="uq_benchmark_score_model_bench_source",
        ),
    )
    op.create_index("ix_benchmark_scores_model_id", "benchmark_scores", ["model_id"])
    # Leaderboard read path: WHERE benchmark = ? ORDER BY score DESC.
    op.create_index(
        "ix_benchmark_scores_bench_score",
        "benchmark_scores",
        ["benchmark", sa.text("score DESC")],
    )

    # --- model_dataset_links --------------------------------------------
    op.create_table(
        "model_dataset_links",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column(
            "model_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("models.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "dataset_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("datasets.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("relation_kind", model_relation_kind, nullable=False),
        sa.Column(
            "confidence",
            sa.Float(),
            nullable=False,
            server_default=sa.text("1"),
        ),
        sa.Column("source", sa.String(64), nullable=False),
        sa.Column(
            "discovered_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("NOW()"),
        ),
        sa.UniqueConstraint(
            "model_id",
            "dataset_id",
            "relation_kind",
            name="uq_model_dataset_link",
        ),
    )
    op.create_index(
        "ix_model_dataset_links_model_id", "model_dataset_links", ["model_id"]
    )
    op.create_index(
        "ix_model_dataset_links_dataset_id", "model_dataset_links", ["dataset_id"]
    )


def downgrade() -> None:
    op.drop_index(
        "ix_model_dataset_links_dataset_id", table_name="model_dataset_links"
    )
    op.drop_index(
        "ix_model_dataset_links_model_id", table_name="model_dataset_links"
    )
    op.drop_table("model_dataset_links")

    op.drop_index("ix_benchmark_scores_bench_score", table_name="benchmark_scores")
    op.drop_index("ix_benchmark_scores_model_id", table_name="benchmark_scores")
    op.drop_table("benchmark_scores")

    op.execute("DROP INDEX IF EXISTS ix_models_embedding_hnsw")
    op.drop_index("ix_models_tags_gin", table_name="models")
    op.drop_index("ix_models_model_family", table_name="models")
    op.drop_index("ix_models_released_at_desc", table_name="models")
    op.drop_index("ix_models_popularity_score_desc", table_name="models")
    op.drop_index("ix_models_composite_score_desc", table_name="models")
    op.drop_index("ix_models_parameters_desc", table_name="models")
    op.drop_index("ix_models_source_platform", table_name="models")
    op.drop_table("models")

    bind = op.get_bind()
    for enum_name in (
        "model_relation_kind",
        "benchmark_source",
        "benchmark_name",
        "model_access_type",
        "model_source_platform",
    ):
        sa.Enum(name=enum_name).drop(bind, checkfirst=True)
