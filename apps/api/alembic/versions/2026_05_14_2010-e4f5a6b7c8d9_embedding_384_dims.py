"""Switch embedding to 384-d (BAAI/bge-small-en-v1.5) + record model version

The original schema sized ``datasets.embedding`` at 768 dimensions; Phase
6.2 standardises on BAAI/bge-small-en-v1.5 (384-d) because it's faster
on CPU and at our scale the retrieval quality is indistinguishable.

Migration steps:

    1. Drop the HNSW index — pgvector indexes are dimension-pinned.
    2. ALTER the column to ``vector(384)`` with ``USING NULL`` so any
       existing 768-d vectors are cleared. Re-embedding is the operator's
       job afterwards (``datacrawlr recompute-embeddings``).
    3. ADD ``embedding_model_version`` so we can detect stale rows when
       we upgrade the model again.
    4. Re-create the HNSW index on the new column with
       ``vector_cosine_ops``.

Downgrade reverses each step (back to 768-d, drops the version column).

Revision ID: e4f5a6b7c8d9
Revises: d3e4f5a6b7c8
Create Date: 2026-05-14 20:10:00.000000+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "e4f5a6b7c8d9"
down_revision: str | None = "d3e4f5a6b7c8"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # pgvector dimension is part of the type, so the HNSW index has to
    # go before we can alter the column.
    op.execute("DROP INDEX IF EXISTS ix_datasets_embedding_hnsw")

    op.execute(
        "ALTER TABLE datasets "
        "ALTER COLUMN embedding TYPE vector(384) USING NULL"
    )

    op.add_column(
        "datasets",
        sa.Column("embedding_model_version", sa.String(255), nullable=True),
    )

    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_datasets_embedding_hnsw "
        "ON datasets USING hnsw (embedding vector_cosine_ops)"
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_datasets_embedding_hnsw")
    op.drop_column("datasets", "embedding_model_version")
    op.execute(
        "ALTER TABLE datasets "
        "ALTER COLUMN embedding TYPE vector(768) USING NULL"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_datasets_embedding_hnsw "
        "ON datasets USING hnsw (embedding vector_cosine_ops)"
    )
