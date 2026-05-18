"""Compliance endpoints — public takedowns + admin approve/reject +
transparency. The license-violation scanner has its own test module.

All offline: session is the StubSession from conftest, OpenSearch
client is stubbed, the public-throttle Redis path is patched to be a
no-op.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

from datacrawlr.models.enums import AccessType
from datacrawlr.models.orm import TakedownRow

from .conftest import StubSession, make_row

ADMIN_KEY = "test-admin-key-zzzz"


def _admin_headers() -> dict[str, str]:
    return {"X-Admin-Key": ADMIN_KEY}


def _stub_throttle() -> Any:
    """Make the throttle dependency a no-op by forcing the Redis-client
    factory to return ``None`` (the dep's fail-open path)."""
    return patch(
        "datacrawlr.api.deps.throttle._client",
        return_value=None,
    )


# --------------------------------------------------------------------------
# Public submission
# --------------------------------------------------------------------------


def test_public_takedown_requires_slug_or_dataset_id(
    client: TestClient, stub_session: StubSession
) -> None:
    stub_session.set_rows([])
    with _stub_throttle():
        resp = client.post(
            "/v1/takedowns/",
            json={
                "requesterEmail": "alice@datacrawlr-test.com",
                "requesterName": "Alice",
                "reason": "copyright",
                "details": "Removed it.",
            },
        )
    assert resp.status_code == 400


def test_public_takedown_persists_pending_row(
    client: TestClient, stub_session: StubSession
) -> None:
    dataset = make_row(slug="alpha", name="Alpha")
    stub_session.set_rows([dataset])

    captured: list[Any] = []
    stub_session.add = lambda obj: captured.append(obj)  # type: ignore[attr-defined]

    with _stub_throttle():
        resp = client.post(
            "/v1/takedowns/",
            json={
                "slug": "alpha",
                "requesterEmail": "alice@datacrawlr-test.com",
                "requesterName": "Alice Smith",
                "reason": "license_violation",
                "details": "License conflict with our terms.",
                "evidenceUrl": "https://example.test/proof",
            },
        )

    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["status"] == "pending"
    assert "id" in body

    assert len(captured) == 1
    persisted = captured[0]
    assert isinstance(persisted, TakedownRow)
    assert persisted.requester_email == "alice@datacrawlr-test.com"
    assert persisted.reason_code == "license_violation"
    assert persisted.status == "pending"


def test_public_takedown_with_unknown_slug_still_persists(
    client: TestClient, stub_session: StubSession
) -> None:
    """Submitter may have a real grievance about a row we already
    de-indexed; the endpoint stores the request anyway with
    ``dataset_id = NULL``."""
    stub_session.set_rows([])

    captured: list[Any] = []
    stub_session.add = lambda obj: captured.append(obj)  # type: ignore[attr-defined]

    with _stub_throttle():
        resp = client.post(
            "/v1/takedowns/",
            json={
                "slug": "ghost-dataset",
                "requesterEmail": "alice@datacrawlr-test.com",
                "requesterName": "Alice",
                "reason": "other",
                "details": "Concerns about an old dataset that may have been removed.",
            },
        )

    assert resp.status_code == 201
    assert len(captured) == 1
    assert captured[0].dataset_id is None


def test_public_takedown_rejects_invalid_email(
    client: TestClient, stub_session: StubSession
) -> None:
    with _stub_throttle():
        resp = client.post(
            "/v1/takedowns/",
            json={
                "slug": "alpha",
                "requesterEmail": "not-an-email",
                "requesterName": "Alice",
                "reason": "other",
                "details": "Plain text.",
            },
        )
    assert resp.status_code == 422


# --------------------------------------------------------------------------
# Admin approve / reject
# --------------------------------------------------------------------------


def _build_takedown(
    dataset_id: uuid.UUID | None,
    *,
    status: str = "pending",
    reason_code: str = "copyright",
) -> TakedownRow:
    now = datetime.now(UTC)
    row = TakedownRow(
        dataset_id=dataset_id,
        requested_by="Alice",
        requester_email="alice@datacrawlr-test.com",
        requester_name="Alice",
        reason="copyright",
        reason_code=reason_code,
        details="Reasonable details for the request.",
        evidence_url=None,
        status=status,
        requested_at=now,
    )
    row.id = uuid.uuid4()
    return row


def test_admin_approve_marks_restricted_and_deletes_index(
    client: TestClient, stub_session: StubSession
) -> None:
    """Approve flips ``access_type`` to RESTRICTED and calls the
    indexer to drop the doc."""
    from datacrawlr.settings import get_settings

    settings = get_settings()
    original_key = settings.admin_api_key
    settings.admin_api_key = ADMIN_KEY

    dataset = make_row(slug="alpha", name="Alpha")
    takedown = _build_takedown(dataset.id)

    # The route session.get(TakedownRow, ...) needs to return our
    # takedown; session.get(DatasetRow, ...) needs to return the
    # dataset. ``execute`` is also called for the slug lookup, which
    # expects ``(id, slug)`` tuples back rather than full rows.
    async def _fake_get(cls: Any, _id: Any) -> Any:
        from datacrawlr.models.orm import DatasetRow

        if cls is TakedownRow:
            return takedown
        if cls is DatasetRow:
            return dataset
        return None

    class _TupleResult:
        def __init__(self, rows: list[tuple[Any, ...]]) -> None:
            self._rows = rows

        def all(self_inner) -> list[tuple[Any, ...]]:
            return list(self_inner._rows)

    async def _fake_execute(_stmt: Any) -> Any:
        return _TupleResult([(dataset.id, dataset.slug)])

    stub_session.get = _fake_get  # type: ignore[attr-defined]
    stub_session.execute = _fake_execute  # type: ignore[method-assign,assignment]

    indexer_delete = AsyncMock(return_value=True)
    try:
        with patch(
            "datacrawlr.search.indexer.DatasetIndexer.delete_dataset",
            new=indexer_delete,
        ), patch(
            "datacrawlr.search.opensearch_client.get_opensearch_client",
            return_value=object(),
        ):
            resp = client.post(
                f"/v1/admin/takedowns/{takedown.id}/approve",
                json={"resolvedBy": "ops@datacrawlr.com", "notes": "Confirmed."},
                headers=_admin_headers(),
            )
    finally:
        settings.admin_api_key = original_key

    assert resp.status_code == 200, resp.text
    assert resp.json()["status"] == "approved"
    assert dataset.access_type == AccessType.RESTRICTED
    indexer_delete.assert_called_once()


def test_admin_reject_marks_rejected_with_notes(
    client: TestClient, stub_session: StubSession
) -> None:
    from datacrawlr.settings import get_settings

    settings = get_settings()
    original_key = settings.admin_api_key
    settings.admin_api_key = ADMIN_KEY

    dataset = make_row(slug="alpha")
    takedown = _build_takedown(dataset.id)

    async def _fake_get(cls: Any, _id: Any) -> Any:
        if cls is TakedownRow:
            return takedown
        return dataset

    class _TupleResult:
        def __init__(self, rows: list[tuple[Any, ...]]) -> None:
            self._rows = rows

        def all(self_inner) -> list[tuple[Any, ...]]:
            return list(self_inner._rows)

    async def _fake_execute(_stmt: Any) -> Any:
        return _TupleResult([(dataset.id, dataset.slug)])

    stub_session.get = _fake_get  # type: ignore[attr-defined]
    stub_session.execute = _fake_execute  # type: ignore[method-assign,assignment]

    try:
        resp = client.post(
            f"/v1/admin/takedowns/{takedown.id}/reject",
            json={"resolvedBy": "ops@datacrawlr.com", "notes": "Not actionable."},
            headers=_admin_headers(),
        )
    finally:
        settings.admin_api_key = original_key

    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "rejected"
    assert body["notes"] == "Not actionable."
    assert takedown.status == "rejected"


def test_admin_takedown_404_for_unknown_id(
    client: TestClient, stub_session: StubSession
) -> None:
    from datacrawlr.settings import get_settings

    settings = get_settings()
    original_key = settings.admin_api_key
    settings.admin_api_key = ADMIN_KEY

    async def _fake_get(_cls: Any, _id: Any) -> Any:
        return None

    stub_session.get = _fake_get  # type: ignore[attr-defined]

    try:
        resp = client.post(
            f"/v1/admin/takedowns/{uuid.uuid4()}/approve",
            json={"resolvedBy": "ops"},
            headers=_admin_headers(),
        )
    finally:
        settings.admin_api_key = original_key
    assert resp.status_code == 404


# --------------------------------------------------------------------------
# Transparency
# --------------------------------------------------------------------------


def test_transparency_aggregates_counts(
    client: TestClient, stub_session: StubSession
) -> None:
    """The endpoint runs four aggregate queries against the takedowns
    table. We stub each via a sequenced ``execute`` so the response
    reflects exactly the counts we feed in."""
    calls: list[Any] = []

    class _R:
        def __init__(self, rows: Any) -> None:
            self._rows = rows

        def all(self_inner) -> Any:
            return list(self_inner._rows)

        def scalar_one(self_inner) -> Any:
            return self_inner._rows

        def scalar_one_or_none(self_inner) -> Any:
            return self_inner._rows

    # Order matches the calls in the route:
    #   1. counts_by_status -> rows of (status, n)
    #   2. counts_by_reason -> rows of (reason_code, n)
    #   3. datasets_removed_count -> scalar
    #   4. last_updated_at -> scalar
    responses = [
        _R([("pending", 3), ("approved", 2), ("rejected", 1)]),
        _R([("copyright", 4), ("license_violation", 2)]),
        _R(2),
        _R(datetime(2026, 4, 1, tzinfo=UTC)),
    ]

    async def _execute(stmt: Any) -> Any:
        calls.append(stmt)
        return responses.pop(0)

    stub_session.execute = _execute  # type: ignore[method-assign]

    with patch(
        "datacrawlr.api.routers.takedowns.cache_get_json",
        return_value=None,
    ), patch(
        "datacrawlr.api.routers.takedowns.cache_set_json",
        return_value=None,
    ):
        resp = client.get("/v1/transparency/")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["totalTakedownsReceived"] == 6
    assert body["totalTakedownsApproved"] == 2
    assert body["totalTakedownsRejected"] == 1
    assert body["totalTakedownsPending"] == 3
    assert body["totalDatasetsRemoved"] == 2
    assert body["topReasons"]["copyright"] == 4
    assert body["topReasons"]["license_violation"] == 2


# --------------------------------------------------------------------------
# Search exclusion
# --------------------------------------------------------------------------


def test_search_excludes_restricted_datasets() -> None:
    """The query builder always adds a must_not on access_type=restricted
    so takedown-approved datasets never surface."""
    from datacrawlr.api.schemas.search import SearchFilters
    from datacrawlr.search.query_builder import build_search_query

    body = build_search_query("anything", SearchFilters(), page=1, page_size=10)
    filters = body["query"]["bool"]["filter"]
    restricted_clause = next(
        (c for c in filters if isinstance(c, dict) and "bool" in c),
        None,
    )
    assert restricted_clause is not None
    must_not = restricted_clause["bool"]["must_not"]
    assert any(
        m.get("term", {}).get("access_type") == "restricted" for m in must_not
    )
