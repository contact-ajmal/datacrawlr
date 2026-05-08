"""dataset indexes (GIN tags, HNSW embedding, full-text)

Revision ID: b1a2c3d4e5f6
Revises: a062d3c4861f
Create Date: 2026-05-08 13:00:00.000000+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "b1a2c3d4e5f6"
down_revision: str | None = "a062d3c4861f"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # GIN over the tags array — fast `tags @> ARRAY[...]` lookups.
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_datasets_tags_gin "
        "ON datasets USING gin (tags)"
    )

    # HNSW over the 768-d embedding using cosine distance. Requires pgvector
    # ≥ 0.5.0 (pgvector/pgvector:pg16 ships ≥ 0.7).
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_datasets_embedding_hnsw "
        "ON datasets USING hnsw (embedding vector_cosine_ops)"
    )

    # Full-text fallback over name + description + long_description. Used by
    # the ILIKE search until OpenSearch comes online in Phase 7.
    op.execute(
        """
        CREATE INDEX IF NOT EXISTS ix_datasets_fts
        ON datasets USING gin (
            to_tsvector(
                'english',
                coalesce(name, '') || ' ' ||
                coalesce(description, '') || ' ' ||
                coalesce(long_description, '')
            )
        )
        """
    )

    # Ordered indexes for the trending / recently_updated rails. Postgres
    # already used the existing single-column indexes, but explicit DESC
    # ordering with NULLS LAST matches the queries the repo issues.
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_datasets_popularity_desc "
        "ON datasets (popularity_score DESC)"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_datasets_updated_desc "
        "ON datasets (updated_at DESC NULLS LAST)"
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_datasets_updated_desc")
    op.execute("DROP INDEX IF EXISTS ix_datasets_popularity_desc")
    op.execute("DROP INDEX IF EXISTS ix_datasets_fts")
    op.execute("DROP INDEX IF EXISTS ix_datasets_embedding_hnsw")
    op.execute("DROP INDEX IF EXISTS ix_datasets_tags_gin")
