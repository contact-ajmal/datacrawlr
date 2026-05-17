"""Persistence for cross-dataset relationships (the explore graph).

The repository owns three concerns:

    * :meth:`upsert` — write a single edge with idempotent semantics
      (UNIQUE on ``(source, target, kind)``).
    * :meth:`neighbours` — fetch direct edges around a single node;
      used by the no-focus graph rail.
    * :meth:`bfs` — breadth-first crawl from a focus node, capped by
      both depth and a node ceiling; backed by a recursive CTE so the
      whole walk happens inside one round trip.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable

from sqlalchemy import func, or_, select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from datacrawlr.db.repositories.base import AsyncRepository
from datacrawlr.models.enums import EdgeKind
from datacrawlr.models.orm import DatasetRelationshipRow


class RelationshipRepository(AsyncRepository[DatasetRelationshipRow]):
    """Reads + idempotent writes against ``dataset_relationships``."""

    model = DatasetRelationshipRow

    # ------------------------------------------------------------------
    # Writes
    # ------------------------------------------------------------------

    async def upsert(
        self,
        session: AsyncSession,
        *,
        source_dataset_id: uuid.UUID,
        target_dataset_id: uuid.UUID,
        kind: EdgeKind,
        weight: float = 1.0,
        discovered_via: str = "unknown",
    ) -> None:
        """Insert one edge or update its weight on conflict.

        Self-edges (source == target) are silently dropped — they're
        forbidden by the table CHECK constraint and there's no use case
        where the caller actually wants one.
        """
        if source_dataset_id == target_dataset_id:
            return
        stmt = (
            pg_insert(DatasetRelationshipRow)
            .values(
                source_dataset_id=source_dataset_id,
                target_dataset_id=target_dataset_id,
                kind=kind,
                weight=weight,
                discovered_via=discovered_via,
            )
            .on_conflict_do_update(
                constraint="uq_dataset_relationship",
                set_={
                    # Keep the stronger weight, refresh the discovery breadcrumb.
                    "weight": func.greatest(DatasetRelationshipRow.weight, weight),
                    "discovered_via": discovered_via,
                },
            )
        )
        await session.execute(stmt)

    async def upsert_many(
        self,
        session: AsyncSession,
        edges: Iterable[tuple[uuid.UUID, uuid.UUID, EdgeKind, float, str]],
    ) -> int:
        """Upsert a batch of ``(source, target, kind, weight, via)`` tuples."""
        count = 0
        for source_id, target_id, kind, weight, via in edges:
            await self.upsert(
                session,
                source_dataset_id=source_id,
                target_dataset_id=target_id,
                kind=kind,
                weight=weight,
                discovered_via=via,
            )
            count += 1
        return count

    # ------------------------------------------------------------------
    # Reads
    # ------------------------------------------------------------------

    async def neighbours(
        self,
        session: AsyncSession,
        dataset_id: uuid.UUID,
        *,
        kinds: list[EdgeKind] | None = None,
        limit: int = 100,
    ) -> list[DatasetRelationshipRow]:
        """All direct edges involving ``dataset_id`` (in or out)."""
        stmt = select(DatasetRelationshipRow).where(
            or_(
                DatasetRelationshipRow.source_dataset_id == dataset_id,
                DatasetRelationshipRow.target_dataset_id == dataset_id,
            )
        )
        if kinds:
            stmt = stmt.where(DatasetRelationshipRow.kind.in_(kinds))
        stmt = stmt.order_by(DatasetRelationshipRow.weight.desc()).limit(limit)
        return list((await session.execute(stmt)).scalars().all())

    async def edges_between(
        self,
        session: AsyncSession,
        dataset_ids: list[uuid.UUID],
    ) -> list[DatasetRelationshipRow]:
        """All edges whose both endpoints fall inside ``dataset_ids``.

        Used to close the graph around a global top-N rail: once we've
        picked the nodes, this returns just the edges that connect them.
        """
        if not dataset_ids:
            return []
        stmt = (
            select(DatasetRelationshipRow)
            .where(DatasetRelationshipRow.source_dataset_id.in_(dataset_ids))
            .where(DatasetRelationshipRow.target_dataset_id.in_(dataset_ids))
        )
        return list((await session.execute(stmt)).scalars().all())

    async def bfs(
        self,
        session: AsyncSession,
        focus_id: uuid.UUID,
        *,
        depth: int = 2,
        max_nodes: int = 150,
    ) -> tuple[set[uuid.UUID], list[DatasetRelationshipRow]]:
        """Breadth-first crawl outward from ``focus_id``.

        Returns ``(node_ids, edges)``. The CTE explores undirected, so an
        edge in either direction extends the frontier; the ``max_nodes``
        cap is enforced by ``LIMIT`` on the node-side, and the edge fetch
        is restricted to edges whose *both* endpoints landed inside the
        accepted node set.
        """
        if depth < 1:
            return {focus_id}, []

        cte_sql = text(
            """
            WITH RECURSIVE bfs AS (
                SELECT
                    :focus_id::uuid AS id,
                    0 AS depth
                UNION
                SELECT
                    CASE
                        WHEN r.source_dataset_id = b.id THEN r.target_dataset_id
                        ELSE r.source_dataset_id
                    END AS id,
                    b.depth + 1 AS depth
                FROM dataset_relationships r
                JOIN bfs b
                  ON b.depth < :max_depth
                 AND (r.source_dataset_id = b.id OR r.target_dataset_id = b.id)
            )
            SELECT DISTINCT id FROM bfs LIMIT :max_nodes
            """
        ).bindparams(focus_id=focus_id, max_depth=depth, max_nodes=max_nodes)

        node_rows = (await session.execute(cte_sql)).all()
        node_ids = {row[0] for row in node_rows}
        if not node_ids:
            return {focus_id}, []

        edges = await self.edges_between(session, list(node_ids))
        return node_ids, edges

    async def total(self, session: AsyncSession) -> int:
        """Cardinality of ``dataset_relationships`` — used by /v1/stats."""
        return (
            await session.execute(select(func.count()).select_from(DatasetRelationshipRow))
        ).scalar_one()


__all__ = ["RelationshipRepository"]
