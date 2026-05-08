"""Generic async repository over a SQLAlchemy ORM model.

Each repository takes an :class:`AsyncSession` per call rather than holding
one as state — that keeps the repos cheap to instantiate, transaction-scope
aware (use whatever session the caller already has), and trivially
mockable in tests.
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping
from typing import Any

from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from datacrawlr.db.base import Base


class AsyncRepository[T: Base]:
    """CRUD helpers shared by every repository.

    Subclasses set the ``model`` class attribute to the ORM class they front.
    """

    model: type[T]

    def __init__(self, model: type[T] | None = None) -> None:
        if model is not None:
            self.model = model

    # ------------------------------------------------------------------
    # Reads
    # ------------------------------------------------------------------

    async def get(self, session: AsyncSession, id: uuid.UUID) -> T | None:
        """Return the row whose primary key matches, or ``None``."""
        return await session.get(self.model, id)

    async def get_by(self, session: AsyncSession, field: str, value: Any) -> T | None:
        """Return the first row where ``field == value``."""
        column = getattr(self.model, field)
        stmt = select(self.model).where(column == value).limit(1)
        return (await session.execute(stmt)).scalar_one_or_none()

    async def list(
        self,
        session: AsyncSession,
        filters: Mapping[str, Any] | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[T]:
        """List rows matching equality ``filters`` (may be empty)."""
        stmt = select(self.model)
        for key, value in (filters or {}).items():
            stmt = stmt.where(getattr(self.model, key) == value)
        stmt = stmt.limit(limit).offset(offset)
        return list((await session.execute(stmt)).scalars().all())

    async def count(
        self,
        session: AsyncSession,
        filters: Mapping[str, Any] | None = None,
    ) -> int:
        """Return ``count(*)`` for rows matching ``filters``."""
        stmt = select(func.count()).select_from(self.model)
        for key, value in (filters or {}).items():
            stmt = stmt.where(getattr(self.model, key) == value)
        return (await session.execute(stmt)).scalar_one()

    # ------------------------------------------------------------------
    # Writes
    # ------------------------------------------------------------------

    async def create(self, session: AsyncSession, instance: T) -> T:
        """Add ``instance`` to the session and flush so the PK is populated."""
        session.add(instance)
        await session.flush()
        return instance

    async def update(
        self,
        session: AsyncSession,
        id: uuid.UUID,
        fields: Mapping[str, Any],
    ) -> T | None:
        """Apply ``fields`` to the row with the given PK, returning the row."""
        if not fields:
            return await self.get(session, id)
        stmt = (
            update(self.model)
            .where(self.model.__table__.c.id == id)
            .values(**fields)
            .execution_options(synchronize_session="fetch")
        )
        await session.execute(stmt)
        return await self.get(session, id)

    async def delete(self, session: AsyncSession, id: uuid.UUID) -> bool:
        """Delete by PK; returns ``True`` if a row was actually removed."""
        stmt = delete(self.model).where(self.model.__table__.c.id == id)
        result = await session.execute(stmt)
        # ``rowcount`` is exposed on CursorResult but not on the abstract
        # ``Result`` parent the type stubs return; access via getattr to
        # keep mypy --strict happy without sprinkling ignores.
        rowcount: int = getattr(result, "rowcount", 0) or 0
        return rowcount > 0
