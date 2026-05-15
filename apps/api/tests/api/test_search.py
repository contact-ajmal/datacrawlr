"""Tests for /v1/search endpoints.

Coverage:
    * GET /search           — hit hydration, score normalization, facets
    * GET /search           — filter narrowing flows through to OpenSearch body
    * GET /search/trending  — list shape + cache miss path
    * GET /search/recent    — list shape
    * GET /search/suggest   — name extraction from hits
"""

from __future__ import annotations

from typing import Any
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

from .conftest import StubSession, make_row


def _os_response(
    hits: list[dict[str, Any]],
    total: int | None = None,
    aggs: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        "hits": {
            "hits": hits,
            "total": {"value": total if total is not None else len(hits)},
        },
        "aggregations": aggs or {},
    }


def test_search_hydrates_hits_with_match_score_and_explanation(
    client: TestClient,
    stub_session: StubSession,
    stub_search_client: AsyncMock,
) -> None:
    """OpenSearch hits should land in the response with the hydrated row body."""
    row_a = make_row(slug="alpha", name="Alpha Dataset")
    row_b = make_row(slug="beta", name="Beta Dataset")
    stub_session.set_rows([row_a, row_b])

    stub_search_client.search.return_value = _os_response(
        [
            {
                "_id": "alpha",
                "_score": 4.2,
                "highlight": {"name": ["<mark>Alpha</mark> Dataset"]},
            },
            {"_id": "beta", "_score": 2.1, "highlight": {}},
        ],
        aggs={
            "modality": {"buckets": [{"key": "text", "doc_count": 2}]},
            "license_type": {"buckets": [{"key": "mit", "doc_count": 2}]},
            "source_platform": {"buckets": []},
            "language": {"buckets": []},
            "ml_task": {"buckets": []},
        },
    )

    resp = client.get("/v1/search/?q=alpha")
    assert resp.status_code == 200, resp.text
    body = resp.json()

    # Pagination + total + query echo
    assert body["query"] == "alpha"
    assert body["total"] == 2
    assert len(body["results"]) == 2

    # First hit gets the highlight; second falls back to the templated string.
    first = body["results"][0]
    assert first["slug"] == "alpha"
    assert "matched name" in first["matchExplanation"]
    assert first["matchScore"] == 100.0  # top score normalizes to 100
    assert first["modality"] == "text"

    second = body["results"][1]
    assert second["matchScore"] < 100.0
    assert "alpha" in second["matchExplanation"]

    # Facets surface as {bucket: count} dicts under camelCase keys.
    assert body["facets"]["modality"] == {"text": 2}
    assert body["facets"]["licenseType"] == {"mit": 2}


def test_search_filters_flow_into_opensearch_body(
    client: TestClient,
    stub_session: StubSession,
    stub_search_client: AsyncMock,
) -> None:
    """A request with modality + min_quality should produce matching filter clauses."""
    stub_session.set_rows([])
    stub_search_client.search.return_value = _os_response([])

    resp = client.get(
        "/v1/search/?q=cars&modality=image&minQuality=80&updatedWithin=7d"
    )
    assert resp.status_code == 200, resp.text

    call_args = stub_search_client.search.call_args
    body = call_args.kwargs["body"]
    filter_clauses = body["query"]["bool"]["filter"]

    modality_clause = next(
        (c for c in filter_clauses if "terms" in c and "modality" in c["terms"]),
        None,
    )
    assert modality_clause is not None
    assert modality_clause["terms"]["modality"] == ["image"]

    quality_clause = next(
        (c for c in filter_clauses if "range" in c and "quality_score" in c["range"]),
        None,
    )
    assert quality_clause is not None
    assert quality_clause["range"]["quality_score"]["gte"] == 80.0

    updated_clause = next(
        (c for c in filter_clauses if "range" in c and "updated_at" in c["range"]),
        None,
    )
    assert updated_clause is not None  # updatedWithin=7d created a time bound


def test_search_handles_unmapped_hits_gracefully(
    client: TestClient,
    stub_session: StubSession,
    stub_search_client: AsyncMock,
) -> None:
    """If a hit's slug isn't in Postgres (lag, drift), the search drops it
    instead of 500-ing."""
    stub_session.set_rows([])  # nothing hydrates
    stub_search_client.search.return_value = _os_response(
        [{"_id": "ghost", "_score": 1.0}]
    )

    resp = client.get("/v1/search/?q=x")
    assert resp.status_code == 200
    assert resp.json()["results"] == []


def test_trending_returns_list_payload(
    client: TestClient, stub_session: StubSession
) -> None:
    rows = [make_row(slug=f"t-{i}", popularity_score=100 - i) for i in range(3)]
    stub_session.set_rows(rows)

    with patch(
        "datacrawlr.api.routers.search.cache_get_json", return_value=None
    ), patch(
        "datacrawlr.api.routers.search.cache_set_json", return_value=None
    ):
        resp = client.get("/v1/search/trending?limit=10")

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["total"] == 3
    assert [item["slug"] for item in body["items"]] == ["t-0", "t-1", "t-2"]


def test_recent_returns_list_payload(
    client: TestClient, stub_session: StubSession
) -> None:
    rows = [make_row(slug="r-0")]
    stub_session.set_rows(rows)
    with patch(
        "datacrawlr.api.routers.search.cache_get_json", return_value=None
    ), patch(
        "datacrawlr.api.routers.search.cache_set_json", return_value=None
    ):
        resp = client.get("/v1/search/recent?limit=10")
    assert resp.status_code == 200
    assert resp.json()["items"][0]["slug"] == "r-0"


def test_suggest_returns_unique_names_in_order(
    client: TestClient, stub_search_client: AsyncMock
) -> None:
    stub_search_client.search.return_value = _os_response(
        [
            {"_id": "a", "_source": {"name": "Alpha"}},
            {"_id": "b", "_source": {"name": "Alphabet"}},
            {"_id": "c", "_source": {"name": "Alpha"}},  # duplicate name
        ]
    )
    resp = client.get("/v1/search/suggest?q=alp&limit=5")
    assert resp.status_code == 200
    assert resp.json() == ["Alpha", "Alphabet"]


def test_suggest_requires_min_length(client: TestClient) -> None:
    resp = client.get("/v1/search/suggest?q=")
    assert resp.status_code == 422  # FastAPI validation
