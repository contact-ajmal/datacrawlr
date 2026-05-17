"""Shared fixtures for the FastAPI API tests.

The tests run entirely offline: the Postgres session and OpenSearch
client are stubbed via FastAPI ``dependency_overrides``. The Redis
cache helpers are no-ops when Redis isn't reachable (which it isn't in
unit tests), so we leave them alone.
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator, Iterator
from datetime import UTC, datetime
from typing import Any
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import AsyncSession

from datacrawlr.api.main import create_app
from datacrawlr.api.routers.search import get_search_client
from datacrawlr.db.session import get_session
from datacrawlr.models.enums import (
    AccessType,
    LicenseType,
    Modality,
    SourcePlatform,
)
from datacrawlr.models.orm import DatasetRow


def make_row(**overrides: Any) -> DatasetRow:
    """Build a DatasetRow without touching the DB.

    Defaults cover every NOT NULL column DatasetRow declares; tests
    override the fields they actually care about.
    """
    now = datetime.now(UTC)
    defaults: dict[str, Any] = {
        "id": uuid.uuid4(),
        "slug": "test-1",
        "name": "Test Dataset",
        "description": "A test dataset.",
        "long_description": None,
        "source_platform": SourcePlatform.HUGGINGFACE.value,
        "source_url": "https://example.test/x",
        "source_native_id": "x",
        "download_url": None,
        "license": "MIT",
        "license_type": LicenseType.PERMISSIVE,
        "license_intelligence": None,
        "access_type": AccessType.PUBLIC,
        "citation": None,
        "doi": None,
        "creators": [],
        "organization": None,
        "tags": [],
        "modality": Modality.TEXT.value,
        "ml_task": [],
        "domain": [],
        "file_formats": [],
        "language": [],
        "geographic_scope": None,
        "size_bytes": 1024,
        "num_files": 1,
        "num_rows": 100,
        "schema": None,
        "created_at": now,
        "updated_at": now,
        "version": None,
        "update_frequency": None,
        "api_available": False,
        "benchmark_available": False,
        "checksum": None,
        "metadata_quality_score": 70.0,
        "popularity_score": 50.0,
        "freshness_score": 80.0,
        "citations_count": 0,
        "downloads_count": None,
        "embedding": None,
        "embedding_model_version": None,
        "ai_summary": None,
        "ai_insights": None,
        "warnings": [],
        "derived_from": [],
        "related_to": [],
        "indexed_at": now,
        "last_seen_at": now,
    }
    defaults.update(overrides)
    return DatasetRow(**defaults)


class StubSession:
    """Minimal AsyncSession surface the routers touch.

    Tests register the rows they want to return via ``set_rows`` and the
    stub satisfies both ``session.execute(stmt).scalars().all()`` and
    ``session.execute(stmt).scalar_one_or_none()`` from the same list.

    ``rows`` is typed as ``list[Any]`` because different routers expect
    different row types (DatasetRow, SourceRow, raw tuples for CTE walks).
    """

    def __init__(self, rows: list[Any] | None = None) -> None:
        self.rows = list(rows or [])
        self.executed: list[Any] = []

    def set_rows(self, rows: list[Any]) -> None:
        self.rows = list(rows)

    async def execute(self, stmt: Any) -> Any:
        self.executed.append(stmt)
        rows = list(self.rows)

        class _Result:
            def scalar_one_or_none(self_inner) -> Any:
                return rows[0] if rows else None

            def scalars(self_inner) -> Any:
                class _Scalars:
                    def all(self_inner2) -> Any:
                        return rows

                return _Scalars()

            def all(self_inner) -> Any:
                return rows

        return _Result()

    async def commit(self) -> None:
        return None

    async def rollback(self) -> None:
        return None

    async def close(self) -> None:
        return None


@pytest.fixture
def stub_session() -> StubSession:
    return StubSession()


@pytest.fixture
def stub_search_client() -> AsyncMock:
    """Async-mock OpenSearch client; tests configure ``.search.return_value``."""
    client = AsyncMock()
    client.search = AsyncMock(return_value={"hits": {"hits": [], "total": 0}})
    return client


@pytest.fixture
def client(
    stub_session: StubSession,
    stub_search_client: AsyncMock,
) -> Iterator[TestClient]:
    """A TestClient wired to the stub session + stub OpenSearch client.

    The API mounts a ``/v1`` sub-app, which keeps its own
    ``dependency_overrides`` map. Setting overrides on the outer app
    alone has no effect on routes registered inside the sub-app — so we
    apply them to ``app.state.v1`` instead.
    """
    app = create_app()
    v1 = app.state.v1

    async def _session_dep() -> AsyncIterator[AsyncSession]:
        yield stub_session  # type: ignore[misc]

    async def _search_dep() -> Any:
        return stub_search_client

    v1.dependency_overrides[get_session] = _session_dep
    v1.dependency_overrides[get_search_client] = _search_dep

    with TestClient(app) as test_client:
        yield test_client


__all__ = [
    "StubSession",
    "make_row",
]
