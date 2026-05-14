"""dataset_source_links table + backfill from existing datasets

Each canonical dataset can have multiple upstream source associations
(e.g. a Zenodo record cross-listed on HuggingFace). The denormalized
``(source_platform, source_native_id, source_url)`` columns on
``datasets`` continue to hold the *primary* link's values for query
speed; ``dataset_source_links`` is the source of truth for all sources.

This migration:
  1. Creates the table with the canonical uniqueness invariant
     ``(source_platform, source_native_id)`` unique globally.
  2. Adds a partial unique index so each dataset has at most one
     primary link.
  3. Backfills one primary link per existing ``datasets`` row from
     its denormalized columns, so the source-of-truth invariant holds
     from the moment the migration completes.

Revision ID: d3e4f5a6b7c8
Revises: c2d3e4f5a6b7
Create Date: 2026-05-14 17:40:00.000000+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "d3e4f5a6b7c8"
down_revision: str | None = "c2d3e4f5a6b7"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "dataset_source_links",
        sa.Column(
            "id",
            sa.Uuid(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column(
            "dataset_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("datasets.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("source_platform", sa.String(64), nullable=False),
        sa.Column("source_native_id", sa.String(512), nullable=False),
        sa.Column("source_url", sa.Text, nullable=False),
        sa.Column(
            "is_primary",
            sa.Boolean,
            nullable=False,
            server_default=sa.text("false"),
        ),
        sa.Column(
            "discovered_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column("merged_from", sa.Uuid(as_uuid=True), nullable=True),
        sa.UniqueConstraint(
            "source_platform",
            "source_native_id",
            name="uq_dataset_source_link_native",
        ),
    )

    op.create_index(
        "ix_dataset_source_links_dataset_id",
        "dataset_source_links",
        ["dataset_id"],
    )
    op.create_index(
        "ix_dataset_source_links_platform",
        "dataset_source_links",
        ["source_platform"],
    )
    # Partial unique index: at most one primary link per dataset.
    op.execute(
        """
        CREATE UNIQUE INDEX uq_dataset_source_links_primary
        ON dataset_source_links (dataset_id)
        WHERE is_primary = TRUE
        """
    )

    # Backfill — give every existing dataset row a primary link mirroring
    # its denormalized source columns. Done in SQL so the migration is
    # self-contained and doesn't need the application ORM at runtime.
    op.execute(
        """
        INSERT INTO dataset_source_links
            (id, dataset_id, source_platform, source_native_id, source_url, is_primary, discovered_at)
        SELECT
            gen_random_uuid(),
            d.id,
            d.source_platform,
            d.source_native_id,
            d.source_url,
            TRUE,
            COALESCE(d.indexed_at, NOW())
        FROM datasets AS d
        ON CONFLICT (source_platform, source_native_id) DO NOTHING
        """
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS uq_dataset_source_links_primary")
    op.drop_index(
        "ix_dataset_source_links_platform",
        table_name="dataset_source_links",
    )
    op.drop_index(
        "ix_dataset_source_links_dataset_id",
        table_name="dataset_source_links",
    )
    op.drop_table("dataset_source_links")
