"""Tests for /v1/datasets endpoints.

Coverage:
    * GET /datasets/{slug}     — 200 happy path + 404
    * GET /datasets/{slug}/related — 404 on unknown anchor, ordered list
    * GET /datasets/            — list with sort=popular / sort=newest

The session is stubbed, so we only verify that the router projects rows
correctly onto the response shape — not the SQL semantics.
"""

from __future__ import annotations

from unittest.mock import patch

from fastapi.testclient import TestClient

from .conftest import StubSession, make_row


def test_get_dataset_returns_camel_case_payload(
    client: TestClient, stub_session: StubSession
) -> None:
    row = make_row(slug="my-dataset", name="My Dataset", popularity_score=87.5)
    stub_session.set_rows([row])

    # Bypass the Redis cache so the route runs end-to-end.
    with patch("datacrawlr.api.routers.datasets.cache_get_json", return_value=None):
        resp = client.get("/v1/datasets/my-dataset")

    assert resp.status_code == 200, resp.text
    body = resp.json()
    # camelCase wire format
    assert body["slug"] == "my-dataset"
    assert body["name"] == "My Dataset"
    assert body["popularity"] == 87.5
    assert "longDescription" in body  # snake_case would be "long_description"
    assert "aiSummary" in body
    # sources projected from row.source_platform/source_url
    assert body["sources"][0]["provider"] == "huggingface"


def test_get_dataset_returns_404_for_unknown_slug(
    client: TestClient, stub_session: StubSession
) -> None:
    stub_session.set_rows([])
    with patch("datacrawlr.api.routers.datasets.cache_get_json", return_value=None):
        resp = client.get("/v1/datasets/missing-slug")

    assert resp.status_code == 404
    assert resp.json()["detail"] == "Dataset not found"


def test_related_returns_404_when_anchor_missing(
    client: TestClient, stub_session: StubSession
) -> None:
    stub_session.set_rows([])
    resp = client.get("/v1/datasets/missing/related")
    assert resp.status_code == 404


def test_related_returns_ordered_neighbors(
    client: TestClient, stub_session: StubSession
) -> None:
    """When the anchor exists, related neighbours come back as a list payload."""
    from typing import Any

    anchor = make_row(slug="anchor")
    neighbor_a = make_row(slug="neighbor-a", name="Neighbor A")
    neighbor_b = make_row(slug="neighbor-b", name="Neighbor B")

    # First call (get_by_slug) returns just the anchor; second call
    # (get_related → text statement) returns the neighbours. The stub
    # serves whichever it's been set to most recently.
    stub_session.set_rows([anchor])

    # Patch the repository's get_related to bypass the text() / pgvector
    # path entirely; we're testing the router, not the SQL.
    async def _fake_related(
        self: Any, session: Any, dataset_id: Any, limit: int = 10
    ) -> list[Any]:
        return [neighbor_a, neighbor_b]

    with patch(
        "datacrawlr.db.repositories.dataset.DatasetRepository.get_related",
        _fake_related,
    ):
        resp = client.get("/v1/datasets/anchor/related?limit=5")

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["total"] == 2
    assert [item["slug"] for item in body["items"]] == ["neighbor-a", "neighbor-b"]


def test_list_datasets_default_sort(
    client: TestClient, stub_session: StubSession
) -> None:
    rows = [
        make_row(slug=f"d-{i}", name=f"D{i}", popularity_score=100 - i) for i in range(3)
    ]
    stub_session.set_rows(rows)

    resp = client.get("/v1/datasets/?limit=10")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert len(body["items"]) == 3
    assert body["items"][0]["slug"] == "d-0"


def test_list_datasets_newest_sort(
    client: TestClient, stub_session: StubSession
) -> None:
    rows = [make_row(slug="newest-d")]
    stub_session.set_rows(rows)

    resp = client.get("/v1/datasets/?sort=newest&limit=5")
    assert resp.status_code == 200
    assert resp.json()["items"][0]["slug"] == "newest-d"
