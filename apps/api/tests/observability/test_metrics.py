"""Smoke tests for the Prometheus integration.

We don't want to test prometheus_client itself — that's well-trodden
upstream. The cases here pin:

    * ``/metrics`` returns text/plain expo format with at least one of
      our custom metric names embedded.
    * ``X-Request-ID`` is honoured when sent and synthesised when not.
    * ``/admin/system/metrics`` returns the curated JSON shape rather
      than raw Prometheus text.
    * Search instrumentation actually fires the counter when a search
      lands.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import patch

from fastapi.testclient import TestClient
from prometheus_client import CONTENT_TYPE_LATEST

from datacrawlr.observability.metrics import search_requests_total
from tests.api.conftest import StubSession

# --------------------------------------------------------------------------
# /metrics + request id
# --------------------------------------------------------------------------


def test_metrics_endpoint_returns_expo_format(client: TestClient) -> None:
    # Patch the gauge refresh so the test doesn't try to talk to Postgres.
    async def _no_refresh() -> None:
        return None

    with patch(
        "datacrawlr.observability.middleware._refresh_datasets_gauge",
        _no_refresh,
    ):
        resp = client.get("/metrics")
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith(CONTENT_TYPE_LATEST)
    # Our custom metric names should appear in the expo body.
    body = resp.text
    assert "datacrawlr_http_requests_total" in body
    assert "datacrawlr_search_requests_total" in body


def test_request_id_synthesised_when_absent(client: TestClient) -> None:
    resp = client.get("/health/live")
    assert "x-request-id" in resp.headers
    assert len(resp.headers["x-request-id"]) >= 16  # 32-char hex by default


def test_request_id_round_trips_when_supplied(client: TestClient) -> None:
    rid = "abcdef0123456789-test"
    resp = client.get("/health/live", headers={"X-Request-ID": rid})
    assert resp.headers["x-request-id"] == rid


# --------------------------------------------------------------------------
# /admin/system/metrics
# --------------------------------------------------------------------------


def test_admin_system_metrics_returns_curated_json(client: TestClient) -> None:
    """The admin endpoint walks the in-process registry. We seed one
    counter increment beforehand so a non-empty key shows up."""
    from datacrawlr.settings import get_settings

    settings = get_settings()
    original_key = settings.admin_api_key
    settings.admin_api_key = "test-admin-key-zzzz"

    search_requests_total.inc()
    try:
        resp = client.get(
            "/v1/admin/system/metrics",
            headers={"X-Admin-Key": "test-admin-key-zzzz"},
        )
    finally:
        settings.admin_api_key = original_key
    assert resp.status_code == 200, resp.text
    body = resp.json()
    # Curated shape, not raw Prometheus text.
    assert "datasetsBySource" in body
    assert "crawlRunsTotal" in body
    assert "searchRequestsTotal" in body
    # Search counter shows up since we incremented above.
    assert body["searchRequestsTotal"] >= 1


# --------------------------------------------------------------------------
# Search instrumentation actually fires
# --------------------------------------------------------------------------


def test_search_endpoint_increments_counter(
    client: TestClient, stub_session: StubSession, stub_search_client: Any
) -> None:
    """An incoming /v1/search call bumps the request counter even with
    zero hits. We sample the counter pre + post and check the delta."""
    stub_session.set_rows([])
    stub_search_client.search.return_value = {
        "hits": {"hits": [], "total": {"value": 0}},
        "aggregations": {},
    }
    before = _counter_value(search_requests_total)
    resp = client.get("/v1/search/?q=anything")
    assert resp.status_code == 200, resp.text
    after = _counter_value(search_requests_total)
    assert after == before + 1


def _counter_value(counter: Any) -> float:
    """Read the cumulative value of an unlabeled Counter."""
    # ``_value.get()`` is private API but it's the supported way to read
    # a Counter's value in-process; the alternative is parsing the expo
    # output, which is overkill for a test.
    return float(counter._value.get())
