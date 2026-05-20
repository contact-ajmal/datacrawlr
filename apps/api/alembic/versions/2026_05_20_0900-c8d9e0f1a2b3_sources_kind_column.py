"""Add sources.kind column for datasets / models / benchmarks lanes.

Phase E5 introduces the model index. Each :class:`SourceRow` now
declares which surface it feeds — historically every row was a
dataset source, so we backfill ``kind = 'datasets'`` for existing
rows and let the model-side seed entries land with ``models`` or
``benchmarks``.

Plain ``String(32)`` rather than a Postgres ENUM so future kinds
("evaluations", "leaderboards", etc.) drop in without an ALTER TYPE.

Revision ID: c8d9e0f1a2b3
Revises: b7c8d9e0f1a2
Create Date: 2026-05-20 09:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "c8d9e0f1a2b3"
down_revision: str | None = "b7c8d9e0f1a2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "sources",
        sa.Column(
            "kind",
            sa.String(32),
            nullable=False,
            server_default="datasets",
        ),
    )
    op.create_index("ix_sources_kind", "sources", ["kind"])


def downgrade() -> None:
    op.drop_index("ix_sources_kind", table_name="sources")
    op.drop_column("sources", "kind")
