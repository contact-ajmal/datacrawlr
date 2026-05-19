"""Tests for /v1/search endpoints.

Coverage:
    * GET /search           — hit hydration, score normalization, facets
    * GET /search           — filter narrowing flows through to OpenSearch body
    * GET /search/trending  — list shape + cache miss path
    * GET /search/recent    — list shape
    * GET /search/suggest   — phrase_prefix query body + cache + payload shape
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


def test_suggest_returns_lean_payload(
    client: TestClient, stub_search_client: AsyncMock
) -> None:
    """Each hit is projected onto the DatasetSuggestion shape, with
    duplicate slugs collapsed to the first occurrence."""
    stub_search_client.search.return_value = _os_response(
        [
            {
                "_id": "alpha",
                "_source": {
                    "slug": "alpha",
                    "name": "Alpha Dataset",
                    "description": "An alpha test corpus.",
                    "modality": "text",
                    "source_platform": "huggingface",
                    "popularity_score": 92.5,
                },
            },
            {
                "_id": "alphabet",
                "_source": {
                    "slug": "alphabet",
                    "name": "Alphabet",
                    "description": "Letters.",
                    "modality": "text",
                    "source_platform": "kaggle",
                    "popularity_score": 41.0,
                },
            },
            # Duplicate slug — must be skipped.
            {"_id": "alpha", "_source": {"slug": "alpha", "name": "Alpha Dataset"}},
        ]
    )
    with patch(
        "datacrawlr.api.routers.search.cache_get_json", return_value=None
    ), patch(
        "datacrawlr.api.routers.search.cache_set_json", return_value=None
    ):
        resp = client.get("/v1/search/suggest?q=alp&limit=5")

    assert resp.status_code == 200
    body = resp.json()
    assert [row["slug"] for row in body] == ["alpha", "alphabet"]
    first = body[0]
    assert first["name"] == "Alpha Dataset"
    assert first["modality"] == "text"
    assert first["sourcePlatform"] == "huggingface"
    assert first["popularityScore"] == 92.5
    assert first["description"] == "An alpha test corpus."


def test_suggest_query_shape_includes_phrase_prefix_and_tags(
    client: TestClient, stub_search_client: AsyncMock
) -> None:
    """The OpenSearch body must contain a phrase_prefix multi_match on
    name^3 + description, AND a prefix clause on tags^2, sorted by
    score then popularity_score desc."""
    stub_search_client.search.return_value = _os_response([])
    with patch(
        "datacrawlr.api.routers.search.cache_get_json", return_value=None
    ), patch(
        "datacrawlr.api.routers.search.cache_set_json", return_value=None
    ):
        resp = client.get("/v1/search/suggest?q=Image&limit=4")
    assert resp.status_code == 200

    body = stub_search_client.search.call_args.kwargs.get("body")
    assert body is not None
    assert body["size"] == 4
    should = body["query"]["bool"]["should"]
    # phrase_prefix multi_match
    mm = next(s for s in should if "multi_match" in s)["multi_match"]
    assert mm["type"] == "phrase_prefix"
    assert "name^3" in mm["fields"]
    assert "description" in mm["fields"]
    # tags prefix (lowercased)
    tag_clause = next(s for s in should if "prefix" in s)["prefix"]
    assert tag_clause["tags"]["value"] == "image"
    assert tag_clause["tags"]["boost"] == 2.0
    # popularity tie-breaker on sort
    assert body["sort"][0] == "_score"
    assert body["sort"][1] == {"popularity_score": "desc"}


def test_suggest_cache_hit_skips_opensearch(
    client: TestClient, stub_search_client: AsyncMock
) -> None:
    """When Redis returns a cached payload, OpenSearch is never called."""
    cached_payload = [
        {
            "slug": "cached",
            "name": "Cached Dataset",
            "modality": "text",
            "sourcePlatform": "huggingface",
            "description": "From cache.",
            "popularityScore": 10.0,
        }
    ]
    with patch(
        "datacrawlr.api.routers.search.cache_get_json", return_value=cached_payload
    ), patch(
        "datacrawlr.api.routers.search.cache_set_json", return_value=None
    ):
        resp = client.get("/v1/search/suggest?q=cached&limit=5")
    assert resp.status_code == 200
    assert resp.json()[0]["slug"] == "cached"
    stub_search_client.search.assert_not_called()


def test_suggest_truncates_long_description(
    client: TestClient, stub_search_client: AsyncMock
) -> None:
    """Descriptions longer than ~120 chars get an ellipsis tail."""
    long_text = "x" * 400
    stub_search_client.search.return_value = _os_response(
        [
            {
                "_id": "long",
                "_source": {
                    "slug": "long",
                    "name": "Long Description",
                    "description": long_text,
                    "modality": "text",
                    "source_platform": "huggingface",
                    "popularity_score": 1.0,
                },
            }
        ]
    )
    with patch(
        "datacrawlr.api.routers.search.cache_get_json", return_value=None
    ), patch(
        "datacrawlr.api.routers.search.cache_set_json", return_value=None
    ):
        resp = client.get("/v1/search/suggest?q=long&limit=5")
    desc = resp.json()[0]["description"]
    assert desc.endswith("…")
    # 120-char ceiling: 119 x's + 1-char ellipsis = 120 chars total.
    assert len(desc) <= 120


def test_suggest_respects_limit(
    client: TestClient, stub_search_client: AsyncMock
) -> None:
    """The ``size`` passed to OpenSearch matches the ?limit= query param."""
    stub_search_client.search.return_value = _os_response([])
    with patch(
        "datacrawlr.api.routers.search.cache_get_json", return_value=None
    ), patch(
        "datacrawlr.api.routers.search.cache_set_json", return_value=None
    ):
        client.get("/v1/search/suggest?q=anything&limit=3")
    assert stub_search_client.search.call_args.kwargs["body"]["size"] == 3


def test_suggest_requires_min_length(client: TestClient) -> None:
    """Single-char queries get a 422 — phrase_prefix on 1 char is too noisy."""
    resp = client.get("/v1/search/suggest?q=a")
    assert resp.status_code == 422
