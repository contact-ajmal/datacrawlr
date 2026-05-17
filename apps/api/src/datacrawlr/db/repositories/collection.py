"""Persistence for curators + collections.

Reads dominate (the frontend hits /collections on every marketing-page
render); writes only happen via the seed CLI or, later, admin endpoints.
"""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from datacrawlr.db.repositories.base import AsyncRepository
from datacrawlr.models.orm import (
    CollectionDatasetRow,
    CollectionRow,
    CuratorRow,
    DatasetRow,
)


class CuratorRepository(AsyncRepository[CuratorRow]):
    model = CuratorRow

    async def get_by_slug(self, session: AsyncSession, slug: str) -> CuratorRow | None:
        stmt = select(CuratorRow).where(CuratorRow.slug == slug).limit(1)
        return (await session.execute(stmt)).scalar_one_or_none()


class CollectionRepository(AsyncRepository[CollectionRow]):
    model = CollectionRow

    # ------------------------------------------------------------------
    # Reads
    # ------------------------------------------------------------------

    async def get_by_slug(
        self, session: AsyncSession, slug: str
    ) -> CollectionRow | None:
        stmt = select(CollectionRow).where(CollectionRow.slug == slug).limit(1)
        return (await session.execute(stmt)).scalar_one_or_none()

    async def list_all(
        self, session: AsyncSession, limit: int = 100
    ) -> list[CollectionRow]:
        stmt = (
            select(CollectionRow)
            .order_by(CollectionRow.created_at.desc())
            .limit(limit)
        )
        return list((await session.execute(stmt)).scalars().all())

    async def list_by_curator(
        self,
        session: AsyncSession,
        curator_id: uuid.UUID,
        *,
        exclude_slug: str | None = None,
        limit: int = 100,
    ) -> list[CollectionRow]:
        stmt = select(CollectionRow).where(CollectionRow.curator_id == curator_id)
        if exclude_slug:
            stmt = stmt.where(CollectionRow.slug != exclude_slug)
        stmt = stmt.order_by(CollectionRow.created_at.desc()).limit(limit)
        return list((await session.execute(stmt)).scalars().all())

    async def datasets_for(
        self, session: AsyncSession, collection_id: uuid.UUID
    ) -> list[DatasetRow]:
        """Ordered dataset rows for one collection.

        Joins ``collection_datasets`` and ``datasets`` so we get the
        ordering column without a second round trip.
        """
        stmt = (
            select(DatasetRow)
            .join(
                CollectionDatasetRow,
                CollectionDatasetRow.dataset_id == DatasetRow.id,
            )
            .where(CollectionDatasetRow.collection_id == collection_id)
            .order_by(CollectionDatasetRow.position.asc())
        )
        return list((await session.execute(stmt)).scalars().all())

    async def curator_for(
        self, session: AsyncSession, curator_id: uuid.UUID
    ) -> CuratorRow | None:
        return await session.get(CuratorRow, curator_id)

    # ------------------------------------------------------------------
    # Writes (used by seed CLI + admin endpoints)
    # ------------------------------------------------------------------

    async def replace_datasets(
        self,
        session: AsyncSession,
        collection_id: uuid.UUID,
        dataset_ids: list[uuid.UUID],
    ) -> int:
        """Wipe and re-populate a collection's ordered dataset list.

        Returns the number of join rows inserted. Deletes use raw SQL via
        the model's ``__table__`` to avoid loading every join row into
        the session just to delete it.
        """
        from sqlalchemy import delete

        await session.execute(
            delete(CollectionDatasetRow).where(
                CollectionDatasetRow.collection_id == collection_id
            )
        )
        for position, dataset_id in enumerate(dataset_ids):
            session.add(
                CollectionDatasetRow(
                    collection_id=collection_id,
                    dataset_id=dataset_id,
                    position=position,
                )
            )
        await session.flush()
        return len(dataset_ids)


__all__ = ["CollectionRepository", "CuratorRepository"]
