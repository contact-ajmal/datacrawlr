"""Add dataset_relationships table for the explore graph.

Phase 7.2 (graph + sources API) reads structural edges between datasets
from this table — Zenodo ``related_identifiers``, DOI-derived lineage,
HuggingFace benchmark pointers, and citation matches all land here.

The table is intentionally narrow:

    * One row per ``(source_dataset_id, target_dataset_id, kind)``.
      Repeat writes upsert; they don't create a second row.
    * ``kind`` is a closed enum (``derived`` | ``similar`` | ``benchmark`` |
      ``cites``) mirroring :class:`datacrawlr.models.enums.EdgeKind`.
    * ``weight`` is a 0-1 strength scalar used for force-layout edge
      thickness; the indexer keeps the running max on conflict.
    * ``discovered_via`` records *how* the edge was inferred
      (``"zenodo:related_identifiers"``, ``"doi-match"``, ...) for
      provenance + debugging.

Indexes:

    * Unique on the triple ``(source, target, kind)`` — guards the upsert.
    * Per-FK indexes on source/target so the BFS used by GET /v1/graph
      can fan out without sequential scans.
    * Index on ``kind`` for kind-filtered fetches.

Revision ID: f5a6b7c8d9e0
Revises: e4f5a6b7c8d9
Create Date: 2026-05-17 09:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "f5a6b7c8d9e0"
down_revision: str | None = "e4f5a6b7c8d9"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


EDGE_KIND_VALUES = ("derived", "similar", "benchmark", "cites")


def upgrade() -> None:
    edge_kind = sa.Enum(*EDGE_KIND_VALUES, name="edge_kind")
    edge_kind.create(op.get_bind(), checkfirst=True)

    op.create_table(
        "dataset_relationships",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column(
            "source_dataset_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("datasets.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "target_dataset_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("datasets.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "kind",
            sa.Enum(*EDGE_KIND_VALUES, name="edge_kind", create_type=False),
            nullable=False,
        ),
        sa.Column(
            "weight",
            sa.Float(),
            nullable=False,
            server_default="1",
        ),
        sa.Column("discovered_via", sa.String(64), nullable=False),
        sa.Column(
            "discovered_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("NOW()"),
        ),
        sa.UniqueConstraint(
            "source_dataset_id",
            "target_dataset_id",
            "kind",
            name="uq_dataset_relationship",
        ),
        # No self-edges: a dataset can't be derived from itself.
        sa.CheckConstraint(
            "source_dataset_id <> target_dataset_id",
            name="ck_dataset_relationship_no_self",
        ),
    )
    op.create_index(
        "ix_dataset_relationships_source",
        "dataset_relationships",
        ["source_dataset_id"],
    )
    op.create_index(
        "ix_dataset_relationships_target",
        "dataset_relationships",
        ["target_dataset_id"],
    )
    op.create_index(
        "ix_dataset_relationships_kind",
        "dataset_relationships",
        ["kind"],
    )


def downgrade() -> None:
    op.drop_index("ix_dataset_relationships_kind", table_name="dataset_relationships")
    op.drop_index("ix_dataset_relationships_target", table_name="dataset_relationships")
    op.drop_index("ix_dataset_relationships_source", table_name="dataset_relationships")
    op.drop_table("dataset_relationships")
    sa.Enum(name="edge_kind").drop(op.get_bind(), checkfirst=True)
