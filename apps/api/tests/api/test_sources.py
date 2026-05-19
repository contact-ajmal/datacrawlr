"""Tests for /v1/sources."""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator, Iterator
from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import AsyncSession

from datacrawlr.api.main import create_app
from datacrawlr.api.routers.search import get_search_client
from datacrawlr.db.session import get_session
from datacrawlr.models.enums import SourcePlatform
from datacrawlr.models.orm import SourceRow

from .conftest import StubSession


def _source(**overrides: object) -> SourceRow:
    now = datetime.now(UTC)
    row = SourceRow(
        name=overrides.get("name", "HuggingFace Datasets"),
        platform=overrides.get("platform", SourcePlatform.HUGGINGFACE),
        base_url=overrides.get("base_url", "https://huggingface.co/api"),
        refresh_cadence_seconds=overrides.get("refresh_cadence_seconds", 3600),
        rate_limit_rps=overrides.get("rate_limit_rps", 2.0),
        last_run_at=overrides.get("last_run_at", now),
        last_success_at=overrides.get("last_success_at", now),
        total_datasets=overrides.get("total_datasets", 100),
        status=overrides.get("status", "active"),
        config={},
    )
    row.id = uuid.uuid4()
    return row


def test_list_sources_returns_platforms_with_stats(
    client: TestClient, stub_session: StubSession
) -> None:
    rows = [
        _source(name="HuggingFace", platform=SourcePlatform.HUGGINGFACE, total_datasets=120),
        _source(name="Zenodo", platform=SourcePlatform.ZENODO, total_datasets=45),
    ]
    stub_session.set_rows(rows)

    resp = client.get("/v1/sources/")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert isinstance(body, list)
    assert len(body) == 2
    names = {item["name"] for item in body}
    assert names == {"HuggingFace", "Zenodo"}
    # camelCase wire format
    assert "totalDatasets" in body[0]
    assert "refreshCadenceSeconds" in body[0]


def test_source_health_404_for_unknown_platform(client: TestClient) -> None:
    resp = client.get("/v1/sources/not-a-platform/health")
    assert resp.status_code == 404


def test_source_health_404_when_no_rows(
    client: TestClient, stub_session: StubSession
) -> None:
    stub_session.set_rows([])
    resp = client.get(f"/v1/sources/{SourcePlatform.HUGGINGFACE.value}/health")
    assert resp.status_code == 404


def test_source_health_reports_ok_when_fresh(
    client: TestClient, stub_session: StubSession
) -> None:
    now = datetime.now(UTC)
    rows = [
        _source(
            platform=SourcePlatform.HUGGINGFACE,
            last_success_at=now - timedelta(minutes=5),
            last_run_at=now,
            status="active",
        )
    ]
    stub_session.set_rows(rows)
    resp = client.get(f"/v1/sources/{SourcePlatform.HUGGINGFACE.value}/health")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "ok"
    assert body["platform"] == SourcePlatform.HUGGINGFACE.value


def test_source_health_reports_stale_when_old(
    client: TestClient, stub_session: StubSession
) -> None:
    now = datetime.now(UTC)
    rows = [
        _source(
            platform=SourcePlatform.HUGGINGFACE,
            refresh_cadence_seconds=3600,
            last_success_at=now - timedelta(days=2),
            last_run_at=now,
            status="active",
        )
    ]
    stub_session.set_rows(rows)
    resp = client.get(f"/v1/sources/{SourcePlatform.HUGGINGFACE.value}/health")
    assert resp.status_code == 200
    assert resp.json()["status"] == "stale"


def test_source_health_reports_failing_for_disabled_source(
    client: TestClient, stub_session: StubSession
) -> None:
    rows = [_source(platform=SourcePlatform.HUGGINGFACE, status="failing")]
    stub_session.set_rows(rows)
    resp = client.get(f"/v1/sources/{SourcePlatform.HUGGINGFACE.value}/health")
    assert resp.status_code == 200
    assert resp.json()["status"] == "failing"


# --------------------------------------------------------------------------
# /v1/sources/summary
#
# The endpoint runs several queries against the same session:
#   1. SELECT * FROM sources                      → source rows
#   2. SELECT source_platform, COUNT(*) ... GROUP → per-platform counts
#   3. For each active platform:
#         SELECT slug FROM datasets ... LIMIT 5   → sample slugs
#
# The vanilla StubSession returns the same `rows` for every execute().
# We swap in a tiny queue-based session so each query gets its own
# return value.
# --------------------------------------------------------------------------


class _QueuedSession:
    """Returns a different `rows` payload per ``execute`` call.

    Tests register a list of result-row lists in execution order.
    Calls beyond the queue's length re-use the last entry (so loops
    that fetch sample slugs per-platform can share a fixture).
    """

    def __init__(self, queue: list[list[Any]]) -> None:
        self._queue = list(queue)
        self.calls = 0

    async def execute(self, stmt: Any) -> Any:
        rows = (
            self._queue[self.calls]
            if self.calls < len(self._queue)
            else self._queue[-1]
        )
        self.calls += 1

        class _Result:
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
def queued_client(monkeypatch: pytest.MonkeyPatch) -> Iterator[
    tuple[TestClient, _QueuedSession]
]:
    """Builds a TestClient wired to a fresh ``_QueuedSession``.

    Returns the pair so tests can both make HTTP calls and tweak the
    queue between calls.
    """
    session = _QueuedSession(queue=[[]])
    app = create_app()
    v1 = app.state.v1

    async def _session_dep() -> AsyncIterator[AsyncSession]:
        yield session  # type: ignore[misc]

    async def _search_dep() -> Any:
        return None

    v1.dependency_overrides[get_session] = _session_dep
    v1.dependency_overrides[get_search_client] = _search_dep

    with TestClient(app) as client:
        yield client, session


def test_sources_summary_returns_one_row_per_active_platform(
    queued_client: tuple[TestClient, _QueuedSession],
) -> None:
    client, session = queued_client
    hf_row = _source(
        name="HuggingFace",
        platform=SourcePlatform.HUGGINGFACE,
        status="active",
        total_datasets=120,
    )
    zenodo_row = _source(
        name="Zenodo",
        platform=SourcePlatform.ZENODO,
        status="active",
        total_datasets=45,
    )
    # Query queue:
    #   1. all SourceRow rows
    #   2. GROUP BY count rows
    #   3..N. sample slug queries (one per active platform; we serve
    #         the same fixture for each since the test doesn't care
    #         which platform asked).
    session._queue = [
        [hf_row, zenodo_row],
        [
            (SourcePlatform.HUGGINGFACE, 120),
            (SourcePlatform.ZENODO, 45),
        ],
        ["a", "b", "c"],
    ]

    with patch(
        "datacrawlr.api.routers.sources.cache_get_json", return_value=None
    ), patch(
        "datacrawlr.api.routers.sources.cache_set_json", return_value=None
    ):
        resp = client.get("/v1/sources/summary")
    assert resp.status_code == 200, resp.text
    body = resp.json()

    platforms = {row["platform"] for row in body}
    assert SourcePlatform.HUGGINGFACE.value in platforms
    assert SourcePlatform.ZENODO.value in platforms
    # Only the two platforms that have rows or counts show up — the
    # other 7 entries in SOURCE_DESCRIPTIONS are skipped.
    assert len(body) == 2

    hf = next(row for row in body if row["platform"] == "huggingface")
    assert hf["name"] == "HuggingFace Datasets"
    assert hf["totalDatasets"] == 120
    assert hf["status"] == "active"
    assert hf["sampleDatasetSlugs"] == ["a", "b", "c"]
    assert "largest open hub" in hf["description"].lower()


def test_sources_summary_cache_hit_skips_db(
    queued_client: tuple[TestClient, _QueuedSession],
) -> None:
    client, session = queued_client
    cached = [
        {
            "platform": "huggingface",
            "name": "HuggingFace Datasets",
            "description": "cached",
            "totalDatasets": 9,
            "lastRunAt": None,
            "status": "active",
            "sampleDatasetSlugs": ["cached-one"],
        }
    ]
    with patch(
        "datacrawlr.api.routers.sources.cache_get_json", return_value=cached
    ), patch(
        "datacrawlr.api.routers.sources.cache_set_json", return_value=None
    ):
        resp = client.get("/v1/sources/summary")
    assert resp.status_code == 200
    assert resp.json()[0]["totalDatasets"] == 9
    # No query went to the DB.
    assert session.calls == 0


def test_sources_summary_status_picks_worst(
    queued_client: tuple[TestClient, _QueuedSession],
) -> None:
    """When the same platform has two SourceRow entries with different
    statuses, the platform's reported status is the worst of the two."""
    client, session = queued_client
    healthy = _source(
        platform=SourcePlatform.CKAN, status="active", name="CKAN A"
    )
    broken = _source(
        platform=SourcePlatform.CKAN, status="failing", name="CKAN B"
    )
    session._queue = [
        [healthy, broken],
        [(SourcePlatform.CKAN, 7)],
        ["slug-x"],
    ]
    with patch(
        "datacrawlr.api.routers.sources.cache_get_json", return_value=None
    ), patch(
        "datacrawlr.api.routers.sources.cache_set_json", return_value=None
    ):
        resp = client.get("/v1/sources/summary")
    assert resp.status_code == 200
    body = resp.json()
    assert body[0]["status"] == "failing"
