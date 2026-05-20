"""Add model_source_links + cross-source columns on models.

Two changes that unlock cross-platform dedup for the model index:

    * ``models.huggingface_repo`` (String, indexed) — canonical HF repo
      id. The OpenRouter adapter infers it from the model id so the
      dedup layer can collapse "anthropic/claude-haiku-4-5" rows
      coming from HF and OpenRouter into one canonical row.
    * ``models.free_tier_available`` (Boolean) — convenience flag for
      the UI when an inference API serves the model at $0/token.
    * ``model_source_links`` table — mirrors ``dataset_source_links``.
      One row per (canonical model, upstream source) pair, with the
      same is_primary / merged_from semantics.

Revision ID: e0f1a2b3c4d5
Revises: d9e0f1a2b3c4
Create Date: 2026-05-20 12:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "e0f1a2b3c4d5"
down_revision: str | None = "d9e0f1a2b3c4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # --- models columns -------------------------------------------------
    op.add_column(
        "models",
        sa.Column("huggingface_repo", sa.String(255), nullable=True),
    )
    op.add_column(
        "models",
        sa.Column(
            "free_tier_available",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
    )
    op.create_index(
        "ix_models_huggingface_repo", "models", ["huggingface_repo"]
    )

    # --- model_source_links --------------------------------------------
    op.create_table(
        "model_source_links",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column(
            "model_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("models.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("source_platform", sa.String(64), nullable=False),
        sa.Column("source_native_id", sa.String(512), nullable=False),
        sa.Column("source_url", sa.Text(), nullable=False),
        sa.Column(
            "is_primary",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
        sa.Column(
            "discovered_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("NOW()"),
        ),
        sa.Column("merged_from", sa.Uuid(as_uuid=True), nullable=True),
        sa.UniqueConstraint(
            "source_platform",
            "source_native_id",
            name="uq_model_source_link_native",
        ),
    )
    op.create_index(
        "ix_model_source_links_model_id", "model_source_links", ["model_id"]
    )
    op.create_index(
        "ix_model_source_links_platform",
        "model_source_links",
        ["source_platform"],
    )
    # Partial unique index — enforces at most one primary link per model.
    op.execute(
        "CREATE UNIQUE INDEX uq_model_source_links_primary "
        "ON model_source_links (model_id) WHERE is_primary"
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS uq_model_source_links_primary")
    op.drop_index(
        "ix_model_source_links_platform", table_name="model_source_links"
    )
    op.drop_index(
        "ix_model_source_links_model_id", table_name="model_source_links"
    )
    op.drop_table("model_source_links")

    op.drop_index("ix_models_huggingface_repo", table_name="models")
    op.drop_column("models", "free_tier_available")
    op.drop_column("models", "huggingface_repo")
