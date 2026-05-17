"""Add curators + collections + collection_datasets tables.

Backs the /v1/collections endpoint family. Three tables, narrow:

    * ``curators`` — one row per author, slug-unique.
    * ``collections`` — title/description/note/tag/curator_id, slug-unique.
    * ``collection_datasets`` — ordered M:N join with explicit ``position``.

Indexes cover the read paths (by slug, by curator, by tag) and the
join lookups. Cascade deletes propagate from parent → join rows; deletes
of either a collection or a dataset cleans up the join automatically.

Revision ID: a6b7c8d9e0f1
Revises: f5a6b7c8d9e0
Create Date: 2026-05-17 23:30
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "a6b7c8d9e0f1"
down_revision: str | None = "f5a6b7c8d9e0"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "curators",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("slug", sa.String(255), nullable=False, unique=True),
        sa.Column("bio", sa.Text(), nullable=False, server_default=""),
        sa.Column("avatar_url", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("NOW()"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("NOW()"),
        ),
    )
    op.create_index("ix_curators_slug", "curators", ["slug"])

    op.create_table(
        "collections",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("slug", sa.String(255), nullable=False, unique=True),
        sa.Column("title", sa.String(512), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("tag", sa.String(64), nullable=False, server_default=""),
        sa.Column("note", sa.Text(), nullable=False, server_default=""),
        sa.Column(
            "curator_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("curators.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("NOW()"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("NOW()"),
        ),
    )
    op.create_index("ix_collections_slug", "collections", ["slug"])
    op.create_index("ix_collections_curator_id", "collections", ["curator_id"])
    op.create_index("ix_collections_tag", "collections", ["tag"])

    op.create_table(
        "collection_datasets",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column(
            "collection_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("collections.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "dataset_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("datasets.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("position", sa.Integer(), nullable=False, server_default="0"),
        sa.UniqueConstraint("collection_id", "dataset_id", name="uq_collection_dataset"),
    )
    op.create_index(
        "ix_collection_datasets_collection",
        "collection_datasets",
        ["collection_id"],
    )
    op.create_index(
        "ix_collection_datasets_dataset",
        "collection_datasets",
        ["dataset_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_collection_datasets_dataset", table_name="collection_datasets")
    op.drop_index("ix_collection_datasets_collection", table_name="collection_datasets")
    op.drop_table("collection_datasets")

    op.drop_index("ix_collections_tag", table_name="collections")
    op.drop_index("ix_collections_curator_id", table_name="collections")
    op.drop_index("ix_collections_slug", table_name="collections")
    op.drop_table("collections")

    op.drop_index("ix_curators_slug", table_name="curators")
    op.drop_table("curators")
