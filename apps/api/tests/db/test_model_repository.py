"""Integration tests for the Model index repositories.

Same skip-if-no-postgres contract as :mod:`tests.db.test_dataset_repository`
— the shared fixtures live in ``tests/db/conftest.py``.

Coverage:

    * ``ModelRepository.upsert_by_source`` — create + idempotent update.
    * ``BenchmarkScoreRow`` UNIQUE on (model, benchmark, source).
    * ``BenchmarkScoreRepository.leaderboard`` — descending order +
      one model per row.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from datacrawlr.db.repositories.model import (
    BenchmarkScoreRepository,
    ModelRepository,
)
from datacrawlr.models.enums import (
    AccessType,
    BenchmarkName,
    BenchmarkSource,
    ModelAccessType,
    ModelSourcePlatform,
)
from datacrawlr.models.model_card import BenchmarkScore, Model
from datacrawlr.models.orm import BenchmarkScoreRow

pytestmark = pytest.mark.asyncio


def _make_model(**overrides: Any) -> Model:
    """Synthetic Model with per-call unique identity.

    The slug / source_native_id / name / organization all carry a
    fresh random suffix so the dedup layer (huggingface_repo →
    org+name → fuzzy+params) treats successive calls as distinct
    models. Tests that explicitly want a collision pass the same
    overrides into both calls.
    """
    now = datetime.now(UTC)
    suffix = uuid.uuid4().hex[:8]
    base: dict[str, Any] = {
        "model_id": str(uuid.uuid4()),
        "slug": f"test-model-{suffix}",
        "name": f"Test Model {suffix}",
        "description": "Synthetic model for the repo tests.",
        "source_platform": ModelSourcePlatform.HUGGINGFACE,
        "source_url": f"https://huggingface.co/test/{suffix}",
        "source_native_id": f"test/{suffix}",
        "access_type": AccessType.PUBLIC,
        "model_access": ModelAccessType.OPEN_WEIGHTS,
        # Org randomized too — otherwise the org+name fuzzy fallback
        # collapses unrelated test rows when the random name suffixes
        # happen to share a token.
        "organization": f"test-lab-{suffix}",
        "model_family": "test-family",
        "parameters": 7_000_000_000,
        "context_window": 32_000,
        "popularity_score": 50.0,
        "metadata_quality_score": 80.0,
        "indexed_at": now,
        "last_seen_at": now,
    }
    base.update(overrides)
    return Model.model_validate(base)


async def test_upsert_creates_then_updates_in_place(session: AsyncSession) -> None:
    """First call inserts; second call with the same source identity
    updates the existing row and reports ``was_created=False``."""
    repo = ModelRepository()
    model = _make_model()
    row, created = await repo.upsert_by_source(session, model)
    assert created is True
    assert row.slug == model.slug
    first_id = row.id

    # Re-upsert with a tweaked field — same source identity, new popularity.
    same = _make_model(
        slug=model.slug,
        source_platform=model.source_platform,
        source_native_id=model.source_native_id,
        popularity_score=99.9,
    )
    row2, created2 = await repo.upsert_by_source(session, same)
    assert created2 is False
    assert row2.id == first_id
    assert row2.popularity_score == 99.9


async def test_benchmark_score_unique_per_source_triple(
    session: AsyncSession,
) -> None:
    """Two rows with the same ``(model_id, benchmark, source)`` should
    raise IntegrityError on flush — the dedup-on-source uniqueness is
    a hard schema constraint, not a repo-layer convention."""
    repo = ModelRepository()
    row, _ = await repo.upsert_by_source(session, _make_model())

    score_repo = BenchmarkScoreRepository()
    score = BenchmarkScore(
        benchmark=BenchmarkName.MMLU_PRO,
        score=70.0,
        source=BenchmarkSource.VENDOR_REPORTED,
    )
    await score_repo.upsert(session, row.id, score)

    # Side-step the upsert path so we exercise the raw INSERT collision.
    dup = BenchmarkScoreRow(
        model_id=row.id,
        benchmark=BenchmarkName.MMLU_PRO,
        score=71.0,
        source=BenchmarkSource.VENDOR_REPORTED,
    )
    session.add(dup)
    with pytest.raises(IntegrityError):
        await session.flush()
    await session.rollback()


async def test_benchmark_upsert_is_idempotent(session: AsyncSession) -> None:
    """The repo-level upsert collapses the duplicate into an update."""
    repo = ModelRepository()
    row, _ = await repo.upsert_by_source(session, _make_model())
    score_repo = BenchmarkScoreRepository()

    a = BenchmarkScore(
        benchmark=BenchmarkName.MMLU_PRO,
        score=70.0,
        source=BenchmarkSource.VENDOR_REPORTED,
    )
    _, created = await score_repo.upsert(session, row.id, a)
    assert created is True

    b = BenchmarkScore(
        benchmark=BenchmarkName.MMLU_PRO,
        score=72.5,
        source=BenchmarkSource.VENDOR_REPORTED,
        notes="restated by vendor",
    )
    score_row, created2 = await score_repo.upsert(session, row.id, b)
    assert created2 is False
    assert score_row.score == 72.5
    assert score_row.notes == "restated by vendor"


async def test_leaderboard_returns_ordered_rows(session: AsyncSession) -> None:
    """``leaderboard`` joins models with their benchmark score and
    orders by score DESC. Rows that don't have a score for the
    requested benchmark are excluded."""
    repo = ModelRepository()
    score_repo = BenchmarkScoreRepository()

    rows: list[tuple[Any, float]] = []
    for score_value in (45.0, 92.0, 71.0):
        m, _ = await repo.upsert_by_source(session, _make_model())
        await score_repo.upsert(
            session,
            m.id,
            BenchmarkScore(
                benchmark=BenchmarkName.GPQA,
                score=score_value,
                source=BenchmarkSource.OPEN_LLM_LEADERBOARD,
            ),
        )
        rows.append((m, score_value))

    # One model without a GPQA score — must not appear on the board.
    blank, _ = await repo.upsert_by_source(session, _make_model())

    board = await score_repo.leaderboard(session, BenchmarkName.GPQA, limit=10)
    leaderboard_scores = [s.score for _, s in board]
    assert leaderboard_scores == sorted(leaderboard_scores, reverse=True)
    assert leaderboard_scores[0] == 92.0
    leaderboard_ids = {m.id for m, _ in board}
    assert blank.id not in leaderboard_ids
