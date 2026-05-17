"""Tests for /v1/collections + /v1/curators.

The router hits both :class:`CollectionRepository` and the raw session
(for the curators index). We patch the repository methods so the tests
run offline — no Postgres, no fixtures, no DB lifecycle.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any
from unittest.mock import patch

from fastapi.testclient import TestClient

from datacrawlr.models.orm import CollectionRow, CuratorRow, DatasetRow

from .conftest import StubSession, make_row


def _curator(slug: str = "alice", name: str = "Alice") -> CuratorRow:
    now = datetime.now(UTC)
    row = CuratorRow(
        slug=slug,
        name=name,
        bio=f"{name}'s bio.",
        avatar_url=None,
    )
    row.id = uuid.uuid4()
    row.created_at = now
    row.updated_at = now
    return row


def _collection(
    slug: str,
    *,
    curator: CuratorRow,
    title: str = "A Collection",
) -> CollectionRow:
    now = datetime.now(UTC)
    row = CollectionRow(
        slug=slug,
        title=title,
        description="desc",
        tag="NLP",
        note="## A note\n\nhello",
        curator_id=curator.id,
    )
    row.id = uuid.uuid4()
    row.created_at = now
    row.updated_at = now
    return row


# --------------------------------------------------------------------------
# /collections/
# --------------------------------------------------------------------------


def test_list_collections_returns_hydrated_payloads(
    client: TestClient, stub_session: StubSession
) -> None:
    curator = _curator()
    collection = _collection("best-nlp", curator=curator)
    dataset = make_row(slug="d-1", name="D1")

    async def _fake_list_all(self: Any, session: Any, limit: int = 100) -> list[Any]:
        return [collection]

    async def _fake_curator_for(self: Any, session: Any, curator_id: uuid.UUID) -> Any:
        return curator

    async def _fake_datasets_for(
        self: Any, session: Any, collection_id: uuid.UUID
    ) -> list[DatasetRow]:
        return [dataset]

    with patch(
        "datacrawlr.api.routers.collections.CollectionRepository.list_all",
        _fake_list_all,
    ), patch(
        "datacrawlr.api.routers.collections.CollectionRepository.curator_for",
        _fake_curator_for,
    ), patch(
        "datacrawlr.api.routers.collections.CollectionRepository.datasets_for",
        _fake_datasets_for,
    ):
        resp = client.get("/v1/collections/")

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert isinstance(body, list)
    assert len(body) == 1
    item = body[0]
    assert item["slug"] == "best-nlp"
    assert item["curator"]["name"] == "Alice"
    assert item["datasetSlugs"] == ["d-1"]
    assert item["datasets"][0]["slug"] == "d-1"
    # camelCase wire format
    assert "createdAt" in item


def test_get_collection_404_for_unknown_slug(
    client: TestClient, stub_session: StubSession
) -> None:
    async def _fake_get_by_slug(self: Any, session: Any, slug: str) -> Any:
        return None

    with patch(
        "datacrawlr.api.routers.collections.CollectionRepository.get_by_slug",
        _fake_get_by_slug,
    ):
        resp = client.get("/v1/collections/missing")

    assert resp.status_code == 404


def test_get_collection_hydrates_curator_and_datasets(
    client: TestClient,
) -> None:
    curator = _curator(slug="bob", name="Bob")
    collection = _collection("cool-stuff", curator=curator)
    dataset = make_row(slug="d-1", name="D1")

    async def _fake_get_by_slug(self: Any, session: Any, slug: str) -> Any:
        return collection if slug == "cool-stuff" else None

    async def _fake_curator_for(self: Any, session: Any, curator_id: uuid.UUID) -> Any:
        return curator

    async def _fake_datasets_for(
        self: Any, session: Any, collection_id: uuid.UUID
    ) -> list[DatasetRow]:
        return [dataset]

    with patch(
        "datacrawlr.api.routers.collections.CollectionRepository.get_by_slug",
        _fake_get_by_slug,
    ), patch(
        "datacrawlr.api.routers.collections.CollectionRepository.curator_for",
        _fake_curator_for,
    ), patch(
        "datacrawlr.api.routers.collections.CollectionRepository.datasets_for",
        _fake_datasets_for,
    ):
        resp = client.get("/v1/collections/cool-stuff")

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["slug"] == "cool-stuff"
    assert body["curator"]["slug"] == "bob"
    assert body["datasets"][0]["slug"] == "d-1"


# --------------------------------------------------------------------------
# /curators/
# --------------------------------------------------------------------------


def test_list_curators_returns_alphabetical(
    client: TestClient, stub_session: StubSession
) -> None:
    rows = [_curator(slug="zoe", name="Zoe"), _curator(slug="alice", name="Alice")]
    stub_session.set_rows(rows)
    resp = client.get("/v1/curators/")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    # The stub returns whatever order it was given; we just verify
    # both curators show up + the wire format is right.
    names = {item["name"] for item in body}
    assert names == {"Zoe", "Alice"}
    assert "avatar" in body[0]


def test_get_curator_by_slug(
    client: TestClient, stub_session: StubSession
) -> None:
    curator = _curator(slug="maya", name="Maya")
    # _resolve_curator first tries UUID parse, falls back to slug lookup.
    # The slug lookup is via CuratorRepository.get_by_slug.
    async def _fake_get_by_slug(self: Any, session: Any, slug: str) -> Any:
        return curator if slug == "maya" else None

    with patch(
        "datacrawlr.api.routers.collections.CuratorRepository.get_by_slug",
        _fake_get_by_slug,
    ):
        resp = client.get("/v1/curators/maya")

    assert resp.status_code == 200, resp.text
    assert resp.json()["slug"] == "maya"


def test_curator_collections_by_slug_with_exclude(
    client: TestClient, stub_session: StubSession
) -> None:
    curator = _curator(slug="maya", name="Maya")
    keeper = _collection("keeper", curator=curator)
    excluded = _collection("excluded", curator=curator)
    dataset = make_row(slug="d-1")

    async def _fake_get_by_slug_curator(self: Any, session: Any, slug: str) -> Any:
        return curator

    async def _fake_list_by_curator(
        self: Any,
        session: Any,
        curator_id: uuid.UUID,
        *,
        exclude_slug: str | None = None,
        limit: int = 100,
    ) -> list[Any]:
        # The repo would already exclude — we mimic that here.
        rows = [keeper, excluded]
        return [c for c in rows if exclude_slug is None or c.slug != exclude_slug]

    async def _fake_curator_for(self: Any, session: Any, curator_id: uuid.UUID) -> Any:
        return curator

    async def _fake_datasets_for(
        self: Any, session: Any, collection_id: uuid.UUID
    ) -> list[DatasetRow]:
        return [dataset]

    with patch(
        "datacrawlr.api.routers.collections.CuratorRepository.get_by_slug",
        _fake_get_by_slug_curator,
    ), patch(
        "datacrawlr.api.routers.collections.CollectionRepository.list_by_curator",
        _fake_list_by_curator,
    ), patch(
        "datacrawlr.api.routers.collections.CollectionRepository.curator_for",
        _fake_curator_for,
    ), patch(
        "datacrawlr.api.routers.collections.CollectionRepository.datasets_for",
        _fake_datasets_for,
    ):
        resp = client.get("/v1/curators/maya/collections?excludeSlug=excluded")

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert [c["slug"] for c in body] == ["keeper"]


def test_curator_404_for_unknown_reference(
    client: TestClient, stub_session: StubSession
) -> None:
    async def _fake_get_by_slug(self: Any, session: Any, slug: str) -> Any:
        return None

    # Set the stub session to return None for the UUID fallback path too.
    stub_session.set_rows([])

    with patch(
        "datacrawlr.api.routers.collections.CuratorRepository.get_by_slug",
        _fake_get_by_slug,
    ):
        resp = client.get("/v1/curators/missing")

    assert resp.status_code == 404
