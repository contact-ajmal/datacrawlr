"""Cross-source deduplication tests.

The matching/merging logic splits into pure-Python helpers (title
normalization, fuzzy similarity, union semantics, score gating) and
DB-touching code paths (``Deduplicator.find_match``,
``Deduplicator.merge``). The pure helpers get parameterized unit tests
here. The DB paths get mocked-session tests for field-priority and
tag-preservation behaviour, so we exercise the merge logic without a
live PostgreSQL.

Full end-to-end coverage against a real database lives in
``tests/db/test_dataset_repository.py`` once the dedup-aware
``upsert_by_source`` path is wired (Phase 5.2 update).
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest

from datacrawlr.models.dataset import Creator, Dataset
from datacrawlr.models.enums import AccessType, Modality
from datacrawlr.models.orm import DatasetRow
from datacrawlr.normalization.dedup import (
    FUZZY_TITLE_THRESHOLD,
    PRIMARY_PROMOTION_DELTA,
    Deduplicator,
    normalize_title,
    title_similarity,
)

# --------------------------------------------------------------------------
# Title helpers
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("ImageNet", "imagenet"),
        ("  ImageNet  ", "imagenet"),
        ("Café Reviews", "cafe reviews"),
        ("CIFAR-10!", "cifar 10"),
        ("Multi   Space\tTabs", "multi space tabs"),
        ("foo, bar; baz: qux", "foo bar baz qux"),
        ("", ""),
    ],
)
def test_normalize_title(raw: str, expected: str) -> None:
    assert normalize_title(raw) == expected


@pytest.mark.parametrize(
    ("a", "b", "above"),
    [
        # Identical strings — score = 1.0
        ("ImageNet", "ImageNet", FUZZY_TITLE_THRESHOLD),
        # Token-order tolerant — token_sort_ratio handles "X Y" vs "Y X"
        ("Common Voice", "Voice Common", FUZZY_TITLE_THRESHOLD),
        # Diacritic + case fold both should normalize away
        ("Café Reviews", "cafe reviews", FUZZY_TITLE_THRESHOLD),
        # Punctuation diff stays above threshold
        ("CIFAR-10", "CIFAR 10!", FUZZY_TITLE_THRESHOLD),
    ],
)
def test_title_similarity_above_threshold(a: str, b: str, above: float) -> None:
    assert title_similarity(a, b) >= above


@pytest.mark.parametrize(
    ("a", "b"),
    [
        ("ImageNet", "WikiText"),
        ("Common Voice", "Common Crawl"),
        ("MNIST", "Fashion-MNIST"),  # close but not the same dataset
        ("", "anything"),
        ("anything", ""),
    ],
)
def test_title_similarity_below_threshold(a: str, b: str) -> None:
    assert title_similarity(a, b) < FUZZY_TITLE_THRESHOLD


# --------------------------------------------------------------------------
# Find match — DOI / checksum / title cascade
# --------------------------------------------------------------------------


def _ds(**overrides: Any) -> Dataset:
    now = datetime.now(UTC)
    base: dict[str, Any] = {
        "dataset_id": "test-1",
        "slug": "test-1",
        "name": "Test Dataset",
        "description": "A test dataset.",
        "source_platform": "huggingface",
        "source_url": "https://example.test/x",
        "source_native_id": "x",
        "access_type": AccessType.PUBLIC,
        "modality": Modality.TEXT,
        "creators": [Creator(name="Alice")],
        "indexed_at": now,
        "last_seen_at": now,
    }
    base.update(overrides)
    return Dataset.model_validate(base)


def _row(**overrides: Any) -> DatasetRow:
    """Build a DatasetRow without touching the DB.

    DatasetRow.__init__ accepts kwargs for mapped columns; we set what
    the matcher actually inspects (id, name, doi, checksum, modality,
    creators).
    """
    defaults: dict[str, Any] = {
        "id": uuid.uuid4(),
        "slug": "row-slug",
        "name": "Row Dataset",
        "description": "row desc",
        "source_platform": "huggingface",
        "source_url": "https://example.test/r",
        "source_native_id": "r",
        "access_type": AccessType.PUBLIC,
        "modality": Modality.TEXT.value,
        "indexed_at": datetime.now(UTC),
        "last_seen_at": datetime.now(UTC),
        "tags": [],
        "ml_task": [],
        "domain": [],
        "file_formats": [],
        "language": [],
        "creators": [],
        "derived_from": [],
        "related_to": [],
        "warnings": [],
        "api_available": False,
        "benchmark_available": False,
        "metadata_quality_score": 0.0,
        "popularity_score": 0.0,
        "freshness_score": 0.0,
        "citations_count": 0,
    }
    defaults.update(overrides)
    return DatasetRow(**defaults)


def _mock_session_returning(*scalars: Any) -> AsyncMock:
    """Build an AsyncSession-shaped mock whose ``execute()`` returns the
    given scalars in order across successive calls. Each call's result
    supports both ``.scalar_one_or_none()`` and ``.scalars().all()`` so
    the same mock works for single and many fetches.
    """
    session = AsyncMock()
    results = []
    for value in scalars:
        res = MagicMock()
        if isinstance(value, list):
            res.scalar_one_or_none.return_value = None
            res.scalars.return_value.all.return_value = value
        else:
            res.scalar_one_or_none.return_value = value
            res.scalars.return_value.all.return_value = []
        results.append(res)
    session.execute = AsyncMock(side_effect=results)
    return session


async def test_find_match_doi_wins() -> None:
    """A DOI hit short-circuits before any title work."""
    target = _row(doi="10.1234/exact", name="something else", creators=[{"name": "Bob"}])
    session = _mock_session_returning(target)
    dedup = Deduplicator()
    match = await dedup.find_match(session, _ds(doi="10.1234/exact"))
    assert match is target
    # We stopped at strategy 1 — only one execute call.
    assert session.execute.await_count == 1


async def test_find_match_checksum_after_doi_miss() -> None:
    """No DOI → falls through to checksum lookup."""
    target = _row(checksum="abc123", name="Target")
    session = _mock_session_returning(
        None,  # DOI miss
        target,  # Checksum hit
    )
    match = await Deduplicator().find_match(
        session,
        _ds(doi="10.1234/missing", checksum="abc123"),
    )
    assert match is target
    assert session.execute.await_count == 2


async def test_find_match_title_exact() -> None:
    """Exact-normalized-title + same primary creator wins.

    Dataset has no DOI / checksum so the cascade jumps straight to the
    title path — only one execute() call.
    """
    target = _row(
        name="ImageNet",
        creators=[{"name": "Alice"}],
        modality=Modality.TEXT.value,
    )
    session = _mock_session_returning([target])
    match = await Deduplicator().find_match(
        session,
        _ds(name="ImageNet!", creators=[Creator(name="Alice")]),
    )
    assert match is target


async def test_find_match_no_creator_skips_title_cascade() -> None:
    """Title cascade requires a primary creator. Without one, return None."""
    session = _mock_session_returning()  # never called
    match = await Deduplicator().find_match(
        session,
        _ds(name="Some Title", creators=[]),
    )
    assert match is None


async def test_find_match_short_token_no_match() -> None:
    """Titles whose longest token is < 4 chars are too risky for fuzzy
    matching — bail rather than pull half the table."""
    session = _mock_session_returning(None)  # one execute for DOI
    match = await Deduplicator().find_match(
        session,
        _ds(name="abc def", doi=None, creators=[Creator(name="Alice")]),
    )
    assert match is None


# --------------------------------------------------------------------------
# Merge — field priority + tag union + primary promotion
# --------------------------------------------------------------------------


def _link_session() -> AsyncMock:
    """Session mock for merge() — the only execute() call inside merge is
    the existing-link lookup; return ``None`` (no prior link)."""
    session = AsyncMock()
    res = MagicMock()
    res.scalar_one_or_none.return_value = None
    session.execute = AsyncMock(return_value=res)
    session.add = MagicMock()
    session.flush = AsyncMock()
    return session


async def test_merge_backfills_nulls_from_new() -> None:
    """``existing`` has a null field → ``new``'s value fills it in."""
    existing = _row(
        name="ImageNet",
        doi=None,
        license=None,
        long_description=None,
        organization=None,
    )
    new = _ds(
        name="ImageNet",
        doi="10.1234/new",
        license="MIT",
        long_description="A description.",
        organization="Stanford",
    )
    session = _link_session()
    merged = await Deduplicator().merge(session, existing, new)
    assert merged.doi == "10.1234/new"
    assert merged.license == "MIT"
    assert merged.long_description == "A description."
    assert merged.organization == "Stanford"


async def test_merge_does_not_clobber_existing_with_null() -> None:
    """A thinner ``new`` payload must not overwrite enriched ``existing``."""
    existing = _row(
        doi="10.1234/keep",
        license="Apache-2.0",
        organization="MIT",
    )
    new = _ds(doi=None, license=None, organization=None)
    session = _link_session()
    merged = await Deduplicator().merge(session, existing, new)
    assert merged.doi == "10.1234/keep"
    assert merged.license == "Apache-2.0"
    assert merged.organization == "MIT"


async def test_merge_unions_tags_preserving_order() -> None:
    """Tag union keeps ``existing`` order then appends unseen ``new`` tags."""
    existing = _row(tags=["nlp", "english"])
    new = _ds(tags=["english", "benchmark", "qa"])
    session = _link_session()
    merged = await Deduplicator().merge(session, existing, new)
    assert merged.tags == ["nlp", "english", "benchmark", "qa"]


async def test_merge_preserves_tags_from_both_sides() -> None:
    """No tag from either side gets dropped."""
    existing = _row(tags=["alpha", "beta", "gamma"])
    new = _ds(tags=["delta", "epsilon"])
    session = _link_session()
    merged = await Deduplicator().merge(session, existing, new)
    assert set(merged.tags) == {"alpha", "beta", "gamma", "delta", "epsilon"}


async def test_merge_unions_creators_by_name() -> None:
    """Creator union dedups by name across dict / Pydantic representations."""
    existing = _row(creators=[{"name": "Alice"}, {"name": "Bob"}])
    new = _ds(creators=[Creator(name="Bob"), Creator(name="Carol")])
    session = _link_session()
    merged = await Deduplicator().merge(session, existing, new)
    names = {c.get("name") if isinstance(c, dict) else c.name for c in merged.creators}
    assert names == {"Alice", "Bob", "Carol"}


async def test_merge_takes_max_quality_scores() -> None:
    """Quality / popularity / freshness all promote to the higher value."""
    existing = _row(
        metadata_quality_score=50.0,
        popularity_score=80.0,
        freshness_score=10.0,
    )
    new = _ds(
        metadata_quality_score=70.0,
        popularity_score=30.0,
        freshness_score=95.0,
    )
    session = _link_session()
    merged = await Deduplicator().merge(session, existing, new)
    assert merged.metadata_quality_score == 70.0
    assert merged.popularity_score == 80.0
    assert merged.freshness_score == 95.0


async def test_merge_adds_secondary_source_link() -> None:
    """A non-primary :class:`DatasetSourceLink` gets added for the new source."""
    existing = _row(source_platform="huggingface", source_native_id="hf/x")
    new = _ds(source_platform="zenodo", source_native_id="123", source_url="https://zenodo.org/123")
    session = _link_session()
    merged = await Deduplicator().merge(session, existing, new)
    # The merge implementation must have added one DatasetSourceLink.
    added_links = [
        call.args[0]
        for call in session.add.call_args_list
        if call.args and getattr(call.args[0], "__tablename__", "") == "dataset_source_links"
    ]
    assert len(added_links) == 1
    link = added_links[0]
    assert link.source_platform == "zenodo"
    assert link.source_native_id == "123"
    assert link.is_primary is False
    # Existing canonical's primary source is unchanged.
    assert merged.source_platform == "huggingface"


async def test_merge_promotes_primary_when_new_quality_dominates() -> None:
    """When new beats existing by ``PRIMARY_PROMOTION_DELTA`` points, the
    new source takes the primary slot."""
    existing = _row(
        source_platform="kaggle",
        source_native_id="old",
        source_url="https://kaggle.com/old",
        metadata_quality_score=40.0,
    )
    new = _ds(
        source_platform="huggingface",
        source_native_id="new",
        source_url="https://huggingface.co/new",
        metadata_quality_score=40.0 + PRIMARY_PROMOTION_DELTA + 1,
    )
    # The promotion path queries existing primary links to clear them.
    # _link_session() returns None for the merge link lookup; we also
    # need scalars().all() to return an empty iterable for _reset_primary.
    session = AsyncMock()
    res = MagicMock()
    res.scalar_one_or_none.return_value = None
    res.scalars.return_value.all.return_value = []
    session.execute = AsyncMock(return_value=res)
    session.add = MagicMock()
    session.flush = AsyncMock()

    merged = await Deduplicator().merge(session, existing, new)
    assert merged.source_platform == "huggingface"
    assert merged.source_native_id == "new"


async def test_merge_keeps_primary_when_quality_close() -> None:
    """Within ``PRIMARY_PROMOTION_DELTA`` the primary source is untouched."""
    existing = _row(
        source_platform="kaggle",
        source_native_id="old",
        metadata_quality_score=70.0,
    )
    new = _ds(
        source_platform="huggingface",
        source_native_id="new",
        # Within delta — must not promote.
        metadata_quality_score=70.0 + PRIMARY_PROMOTION_DELTA - 1,
    )
    session = _link_session()
    merged = await Deduplicator().merge(session, existing, new)
    assert merged.source_platform == "kaggle"
    assert merged.source_native_id == "old"
