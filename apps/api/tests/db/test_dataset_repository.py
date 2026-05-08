"""Integration tests for ``DatasetRepository``.

These tests need a live postgres+pgvector instance — see
``tests/db/conftest.py`` for the connection contract and skip logic.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from datacrawlr.api.schemas.search import SearchFilters, UpdatedWithin
from datacrawlr.db.repositories.dataset import DatasetRepository
from datacrawlr.models.dataset import Dataset
from datacrawlr.models.enums import AccessType, LicenseType, MLTask, Modality

pytestmark = pytest.mark.asyncio


def _make_dataset(**overrides: Any) -> Dataset:
    now = datetime.now(UTC)
    base: dict[str, Any] = {
        "dataset_id": str(uuid.uuid4()),
        "slug": f"test-{uuid.uuid4().hex[:8]}",
        "name": "Test Dataset",
        "description": "A small synthetic dataset used by the repo tests.",
        "long_description": None,
        "source_platform": "huggingface",
        "source_url": "https://huggingface.co/datasets/test",
        "source_native_id": f"test/{uuid.uuid4().hex[:8]}",
        "license": "mit",
        "license_type": LicenseType.PERMISSIVE,
        "access_type": AccessType.PUBLIC,
        "tags": ["test", "synthetic"],
        "modality": Modality.TEXT,
        "ml_task": [MLTask.CLASSIFICATION],
        "indexed_at": now,
        "last_seen_at": now,
        "created_at": now - timedelta(days=30),
        "updated_at": now - timedelta(days=1),
        "popularity_score": 50.0,
        "metadata_quality_score": 80.0,
        "freshness_score": 90.0,
        "downloads_count": 1000,
    }
    base.update(overrides)
    return Dataset.model_validate(base)


# ---------------------------------------------------------------------------
# Upsert
# ---------------------------------------------------------------------------


async def test_upsert_creates_new_row_when_source_id_unseen(session: AsyncSession) -> None:
    repo = DatasetRepository()
    dataset = _make_dataset()

    row, was_created = await repo.upsert_by_source(session, dataset)

    assert was_created is True
    assert row.id is not None
    assert row.slug == dataset.slug
    assert row.source_platform == "huggingface"
    assert row.source_native_id == dataset.source_native_id
    assert row.last_seen_at is not None


async def test_upsert_updates_existing_row_on_re_appearance(session: AsyncSession) -> None:
    repo = DatasetRepository()
    initial = _make_dataset(name="Initial Name", popularity_score=10.0)
    first_row, first_created = await repo.upsert_by_source(session, initial)
    assert first_created is True
    initial_id = first_row.id
    initial_last_seen = first_row.last_seen_at

    # Same source_platform + source_native_id, changed name and popularity.
    refreshed = _make_dataset(
        slug=initial.slug,
        source_platform=initial.source_platform,
        source_native_id=initial.source_native_id,
        name="Renamed",
        popularity_score=99.0,
    )
    second_row, second_created = await repo.upsert_by_source(session, refreshed)

    assert second_created is False
    assert second_row.id == initial_id  # same row, same PK
    assert second_row.name == "Renamed"
    assert second_row.popularity_score == 99.0
    assert second_row.last_seen_at >= initial_last_seen


async def test_upsert_does_not_clobber_enriched_fields_with_none(
    session: AsyncSession,
) -> None:
    """A thinner crawl shouldn't blank fields the previous one populated."""
    repo = DatasetRepository()
    dataset = _make_dataset(long_description="Original full description.")
    first, _ = await repo.upsert_by_source(session, dataset)
    assert first.long_description == "Original full description."

    # Re-crawl drops the long description (e.g. source API trimmed payload).
    thinner = _make_dataset(
        slug=dataset.slug,
        source_platform=dataset.source_platform,
        source_native_id=dataset.source_native_id,
        long_description=None,
    )
    second, was_created = await repo.upsert_by_source(session, thinner)

    assert was_created is False
    assert second.long_description == "Original full description."


# ---------------------------------------------------------------------------
# Lookups
# ---------------------------------------------------------------------------


async def test_get_by_slug_returns_none_for_unknown_slug(session: AsyncSession) -> None:
    repo = DatasetRepository()
    row = await repo.get_by_slug(session, "definitely-not-a-real-slug")
    assert row is None


async def test_get_by_slug_returns_row(session: AsyncSession) -> None:
    repo = DatasetRepository()
    dataset = _make_dataset()
    await repo.upsert_by_source(session, dataset)

    found = await repo.get_by_slug(session, dataset.slug)
    assert found is not None
    assert found.slug == dataset.slug


# ---------------------------------------------------------------------------
# Discovery rails
# ---------------------------------------------------------------------------


async def test_trending_honors_limit_and_orders_by_popularity(session: AsyncSession) -> None:
    repo = DatasetRepository()
    for popularity in (10.0, 50.0, 80.0, 95.0):
        await repo.upsert_by_source(session, _make_dataset(popularity_score=popularity))

    trending = await repo.trending(session, days=30, limit=3)
    assert len(trending) == 3
    scores = [row.popularity_score for row in trending]
    # Scores must come back descending. We don't assert an absolute top
    # value because previously-committed rows in the dev DB may outrank
    # this test's freshly-inserted ones.
    assert scores == sorted(scores, reverse=True)


async def test_recently_updated_honors_limit(session: AsyncSession) -> None:
    repo = DatasetRepository()
    base = datetime.now(UTC)
    for offset in range(5):
        await repo.upsert_by_source(
            session,
            _make_dataset(updated_at=base - timedelta(days=offset)),
        )

    rows = await repo.recently_updated(session, limit=3)
    assert len(rows) == 3
    timestamps = [row.updated_at for row in rows if row.updated_at is not None]
    assert timestamps == sorted(timestamps, reverse=True)


# ---------------------------------------------------------------------------
# Aggregates
# ---------------------------------------------------------------------------


async def test_stats_returns_expected_aggregations(session: AsyncSession) -> None:
    repo = DatasetRepository()
    await repo.upsert_by_source(
        session,
        _make_dataset(source_platform="huggingface", modality=Modality.TEXT),
    )
    await repo.upsert_by_source(
        session,
        _make_dataset(source_platform="huggingface", modality=Modality.IMAGE),
    )
    await repo.upsert_by_source(
        session,
        _make_dataset(source_platform="zenodo", modality=Modality.TABULAR),
    )

    stats = await repo.stats(session)

    assert stats["total_datasets"] >= 3
    assert stats["by_source_platform"].get("huggingface", 0) >= 2
    assert stats["by_source_platform"].get("zenodo", 0) >= 1
    assert stats["by_modality"].get("text", 0) >= 1
    assert stats["by_modality"].get("image", 0) >= 1
    assert stats["by_modality"].get("tabular", 0) >= 1
    assert stats["last_indexed_at"] is not None


# ---------------------------------------------------------------------------
# Search (ILIKE fallback)
# ---------------------------------------------------------------------------


async def test_search_text_with_filters(session: AsyncSession) -> None:
    repo = DatasetRepository()
    await repo.upsert_by_source(
        session,
        _make_dataset(
            name="Pytorch images",
            description="Training images for vision models.",
            modality=Modality.IMAGE,
            popularity_score=70.0,
        ),
    )
    await repo.upsert_by_source(
        session,
        _make_dataset(
            name="Boring spreadsheet",
            description="Tabular ledger of expenses.",
            modality=Modality.TABULAR,
            popularity_score=10.0,
        ),
    )

    rows, total = await repo.search_text(
        session,
        query="images",
        filters=SearchFilters(modality=[Modality.IMAGE], updated_within=UpdatedWithin.ALL),
        limit=10,
        offset=0,
    )
    assert total >= 1
    assert all(row.modality == Modality.IMAGE for row in rows)
    assert any("Pytorch" in row.name for row in rows)
