"""Tests for /v1/graph.

We exercise:

    * Focus mode    — BFS at depth=2, capped at max_nodes.
    * Rail mode     — no focus: top-N + edges between them.
    * Unknown focus — 404.

The session and repository methods are stubbed so the test runs offline.
We patch :class:`RelationshipRepository.bfs` and ``edges_between`` to
return canned data rather than driving the recursive CTE.
"""

from __future__ import annotations

import uuid
from typing import Any
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from datacrawlr.models.enums import EdgeKind
from datacrawlr.models.orm import DatasetRelationshipRow

from .conftest import StubSession, make_row

# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------


def _edge(source: uuid.UUID, target: uuid.UUID, kind: EdgeKind = EdgeKind.SIMILAR) -> Any:
    """Build a DatasetRelationshipRow without touching the DB."""
    row = DatasetRelationshipRow(
        source_dataset_id=source,
        target_dataset_id=target,
        kind=kind,
        weight=1.0,
        discovered_via="test",
    )
    row.id = uuid.uuid4()
    return row


# --------------------------------------------------------------------------
# Focus mode
# --------------------------------------------------------------------------


def test_graph_focus_returns_bfs_neighbours(
    client: TestClient, stub_session: StubSession
) -> None:
    anchor = make_row(slug="anchor", name="Anchor")
    n1 = make_row(slug="n1", name="Neighbour 1")
    n2 = make_row(slug="n2", name="Neighbour 2")

    # The stub session returns the same list on every execute. We seed it
    # with the hydrated rows so the BFS post-fetch sees them; the BFS itself
    # is patched below to skip the CTE.
    stub_session.set_rows([anchor, n1, n2])

    expected_ids = {anchor.id, n1.id, n2.id}
    expected_edges = [_edge(anchor.id, n1.id), _edge(anchor.id, n2.id, EdgeKind.DERIVED)]

    async def _fake_bfs(
        self: Any, session: Any, focus_id: uuid.UUID, *, depth: int, max_nodes: int
    ) -> tuple[set[uuid.UUID], list[Any]]:
        assert focus_id == anchor.id
        assert depth == 2
        assert max_nodes == 50
        return expected_ids, expected_edges

    with patch(
        "datacrawlr.api.routers.graph.RelationshipRepository.bfs",
        _fake_bfs,
    ):
        resp = client.get("/v1/graph/?focus=anchor&depth=2&maxNodes=50")

    assert resp.status_code == 200, resp.text
    body = resp.json()
    slugs = sorted(node["slug"] for node in body["nodes"])
    assert slugs == ["anchor", "n1", "n2"]
    assert len(body["edges"]) == 2
    # Kinds + camelCase wire format
    kinds = {edge["kind"] for edge in body["edges"]}
    assert kinds == {"similar", "derived"}


def test_graph_focus_404s_for_unknown_slug(
    client: TestClient, stub_session: StubSession
) -> None:
    stub_session.set_rows([])
    resp = client.get("/v1/graph/?focus=missing")
    assert resp.status_code == 404


def test_graph_respects_depth_bounds(client: TestClient) -> None:
    """Depth is constrained to 1-3 by FastAPI's Query validator."""
    too_deep = client.get("/v1/graph/?focus=x&depth=5")
    assert too_deep.status_code == 422
    too_shallow = client.get("/v1/graph/?focus=x&depth=0")
    assert too_shallow.status_code == 422


def test_graph_max_nodes_bound(client: TestClient) -> None:
    over_cap = client.get("/v1/graph/?maxNodes=10000")
    assert over_cap.status_code == 422


# --------------------------------------------------------------------------
# Rail mode (no focus)
# --------------------------------------------------------------------------


def test_graph_rail_returns_top_n_with_internal_edges(
    client: TestClient, stub_session: StubSession
) -> None:
    rows = [make_row(slug=f"d-{i}", popularity_score=100 - i) for i in range(3)]
    stub_session.set_rows(rows)

    fake_edges = [_edge(rows[0].id, rows[1].id, EdgeKind.SIMILAR)]

    async def _fake_edges_between(
        self: Any, session: Any, ids: list[uuid.UUID]
    ) -> list[Any]:
        return fake_edges

    with patch(
        "datacrawlr.api.routers.graph.RelationshipRepository.edges_between",
        _fake_edges_between,
    ):
        resp = client.get("/v1/graph/?maxNodes=50")

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert len(body["nodes"]) == 3
    # Nodes ordered by popularity descending.
    assert [n["slug"] for n in body["nodes"]] == ["d-0", "d-1", "d-2"]
    assert len(body["edges"]) == 1
    edge = body["edges"][0]
    assert edge["kind"] == "similar"
    # source/target are UUID strings, not slugs.
    assert edge["source"] == str(rows[0].id)
    assert edge["target"] == str(rows[1].id)


def test_graph_rail_handles_empty_corpus(
    client: TestClient, stub_session: StubSession
) -> None:
    stub_session.set_rows([])
    resp = client.get("/v1/graph/")
    assert resp.status_code == 200
    body = resp.json()
    assert body == {"nodes": [], "edges": []}


# --------------------------------------------------------------------------
# Node size derivation
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    "popularity,expected_range",
    [
        (0.0, (4, 4)),  # min size
        (50.0, (15, 17)),  # mid
        (100.0, (28, 28)),  # max
    ],
)
def test_graph_node_size_maps_popularity(
    client: TestClient,
    stub_session: StubSession,
    popularity: float,
    expected_range: tuple[int, int],
) -> None:
    rows = [make_row(slug="d", popularity_score=popularity)]
    stub_session.set_rows(rows)

    async def _fake_edges_between(
        self: Any, session: Any, ids: list[uuid.UUID]
    ) -> list[Any]:
        return []

    with patch(
        "datacrawlr.api.routers.graph.RelationshipRepository.edges_between",
        _fake_edges_between,
    ):
        resp = client.get("/v1/graph/?maxNodes=10")

    assert resp.status_code == 200
    size = resp.json()["nodes"][0]["size"]
    assert expected_range[0] <= size <= expected_range[1]
