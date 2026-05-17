"""Vector-similarity edge resolver.

The DOI-based :class:`RelationshipResolver` only writes edges when one
canonical dataset's lineage references another's DOI — rare in practice,
which leaves the explore graph sparse. This module fills the gap: it
queries pgvector for each dataset's top-K cosine neighbours and emits
:class:`EdgeKind.SIMILAR` edges with a confidence weight.

Design notes:

    * Cosine distance via pgvector's ``<=>`` operator → similarity
      ``1 - distance`` lives in ``[0, 1]`` for unit vectors (we
      ``normalize_embeddings=True`` at embedding time).
    * Edges below ``threshold`` are dropped — for bge-small unit
      vectors, ~0.7 is a reasonable "actually related" floor; lower
      lets in mostly-noise neighbours.
    * No edge for rows without an embedding (cold rows, model-version
      drift). The query's ``WHERE embedding IS NOT NULL`` makes that
      explicit on both sides.
    * The edge is directed in the table (source → target) but the
      similarity relation is symmetric. We write only one direction
      per pair to halve storage; the graph BFS treats edges
      undirectionally anyway.
"""

from __future__ import annotations

import uuid

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from datacrawlr.db.repositories.relationship import RelationshipRepository
from datacrawlr.models.enums import EdgeKind
from datacrawlr.utils.logger import get_logger

log = get_logger(__name__)


#: Default cosine-similarity floor. Tuned for ``BAAI/bge-small-en-v1.5``:
#: random pairs cluster around 0.4-0.5, genuinely related pairs above 0.7.
DEFAULT_SIMILARITY_THRESHOLD = 0.70

#: Default neighbours-per-dataset. K=10 keeps the graph dense enough to
#: be useful but well under the 500-node cap the API enforces.
DEFAULT_TOP_K = 10


class SimilarityResolver:
    """Emit :class:`EdgeKind.SIMILAR` edges from pgvector neighbours."""

    def __init__(
        self,
        repo: RelationshipRepository | None = None,
        *,
        top_k: int = DEFAULT_TOP_K,
        threshold: float = DEFAULT_SIMILARITY_THRESHOLD,
    ) -> None:
        if not 0.0 <= threshold <= 1.0:
            raise ValueError("threshold must be in [0, 1]")
        if top_k < 1:
            raise ValueError("top_k must be >= 1")
        self._repo = repo or RelationshipRepository()
        self._top_k = top_k
        self._threshold = threshold

    async def resolve(self, session: AsyncSession, source_row_id: uuid.UUID) -> int:
        """Write similar-to edges for one dataset's top-K neighbours.

        Returns the number of edges written. Rows below ``threshold`` and
        the source row itself are skipped. Source rows without an
        embedding produce zero edges (no query is executed).
        """
        neighbours = await self._neighbours(session, source_row_id)
        if not neighbours:
            return 0
        written = 0
        for target_id, similarity in neighbours:
            if target_id == source_row_id:
                continue
            if similarity < self._threshold:
                continue
            await self._repo.upsert(
                session,
                source_dataset_id=source_row_id,
                target_dataset_id=target_id,
                kind=EdgeKind.SIMILAR,
                weight=round(similarity, 4),
                discovered_via="vector-similarity",
            )
            written += 1
        return written

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------

    async def _neighbours(
        self,
        session: AsyncSession,
        source_row_id: uuid.UUID,
    ) -> list[tuple[uuid.UUID, float]]:
        """Top-K nearest rows by cosine distance.

        Uses the HNSW index over ``embedding`` so the query is sub-
        millisecond at our scale. ``LIMIT :k + 1`` because the source
        row is its own nearest neighbour (distance 0) and we drop it
        downstream.
        """
        stmt = text(
            """
            SELECT id,
                   1 - (embedding <=> (
                       SELECT embedding FROM datasets WHERE id = :id
                   )) AS similarity
            FROM datasets
            WHERE embedding IS NOT NULL
              AND id != :id
              AND (SELECT embedding FROM datasets WHERE id = :id) IS NOT NULL
            ORDER BY embedding <=> (
                SELECT embedding FROM datasets WHERE id = :id
            ) ASC
            LIMIT :k
            """
        ).bindparams(id=source_row_id, k=self._top_k)
        result = await session.execute(stmt)
        return [(row[0], float(row[1])) for row in result.all()]


__all__ = [
    "DEFAULT_SIMILARITY_THRESHOLD",
    "DEFAULT_TOP_K",
    "SimilarityResolver",
]
