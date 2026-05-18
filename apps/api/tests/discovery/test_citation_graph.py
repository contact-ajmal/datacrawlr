"""CitationGraph BFS tests.

Driving the walker end-to-end would need a live DB + worker; the tests
instead patch the three integration points (DOIResolver, the normalize
inner task, and the relationship repo) so each branch of the walk is
exercised in isolation. The BFS scheduling logic itself is the unit
under test.
"""

from __future__ import annotations

import uuid
from typing import Any, ClassVar
from unittest.mock import AsyncMock, patch

import pytest

from datacrawlr.discovery.citation_graph import CitationGraph, WalkResult
from datacrawlr.models.enums import SourcePlatform

# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------


def _fake_raw(doi: str) -> Any:
    """Minimal RawDataset stand-in. The walker only reads
    ``source_platform`` + ``model_dump`` from it."""

    class _Raw:
        source_platform = SourcePlatform.ZENODO

        def model_dump(self, mode: str = "json") -> dict[str, Any]:
            return {"doi": doi, "source_platform": "zenodo"}

    return _Raw()


def _patch_persistence(
    *,
    new_row_ids: dict[str, uuid.UUID],
) -> Any:
    """Stub the normalize call and the relationship-repo upsert.

    ``new_row_ids`` maps each DOI to the UUID we want the normalize
    "result" to report. Missing DOIs return ``status="skipped"`` so the
    walker treats them as unresolved.
    """

    async def _fake_normalize(payload: dict[str, Any], _platform: str) -> dict[str, Any]:
        doi = payload.get("doi") or ""
        if doi in new_row_ids:
            return {
                "status": "created",
                "dataset_id": str(new_row_ids[doi]),
                "slug": f"slug-for-{doi}",
            }
        return {"status": "skipped"}

    # The walker also re-reads ``DatasetRow`` after persistence — give it
    # a session.get stub that returns something with empty references so
    # the BFS doesn't fan out further than the test expects.
    class _Row:
        derived_from: ClassVar[list[str]] = []
        related_to: ClassVar[list[str]] = []
        citation: str | None = None
        doi: str | None = None

    async def _fake_session_get(_cls: Any, _id: Any) -> Any:
        return _Row()

    class _SmCtx:
        async def __aenter__(self) -> Any:
            return _Session()

        async def __aexit__(self, *exc: Any) -> None:
            return None

    class _Session:
        async def execute(self, _stmt: Any) -> Any:
            class _R:
                def all(self_inner) -> list[Any]:
                    return []

            return _R()

        async def get(self, cls: Any, id_: Any) -> Any:
            return await _fake_session_get(cls, id_)

        async def commit(self) -> None:
            return None

    def _fake_sessionmaker() -> Any:
        return _SmCtx

    return _fake_normalize, _fake_sessionmaker


# --------------------------------------------------------------------------
# Tests
# --------------------------------------------------------------------------


async def test_walker_resolves_each_seed_doi() -> None:
    seed_a = "10.1234/a"
    seed_b = "10.1234/b"
    new_id_a = uuid.uuid4()
    new_id_b = uuid.uuid4()
    new_row_ids = {seed_a: new_id_a, seed_b: new_id_b}

    resolver = AsyncMock()
    resolver.resolve.side_effect = lambda doi: _fake_raw(doi)

    repo = AsyncMock()

    fake_normalize, fake_sm = _patch_persistence(new_row_ids=new_row_ids)

    with patch(
        "datacrawlr.discovery.citation_graph._normalize_inner",
        fake_normalize,
        create=True,
    ), patch(
        "datacrawlr.discovery.citation_graph.get_sessionmaker",
        fake_sm,
    ):
        walker = CitationGraph(resolver=resolver, repo=repo)
        result = await walker.expand(seed_dois=[seed_a, seed_b], depth=1)

    assert isinstance(result, WalkResult)
    assert result.seeds == 2
    assert result.resolved == 2
    assert result.persisted == 2
    assert result.failed == 0


async def test_walker_skips_already_known_dois() -> None:
    """DOIs already on a canonical row don't get re-resolved.

    We force-populate the "known" set by returning a known DOI from
    the session's execute() shim.
    """
    seed = "10.1234/already-have"

    resolver = AsyncMock()
    resolver.resolve.side_effect = AssertionError(
        "should never be called for a known DOI"
    )

    class _Session:
        async def execute(self, _stmt: Any) -> Any:
            class _R:
                def all(self_inner) -> list[Any]:
                    return [(seed,)]

            return _R()

        async def get(self, _cls: Any, _id: Any) -> Any:
            return None

        async def commit(self) -> None:
            return None

    class _SmCtx:
        async def __aenter__(self) -> Any:
            return _Session()

        async def __aexit__(self, *exc: Any) -> None:
            return None

    with patch(
        "datacrawlr.discovery.citation_graph.get_sessionmaker",
        lambda: _SmCtx,
    ):
        walker = CitationGraph(resolver=resolver)
        result = await walker.expand(seed_dois=[seed], depth=1)

    assert result.resolved == 0
    assert result.skipped_already_known == 1


async def test_walker_counts_failures_when_resolver_returns_none() -> None:
    resolver = AsyncMock()
    resolver.resolve.return_value = None

    _, fake_sm = _patch_persistence(new_row_ids={})
    with patch(
        "datacrawlr.discovery.citation_graph.get_sessionmaker", fake_sm
    ):
        walker = CitationGraph(resolver=resolver)
        result = await walker.expand(
            seed_dois=["10.1234/x", "10.1234/y"], depth=1
        )

    assert result.failed == 2
    assert result.resolved == 0
    assert result.persisted == 0


async def test_walker_respects_max_expansions_budget() -> None:
    """``max_expansions`` caps the work even when DOIs remain in the
    frontier. The walker stops cleanly and returns counters for what
    it did manage."""
    resolver = AsyncMock()
    resolver.resolve.side_effect = lambda doi: _fake_raw(doi)
    new_row_ids = {f"10.1234/{i}": uuid.uuid4() for i in range(10)}

    fake_normalize, fake_sm = _patch_persistence(new_row_ids=new_row_ids)
    with patch(
        "datacrawlr.discovery.citation_graph._normalize_inner",
        fake_normalize,
        create=True,
    ), patch(
        "datacrawlr.discovery.citation_graph.get_sessionmaker",
        fake_sm,
    ):
        walker = CitationGraph(resolver=resolver, max_expansions=3)
        result = await walker.expand(
            seed_dois=list(new_row_ids.keys()), depth=1
        )

    assert result.resolved <= 3
    assert result.persisted <= 3


# --------------------------------------------------------------------------
# Module helpers
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("10.1234/x", "10.1234/x"),
        ("doi:10.1234/x", "10.1234/x"),
        ("https://doi.org/10.1234/x", "10.1234/x"),
        ("not-a-doi", None),
    ],
)
def test_normalise_doi(raw: str, expected: str | None) -> None:
    from datacrawlr.discovery.citation_graph import _normalise_doi

    assert _normalise_doi(raw) == expected
