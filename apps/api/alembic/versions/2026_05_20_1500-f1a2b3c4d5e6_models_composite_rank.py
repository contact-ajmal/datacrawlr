"""Add models.composite_rank column.

Stored separately from ``composite_score`` because the rank is a
global ORDER BY result — recomputing it on every benchmark upsert
would scan every row, so the live score updates immediately and the
rank backfills once per night via
``enrich.recompute_composite_ranks``.

Revision ID: f1a2b3c4d5e6
Revises: e0f1a2b3c4d5
Create Date: 2026-05-20 15:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "f1a2b3c4d5e6"
down_revision: str | None = "e0f1a2b3c4d5"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "models", sa.Column("composite_rank", sa.Integer(), nullable=True)
    )
    op.create_index("ix_models_composite_rank", "models", ["composite_rank"])


def downgrade() -> None:
    op.drop_index("ix_models_composite_rank", table_name="models")
    op.drop_column("models", "composite_rank")
