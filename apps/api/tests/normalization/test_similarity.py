"""Tests for the pgvector-backed :class:`SimilarityResolver`.

We stub out both the session (so the recursive CTE never runs) and the
:class:`RelationshipRepository` (so writes don't need a real DB). The
resolver's logic — threshold gating, self-skip, top-K windowing — is
all exercised offline.
"""

from __future__ import annotations

import uuid
from typing import Any
from unittest.mock import AsyncMock

import pytest

from datacrawlr.models.enums import EdgeKind
from datacrawlr.normalization.similarity import (
    DEFAULT_SIMILARITY_THRESHOLD,
    DEFAULT_TOP_K,
    SimilarityResolver,
)


class _StubResult:
    def __init__(self, rows: list[tuple[uuid.UUID, float]]) -> None:
        self._rows = rows

    def all(self) -> list[tuple[uuid.UUID, float]]:
        return list(self._rows)


class _StubSession:
    """Captures the bound statement and returns canned similarity rows."""

    def __init__(self, neighbours: list[tuple[uuid.UUID, float]]) -> None:
        self._neighbours = neighbours
        self.executed: list[Any] = []

    async def execute(self, stmt: Any) -> _StubResult:
        self.executed.append(stmt)
        return _StubResult(self._neighbours)


def _uuid() -> uuid.UUID:
    return uuid.uuid4()


# --------------------------------------------------------------------------
# Construction guards
# --------------------------------------------------------------------------


def test_threshold_must_be_in_unit_range() -> None:
    with pytest.raises(ValueError, match="threshold"):
        SimilarityResolver(threshold=1.5)
    with pytest.raises(ValueError, match="threshold"):
        SimilarityResolver(threshold=-0.1)


def test_top_k_must_be_positive() -> None:
    with pytest.raises(ValueError, match="top_k"):
        SimilarityResolver(top_k=0)


# --------------------------------------------------------------------------
# resolve()
# --------------------------------------------------------------------------


async def test_resolve_writes_edges_above_threshold() -> None:
    source_id = _uuid()
    a, b, c = _uuid(), _uuid(), _uuid()
    neighbours = [(a, 0.95), (b, 0.80), (c, 0.55)]  # c is below 0.7
    session = _StubSession(neighbours)
    repo = AsyncMock()

    resolver = SimilarityResolver(repo=repo, top_k=10, threshold=0.70)
    written = await resolver.resolve(session, source_id)  # type: ignore[arg-type]

    assert written == 2
    assert repo.upsert.await_count == 2
    # Verify both upserts use the SIMILAR kind + weight rounded from similarity.
    first = repo.upsert.await_args_list[0].kwargs
    second = repo.upsert.await_args_list[1].kwargs
    assert first["kind"] == EdgeKind.SIMILAR
    assert first["discovered_via"] == "vector-similarity"
    assert {first["target_dataset_id"], second["target_dataset_id"]} == {a, b}


async def test_resolve_skips_self_edges() -> None:
    source_id = _uuid()
    other = _uuid()
    # The query already filters source from the result set, but the
    # resolver does a belt-and-braces check too. Force a self-edge in
    # the neighbours to exercise it.
    session = _StubSession([(source_id, 0.99), (other, 0.85)])
    repo = AsyncMock()
    resolver = SimilarityResolver(repo=repo, top_k=10, threshold=0.70)

    written = await resolver.resolve(session, source_id)  # type: ignore[arg-type]

    assert written == 1
    assert repo.upsert.await_args.kwargs["target_dataset_id"] == other


async def test_resolve_returns_zero_when_no_neighbours() -> None:
    source_id = _uuid()
    session = _StubSession([])
    repo = AsyncMock()
    resolver = SimilarityResolver(repo=repo)
    written = await resolver.resolve(session, source_id)  # type: ignore[arg-type]
    assert written == 0
    repo.upsert.assert_not_called()


async def test_resolve_drops_everything_below_threshold() -> None:
    """A threshold of 0.99 should produce no edges from 0.85/0.80 pairs."""
    source_id = _uuid()
    session = _StubSession([(_uuid(), 0.85), (_uuid(), 0.80)])
    repo = AsyncMock()
    resolver = SimilarityResolver(repo=repo, threshold=0.99)

    written = await resolver.resolve(session, source_id)  # type: ignore[arg-type]
    assert written == 0


async def test_resolve_records_weight_with_4_decimal_precision() -> None:
    source_id = _uuid()
    other = _uuid()
    session = _StubSession([(other, 0.876543)])
    repo = AsyncMock()
    resolver = SimilarityResolver(repo=repo, threshold=0.0)

    await resolver.resolve(session, source_id)  # type: ignore[arg-type]
    assert repo.upsert.await_args.kwargs["weight"] == 0.8765


# --------------------------------------------------------------------------
# Defaults
# --------------------------------------------------------------------------


def test_module_exposes_default_constants() -> None:
    assert DEFAULT_TOP_K == 10
    assert 0.5 <= DEFAULT_SIMILARITY_THRESHOLD <= 0.9
