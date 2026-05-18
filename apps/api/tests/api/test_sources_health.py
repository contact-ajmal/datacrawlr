"""Admin sources/health endpoint tests.

The endpoint joins three things — SourceRow list, the health evaluator,
and the last 5 crawl_logs per source — so we mock the evaluator + the
session shim to keep the test in-memory.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import patch

from fastapi.testclient import TestClient

from datacrawlr.models.orm import CrawlLogRow, SourceRow
from datacrawlr.settings import get_settings

ADMIN_KEY = "test-admin-key-zzzz"


def _admin_headers() -> dict[str, str]:
    return {"X-Admin-Key": ADMIN_KEY}


def _make_source(name: str = "huggingface", status: str = "active") -> SourceRow:
    row = SourceRow(
        name=name,
        platform="huggingface",
        base_url="https://example.test",
        refresh_cadence_seconds=3600,
        rate_limit_rps=2.0,
        status=status,
        total_datasets=10,
        last_run_at=datetime.now(UTC),
        last_success_at=datetime.now(UTC) - timedelta(minutes=5),
        config={},
    )
    row.id = uuid.uuid4()
    return row


def _make_log(source_id: uuid.UUID, *, status: str = "succeeded") -> CrawlLogRow:
    now = datetime.now(UTC)
    row = CrawlLogRow(
        source_id=source_id,
        started_at=now - timedelta(minutes=2),
        finished_at=now - timedelta(minutes=1),
        status=status,
        datasets_seen=20,
        datasets_new=5,
        datasets_updated=15,
        errors_count=0 if status == "succeeded" else 1,
        meta={},
    )
    row.id = uuid.uuid4()
    return row


def _enable_admin() -> Any:
    settings = get_settings()
    original_key = settings.admin_api_key
    settings.admin_api_key = ADMIN_KEY
    return lambda: setattr(settings, "admin_api_key", original_key)


# --------------------------------------------------------------------------
# /admin/sources/health
# --------------------------------------------------------------------------


def test_sources_health_lists_status_and_recent_logs(
    client: TestClient,
    stub_session: Any,
) -> None:
    restore = _enable_admin()
    source = _make_source("huggingface", status="active")
    log_row = _make_log(source.id)

    # Two execute() calls per source: SELECT sources, then the per-source
    # log list. The evaluator also runs but we patch it to a no-op so the
    # session doesn't need to satisfy its query.
    call_count = {"n": 0}

    class _TupleResult:
        def __init__(self, rows: list[Any]) -> None:
            self._rows = rows

        def scalars(self_inner) -> Any:
            rows = self_inner._rows

            class _S:
                def all(self_inner2) -> list[Any]:
                    return rows

            return _S()

    async def _fake_execute(_stmt: Any) -> Any:
        idx = call_count["n"]
        call_count["n"] += 1
        # Order: sources list → logs list (we patch the evaluator
        # separately so its execute() is never hit).
        if idx == 0:
            return _TupleResult([source])
        return _TupleResult([log_row])

    stub_session.execute = _fake_execute

    async def _fake_evaluate(_self: Any, _sess: Any, src: SourceRow) -> Any:
        from datacrawlr.health.evaluator import HealthTransition

        return HealthTransition(
            old_status=src.status,
            new_status=src.status,
            consecutive_failures=0,
            recent_errors=[],
        )

    try:
        with patch(
            "datacrawlr.health.evaluator.HealthEvaluator.evaluate",
            _fake_evaluate,
        ):
            resp = client.get(
                "/v1/admin/sources/health", headers=_admin_headers()
            )
    finally:
        restore()

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert isinstance(body, list)
    assert len(body) == 1
    entry = body[0]
    assert entry["name"] == "huggingface"
    assert entry["status"] == "active"
    assert entry["recentLogs"][0]["status"] == "succeeded"


# --------------------------------------------------------------------------
# /admin/sources/{name}/reset
# --------------------------------------------------------------------------


def test_reset_source_flips_status_and_returns_health_row(
    client: TestClient,
    stub_session: Any,
) -> None:
    restore = _enable_admin()
    source = _make_source("kaggle", status="failing")

    class _TupleResult:
        def __init__(self, rows: list[Any]) -> None:
            self._rows = rows

        def scalar_one_or_none(self_inner) -> Any:
            return self_inner._rows[0] if self_inner._rows else None

        def scalars(self_inner) -> Any:
            rows = self_inner._rows

            class _S:
                def all(self_inner2) -> list[Any]:
                    return rows

            return _S()

    call_count = {"n": 0}

    async def _fake_execute(_stmt: Any) -> Any:
        idx = call_count["n"]
        call_count["n"] += 1
        if idx == 0:
            # SourceRow lookup
            return _TupleResult([source])
        return _TupleResult([])  # logs query

    stub_session.execute = _fake_execute

    try:
        resp = client.post(
            "/v1/admin/sources/kaggle/reset",
            json={"targetStatus": "active", "notes": "manual recovery"},
            headers=_admin_headers(),
        )
    finally:
        restore()

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "active"
    assert source.status == "active"  # mutated in place


def test_reset_source_rejects_unknown_status(
    client: TestClient,
    stub_session: Any,
) -> None:
    restore = _enable_admin()
    try:
        resp = client.post(
            "/v1/admin/sources/huggingface/reset",
            json={"targetStatus": "nuked"},
            headers=_admin_headers(),
        )
    finally:
        restore()
    assert resp.status_code == 422


def test_reset_source_404_when_missing(
    client: TestClient,
    stub_session: Any,
) -> None:
    restore = _enable_admin()

    class _TupleResult:
        def scalar_one_or_none(self_inner) -> Any:
            return None

    async def _fake_execute(_stmt: Any) -> Any:
        return _TupleResult()

    stub_session.execute = _fake_execute

    try:
        resp = client.post(
            "/v1/admin/sources/missing/reset",
            json={"targetStatus": "active"},
            headers=_admin_headers(),
        )
    finally:
        restore()
    assert resp.status_code == 404


# --------------------------------------------------------------------------
# /admin/dashboard
# --------------------------------------------------------------------------


def test_dashboard_renders_html(
    client: TestClient,
    stub_session: Any,
) -> None:
    """Smoke test the operator HTML page. Renders + includes the source's
    name and a status pill."""
    restore = _enable_admin()
    source = _make_source("huggingface", status="degraded")

    class _TupleResult:
        def __init__(self, rows: list[Any]) -> None:
            self._rows = rows

        def scalars(self_inner) -> Any:
            rows = self_inner._rows

            class _S:
                def all(self_inner2) -> list[Any]:
                    return rows

            return _S()

        def all(self_inner) -> list[Any]:
            return list(self_inner._rows)

        def scalar_one(self_inner) -> Any:
            return 0

    call_count = {"n": 0}

    async def _fake_execute(_stmt: Any) -> Any:
        idx = call_count["n"]
        call_count["n"] += 1
        # _gather_counts runs 5 aggregate queries, _recent_error_count one
        # more, then the source listing — we don't need fidelity here,
        # just non-crashing scalar/all results.
        if idx < 6:
            return _TupleResult([0])
        if idx == 6:
            return _TupleResult([source])
        return _TupleResult([])

    stub_session.execute = _fake_execute

    async def _fake_evaluate(_self: Any, _sess: Any, src: SourceRow) -> Any:
        from datacrawlr.health.evaluator import HealthTransition

        return HealthTransition(
            old_status=src.status,
            new_status=src.status,
            consecutive_failures=1,
            recent_errors=[],
        )

    try:
        with patch(
            "datacrawlr.health.evaluator.HealthEvaluator.evaluate",
            _fake_evaluate,
        ):
            resp = client.get(
                "/v1/admin/dashboard", headers=_admin_headers()
            )
    finally:
        restore()

    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/html")
    body = resp.text
    assert "Datacrawlr — admin dashboard" in body
    assert "huggingface" in body
    assert "pill-degraded" in body
