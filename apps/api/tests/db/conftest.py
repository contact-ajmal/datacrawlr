"""Database fixtures for repository integration tests.

Each test runs inside an outer transaction that's rolled back on teardown,
so tests share a clean canvas without truncating tables between runs.

Connection target: ``DATABASE_URL`` if set, otherwise the local Docker
Compose postgres exposed on ``localhost:5432``. Tests are skipped (not
failed) if no database is reachable, which keeps the suite green on
machines without the stack running.
"""

from __future__ import annotations

import os
from collections.abc import AsyncIterator

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

DEFAULT_TEST_DSN = "postgresql+asyncpg://datacrawlr:datacrawlr@localhost:5432/datacrawlr"


def _resolve_dsn() -> str:
    return os.getenv("DATABASE_URL", DEFAULT_TEST_DSN)


@pytest_asyncio.fixture
async def engine() -> AsyncIterator[AsyncEngine]:
    """Per-test engine.

    Function-scope sidesteps the cross-loop tangle pytest-asyncio creates
    when a session-scoped async resource has to be torn down on a different
    event loop than the test ran on. The cost (one connect per test) is
    negligible for the size of this suite.
    """
    eng = create_async_engine(_resolve_dsn(), pool_pre_ping=True)
    try:
        from sqlalchemy import text

        async with eng.connect() as conn:
            await conn.execute(text("SELECT 1"))
    except Exception as exc:
        await eng.dispose()
        pytest.skip(f"postgres not reachable for repository tests: {exc!s}")
    try:
        yield eng
    finally:
        await eng.dispose()


@pytest_asyncio.fixture
async def session(engine: AsyncEngine) -> AsyncIterator[AsyncSession]:
    """Per-test session bound to a transaction that is rolled back."""
    async with engine.connect() as conn:
        outer = await conn.begin()
        sm = async_sessionmaker(bind=conn, expire_on_commit=False)
        async with sm() as s:
            try:
                yield s
            finally:
                await s.close()
        await outer.rollback()
