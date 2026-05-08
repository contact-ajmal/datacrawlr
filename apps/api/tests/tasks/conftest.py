"""Crawl orchestration test fixtures.

The async helpers we test instantiate their own ``AsyncSession`` via
``get_sessionmaker()`` so we can't reuse the read-only ``session`` fixture
from ``tests/db/conftest.py``. Instead we wrap the engine in an outer
transaction with ``join_transaction_mode="create_savepoint"`` so the
helper's ``session.commit()`` calls become SAVEPOINT releases — the outer
rollback at teardown wipes everything cleanly.
"""

from __future__ import annotations

import os
from collections.abc import AsyncIterator

import pytest
import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

DEFAULT_TEST_DSN = "postgresql+asyncpg://datacrawlr:datacrawlr@localhost:5432/datacrawlr"


def _resolve_dsn() -> str:
    return os.getenv("DATABASE_URL", DEFAULT_TEST_DSN)


@pytest_asyncio.fixture
async def crawl_db(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[AsyncSession]:
    """Yield an AsyncSession sharing a connection with `_run_source_crawl_async`."""
    engine = create_async_engine(_resolve_dsn(), pool_pre_ping=True)
    try:
        async with engine.connect() as ping:
            await ping.execute(text("SELECT 1"))
    except Exception as exc:
        await engine.dispose()
        pytest.skip(f"postgres not reachable for crawl tests: {exc!s}")

    async with engine.connect() as conn:
        outer = await conn.begin()
        sm: async_sessionmaker[AsyncSession] = async_sessionmaker(
            bind=conn,
            expire_on_commit=False,
            join_transaction_mode="create_savepoint",
        )
        monkeypatch.setattr("datacrawlr.tasks.crawl.get_sessionmaker", lambda: sm)

        async with sm() as session:
            try:
                yield session
            finally:
                await session.close()
        await outer.rollback()

    await engine.dispose()
