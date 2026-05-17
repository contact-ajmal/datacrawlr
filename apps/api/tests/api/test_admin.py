"""Tests for /v1/admin.

Coverage:
    * Auth gate: missing key 401, wrong key 403, disabled config 503.
    * Trigger endpoints enqueue Celery tasks (patched) and return the
      :class:`TaskAckResponse` shape.
    * Takedown create persists a row.
    * Crawl-log listing joins the source name.
    * System info returns the snapshot shape.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient

from datacrawlr.models.enums import SourcePlatform
from datacrawlr.models.orm import CrawlLogRow, SourceRow
from datacrawlr.settings import get_settings

from .conftest import StubSession, make_row

ADMIN_KEY = "test-admin-key-zzzz"


@pytest.fixture
def admin_client(client: TestClient) -> Iterator[TestClient]:
    """A TestClient with the admin API key configured and cleared on teardown.

    Settings are cached via :func:`functools.lru_cache`; we mutate the
    cached singleton in-place and restore it so we don't leak state into
    subsequent tests that expect the disabled default.
    """
    settings = get_settings()
    original = settings.admin_api_key
    settings.admin_api_key = ADMIN_KEY
    try:
        yield client
    finally:
        settings.admin_api_key = original


def _auth_headers(key: str = ADMIN_KEY) -> dict[str, str]:
    return {"X-Admin-Key": key}


# --------------------------------------------------------------------------
# Auth gate
# --------------------------------------------------------------------------


def test_admin_without_header_is_unauthorized(admin_client: TestClient) -> None:
    resp = admin_client.get("/v1/admin/crawl-logs")
    assert resp.status_code == 401
    assert "X-Admin-Key" in resp.json()["detail"]


def test_admin_with_wrong_header_is_forbidden(admin_client: TestClient) -> None:
    resp = admin_client.get(
        "/v1/admin/crawl-logs",
        headers=_auth_headers("definitely-wrong"),
    )
    assert resp.status_code == 403


def test_admin_disabled_when_key_unset(client: TestClient) -> None:
    """Without ADMIN_API_KEY configured the entire sub-tree is 503."""
    settings = get_settings()
    original = settings.admin_api_key
    settings.admin_api_key = ""
    try:
        resp = client.get(
            "/v1/admin/crawl-logs", headers={"X-Admin-Key": "anything"}
        )
        assert resp.status_code == 503
    finally:
        settings.admin_api_key = original


# --------------------------------------------------------------------------
# Trigger endpoints
# --------------------------------------------------------------------------


def _make_source(platform: SourcePlatform = SourcePlatform.HUGGINGFACE) -> SourceRow:
    row = SourceRow(
        name=f"{platform.value}-source",
        platform=platform,
        base_url="https://example.test/api",
        refresh_cadence_seconds=3600,
        rate_limit_rps=2.0,
        last_run_at=datetime.now(UTC),
        last_success_at=datetime.now(UTC),
        total_datasets=5,
        status="active",
        config={},
    )
    row.id = uuid.uuid4()
    return row


def test_trigger_crawl_enqueues_celery_task(
    admin_client: TestClient, stub_session: StubSession
) -> None:
    source = _make_source(SourcePlatform.HUGGINGFACE)
    stub_session.set_rows([source])

    fake_async = AsyncMock(return_value=type("R", (), {"id": "celery-task-1"})())

    with patch(
        "datacrawlr.tasks.crawl.run_source_crawl.delay",
        return_value=type("R", (), {"id": "celery-task-1"})(),
    ) as delay_mock:
        # The lazy import inside the route resolves to the same task.
        _ = fake_async  # silence "unused" check
        resp = admin_client.post(
            "/v1/admin/sources/huggingface/crawl?max_batches=2",
            headers=_auth_headers(),
        )

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "enqueued"
    assert body["task"] == "crawl.run_source"
    assert body["target"] == "huggingface"
    delay_mock.assert_called_once()
    args, kwargs = delay_mock.call_args
    assert args[0] == str(source.id)
    assert kwargs == {"max_batches": 2}


def test_trigger_crawl_404_when_no_source(
    admin_client: TestClient, stub_session: StubSession
) -> None:
    stub_session.set_rows([])
    resp = admin_client.post(
        "/v1/admin/sources/huggingface/crawl",
        headers=_auth_headers(),
    )
    assert resp.status_code == 404


def test_refresh_dataset_enqueues_task(
    admin_client: TestClient, stub_session: StubSession
) -> None:
    dataset_row = make_row(slug="alpha", name="Alpha")
    stub_session.set_rows([dataset_row])

    with patch(
        "datacrawlr.tasks.crawl.refresh_dataset_task.delay",
        return_value=type("R", (), {"id": "task-42"})(),
    ) as delay_mock:
        resp = admin_client.post(
            "/v1/admin/datasets/alpha/refresh",
            headers=_auth_headers(),
        )

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "enqueued"
    assert body["task"] == "crawl.refresh_dataset"
    assert body["target"] == "alpha"
    delay_mock.assert_called_once_with(str(dataset_row.id))


def test_refresh_dataset_404_for_unknown_slug(
    admin_client: TestClient, stub_session: StubSession
) -> None:
    stub_session.set_rows([])
    resp = admin_client.post(
        "/v1/admin/datasets/missing/refresh",
        headers=_auth_headers(),
    )
    assert resp.status_code == 404


def test_reindex_dataset_enqueues_task(
    admin_client: TestClient, stub_session: StubSession
) -> None:
    dataset_row = make_row(slug="alpha")
    stub_session.set_rows([dataset_row])

    # ``index_dataset_task`` uses ``@shared_task``, which returns a
    # ``PromiseProxy`` that forwards attribute writes to the wrapped
    # task — so neither ``patch("...delay")`` nor ``patch.object(task,
    # "delay", ...)`` intercept. Replace the whole module reference with
    # a MagicMock instead; the route imports it lazily, so the patched
    # value is what it picks up.
    from unittest.mock import MagicMock

    fake_task = MagicMock()
    fake_task.delay = MagicMock(return_value=type("R", (), {"id": "idx-1"})())

    with patch("datacrawlr.tasks.index.index_dataset_task", fake_task):
        resp = admin_client.post(
            "/v1/admin/datasets/alpha/reindex",
            headers=_auth_headers(),
        )

    assert resp.status_code == 200
    assert resp.json()["task"] == "index.dataset"
    fake_task.delay.assert_called_once_with(str(dataset_row.id))


def test_regenerate_summary_clears_existing_and_enqueues(
    admin_client: TestClient, stub_session: StubSession
) -> None:
    dataset_row = make_row(
        slug="alpha",
        ai_summary="prior summary",
        ai_insights=["a", "b"],
    )
    stub_session.set_rows([dataset_row])

    with patch(
        "datacrawlr.tasks.enrich.ai_summary_task.delay",
        return_value=type("R", (), {"id": "sum-1"})(),
    ) as delay_mock:
        resp = admin_client.post(
            "/v1/admin/datasets/alpha/regenerate-summary",
            headers=_auth_headers(),
        )

    assert resp.status_code == 200
    delay_mock.assert_called_once_with(str(dataset_row.id))
    # The row should have been cleared so the enricher doesn't bail on
    # "summary already set".
    assert dataset_row.ai_summary is None
    assert dataset_row.ai_insights is None


# --------------------------------------------------------------------------
# Takedowns
# --------------------------------------------------------------------------


def test_create_takedown_persists_row(
    admin_client: TestClient, stub_session: StubSession
) -> None:
    dataset_row = make_row(slug="alpha")
    stub_session.set_rows([dataset_row])

    captured: list[Any] = []
    original_add = stub_session.__dict__.get("add")

    def _capture_add(obj: Any) -> None:
        captured.append(obj)

    stub_session.add = _capture_add  # type: ignore[attr-defined]
    try:
        resp = admin_client.post(
            "/v1/admin/takedowns",
            json={
                "slug": "alpha",
                "requestedBy": "ops@datacrawlr.com",
                "reason": "DMCA notice",
                "notes": "Track in legal #123",
            },
            headers=_auth_headers(),
        )
    finally:
        if original_add is None:
            del stub_session.add  # type: ignore[attr-defined]
        else:
            stub_session.add = original_add  # type: ignore[attr-defined]

    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["slug"] == "alpha"
    assert body["requestedBy"] == "ops@datacrawlr.com"
    assert body["status"] == "open"
    assert len(captured) == 1


def test_create_takedown_404_for_unknown_slug(
    admin_client: TestClient, stub_session: StubSession
) -> None:
    stub_session.set_rows([])
    resp = admin_client.post(
        "/v1/admin/takedowns",
        json={"slug": "missing", "requestedBy": "ops", "reason": "x"},
        headers=_auth_headers(),
    )
    assert resp.status_code == 404


# --------------------------------------------------------------------------
# Crawl logs
# --------------------------------------------------------------------------


def test_list_crawl_logs_joins_source(
    admin_client: TestClient, stub_session: StubSession
) -> None:
    source = _make_source(SourcePlatform.HUGGINGFACE)
    log_row = CrawlLogRow(
        source_id=source.id,
        started_at=datetime.now(UTC),
        finished_at=datetime.now(UTC),
        status="succeeded",
        datasets_seen=10,
        datasets_new=3,
        datasets_updated=7,
        errors_count=0,
        meta={},
    )
    log_row.id = uuid.uuid4()

    # The router runs `select(CrawlLogRow, SourceRow).join(...)`; our stub
    # returns whatever rows are set, treating each list element as a row
    # tuple. The `_log_to_response` helper unpacks (log, source).
    stub_session.set_rows([(log_row, source)])

    resp = admin_client.get(
        "/v1/admin/crawl-logs?limit=10",
        headers=_auth_headers(),
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert isinstance(body, list)
    assert len(body) == 1
    entry = body[0]
    assert entry["sourceName"] == source.name
    assert entry["platform"] == SourcePlatform.HUGGINGFACE.value
    assert entry["status"] == "succeeded"


# --------------------------------------------------------------------------
# System info
# --------------------------------------------------------------------------


def test_system_info_returns_snapshot(admin_client: TestClient) -> None:
    """OS + Celery probes can fail; the route should still 200."""
    # Patch the count helpers + external probes so the route runs offline.
    async def _stub_counts(session: Any) -> Any:
        from datacrawlr.api.schemas.admin import CountsBlock

        return CountsBlock(
            datasets=11, relationships=22, sources=3, crawl_logs=5, takedowns_open=0
        )

    async def _stub_recent_errors(session: Any) -> int:
        return 0

    async def _stub_os() -> Any:
        from datacrawlr.api.schemas.admin import OpenSearchStats

        return OpenSearchStats(index="datacrawlr-datasets", docs_count=11, reachable=True)

    async def _stub_celery() -> Any:
        from datacrawlr.api.schemas.admin import CeleryStats

        return CeleryStats(queue_depth=4, reachable=True)

    with patch(
        "datacrawlr.api.routers.admin._gather_counts", _stub_counts
    ), patch(
        "datacrawlr.api.routers.admin._recent_error_count", _stub_recent_errors
    ), patch(
        "datacrawlr.api.routers.admin._opensearch_stats", _stub_os
    ), patch(
        "datacrawlr.api.routers.admin._celery_stats", _stub_celery
    ):
        resp = admin_client.get(
            "/v1/admin/system/info",
            headers=_auth_headers(),
        )

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["counts"]["datasets"] == 11
    assert body["counts"]["relationships"] == 22
    assert body["opensearch"]["reachable"] is True
    assert body["celery"]["queueDepth"] == 4
    assert body["env"]  # whatever the test env reports
