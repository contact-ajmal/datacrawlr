"""Smoke tests for the /v1/models endpoints.

Uses the FastAPI TestClient with the project's stub session
fixture — same pattern as the other API tests. The stub returns
canned ModelRow / DatasetRow / BenchmarkScoreRow sequences per
query so we exercise the response-shape projection end-to-end
without hitting Postgres.
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator, Iterator
from datetime import UTC, datetime
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import AsyncSession

from datacrawlr.api.main import create_app
from datacrawlr.api.routers.search import get_search_client
from datacrawlr.db.session import get_session
from datacrawlr.models.enums import (
    AccessType,
    BenchmarkName,
    BenchmarkSource,
    LicenseType,
    Modality,
    ModelAccessType,
    ModelRelationKind,
    ModelSourcePlatform,
)
from datacrawlr.models.orm import (
    BenchmarkScoreRow,
    DatasetRow,
    ModelDatasetLink,
    ModelRow,
)


def _make_model_row(**overrides: Any) -> ModelRow:
    now = datetime.now(UTC)
    base: dict[str, Any] = {
        "id": uuid.uuid4(),
        "slug": "test-model",
        "name": "test/model",
        "description": "synthetic test model",
        "source_platform": ModelSourcePlatform.HUGGINGFACE.value,
        "source_url": "https://huggingface.co/test/model",
        "source_native_id": "test/model",
        "access_type": AccessType.PUBLIC.value,
        "model_access": ModelAccessType.OPEN_WEIGHTS.value,
        "license_type": LicenseType.PERMISSIVE.value,
        "creators": [],
        "tags": [],
        "modalities_input": [Modality.TEXT.value],
        "modalities_output": [Modality.TEXT.value],
        "languages": ["en"],
        "quantizations": [],
        "trained_on_dataset_slugs": [],
        "finetuned_on_dataset_slugs": [],
        "parameters": 7_000_000_000,
        "context_window": 32_000,
        "popularity_score": 50.0,
        "freshness_score": 70.0,
        "metadata_quality_score": 80.0,
        "composite_score": 75.0,
        "composite_rank": 1,
        "free_tier_available": False,
        "organization": "test-org",
        "warnings": [],
        "ai_insights": [],
        "deprecated": False,
        "indexed_at": now,
        "last_seen_at": now,
    }
    base.update(overrides)
    return ModelRow(**base)


class _QueuedSession:
    """Returns a different rows payload per ``execute`` call.

    Tests register a list of result-row lists in execution order so
    multi-query endpoints (list+count, model+benchmarks, etc) get
    their own canned payload per call.
    """

    def __init__(self, queue: list[Any] | None = None) -> None:
        self._queue: list[Any] = list(queue or [])
        self.calls = 0

    def set_queue(self, queue: list[Any]) -> None:
        self._queue = list(queue)
        self.calls = 0

    async def execute(self, stmt: Any) -> Any:
        rows = (
            self._queue[self.calls]
            if self.calls < len(self._queue)
            else self._queue[-1] if self._queue else []
        )
        self.calls += 1

        class _Result:
            def scalar_one(self_inner) -> Any:
                return rows[0] if rows else None

            def scalar_one_or_none(self_inner) -> Any:
                return rows[0] if rows else None

            def scalars(self_inner) -> Any:
                class _Scalars:
                    def all(self_inner2) -> Any:
                        return rows

                    def first(self_inner2) -> Any:
                        return rows[0] if rows else None

                return _Scalars()

            def all(self_inner) -> Any:
                return rows

        return _Result()

    async def commit(self) -> None: ...

    async def rollback(self) -> None: ...

    async def close(self) -> None: ...

    async def get(self, model: Any, key: Any) -> Any:
        # Used by the detail handler via repo.get_by_slug indirectly;
        # /models/{slug} actually goes through SELECT so this is a
        # fallback for any code path that uses ``session.get``.
        rows = self._queue[0] if self._queue else []
        return rows[0] if rows else None


@pytest.fixture
def queued_client() -> Iterator[tuple[TestClient, _QueuedSession]]:
    session = _QueuedSession()
    app = create_app()
    v1 = app.state.v1

    async def _session_dep() -> AsyncIterator[AsyncSession]:
        yield session  # type: ignore[misc]

    async def _search_dep() -> Any:
        return None

    v1.dependency_overrides[get_session] = _session_dep
    v1.dependency_overrides[get_search_client] = _search_dep

    with TestClient(app) as client:
        yield client, session


# --------------------------------------------------------------------------
# /v1/models/
# --------------------------------------------------------------------------


def test_list_models_returns_camel_case_payload(
    queued_client: tuple[TestClient, _QueuedSession],
) -> None:
    client, session = queued_client
    row = _make_model_row(slug="hf-test-1", name="Test/1")
    # Queue: 1) count subquery, 2) main SELECT.
    session.set_queue([[10], [row]])

    resp = client.get("/v1/models/?limit=5")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["total"] == 10
    assert body["items"][0]["slug"] == "hf-test-1"
    # camelCase wire format end-to-end.
    assert "compositeScore" in body["items"][0]
    assert "modalitiesInput" in body["items"][0]


def test_list_models_search_filter_lands_on_ilike(
    queued_client: tuple[TestClient, _QueuedSession],
) -> None:
    """Free-form search hits the ILIKE branch; the route accepts it
    without 422-ing on the filter parsing."""
    client, session = queued_client
    session.set_queue([[0], []])
    resp = client.get("/v1/models/?search=llama")
    assert resp.status_code == 200


# --------------------------------------------------------------------------
# /v1/models/{slug}
# --------------------------------------------------------------------------


def test_model_detail_includes_benchmark_scores(
    queued_client: tuple[TestClient, _QueuedSession],
) -> None:
    client, session = queued_client
    row = _make_model_row(slug="hf-test-detail")
    bench = BenchmarkScoreRow(
        id=uuid.uuid4(),
        model_id=row.id,
        benchmark=BenchmarkName.MMLU_PRO,
        score=72.4,
        score_format="percent",
        source=BenchmarkSource.OPEN_LLM_LEADERBOARD,
    )
    # Queue: 1) get_by_slug, 2) list_for_model.
    session.set_queue([[row], [bench]])

    resp = client.get("/v1/models/hf-test-detail")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["slug"] == "hf-test-detail"
    assert body["benchmarkScores"][0]["benchmark"] == "mmlu-pro"
    assert body["benchmarkScores"][0]["score"] == pytest.approx(72.4)


def test_model_detail_404_when_missing(
    queued_client: tuple[TestClient, _QueuedSession],
) -> None:
    client, session = queued_client
    session.set_queue([[]])
    resp = client.get("/v1/models/does-not-exist")
    assert resp.status_code == 404


# --------------------------------------------------------------------------
# /v1/models/leaderboard
# --------------------------------------------------------------------------


def test_leaderboard_orders_and_ranks(
    queued_client: tuple[TestClient, _QueuedSession],
) -> None:
    client, session = queued_client
    rows: list[tuple[ModelRow, BenchmarkScoreRow]] = []
    for i, score in enumerate((95.0, 80.0, 60.0)):
        m = _make_model_row(slug=f"hf-test-{i}", name=f"test/{i}")
        b = BenchmarkScoreRow(
            id=uuid.uuid4(),
            model_id=m.id,
            benchmark=BenchmarkName.MMLU_PRO,
            score=score,
            score_format="percent",
            source=BenchmarkSource.OPEN_LLM_LEADERBOARD,
        )
        rows.append((m, b))
    session.set_queue([rows])

    resp = client.get("/v1/models/leaderboard?benchmark=mmlu-pro&limit=10")
    assert resp.status_code == 200
    items = resp.json()["items"]
    assert [it["rank"] for it in items] == [1, 2, 3]
    assert items[0]["score"] == 95.0


def test_leaderboard_422_on_unknown_benchmark(
    queued_client: tuple[TestClient, _QueuedSession],
) -> None:
    client, _ = queued_client
    resp = client.get("/v1/models/leaderboard?benchmark=not-a-bench")
    assert resp.status_code == 422


# --------------------------------------------------------------------------
# /v1/stats/models
# --------------------------------------------------------------------------


def test_stats_models_aggregates(
    queued_client: tuple[TestClient, _QueuedSession],
) -> None:
    """Patch the cache helpers so the test doesn't pick up a prior
    real Redis value left over from live smoke runs."""
    from unittest.mock import patch

    client, session = queued_client
    # total count, by_access rows, by_org rows, benchmark rows, last_updated
    session.set_queue(
        [
            [12_345],  # total
            [
                (ModelAccessType.OPEN_WEIGHTS.value, 10_000),
                (ModelAccessType.COMMERCIAL_API.value, 2_345),
            ],
            [("meta-llama", 50), ("openai", 30)],
            [(BenchmarkName.MMLU_PRO.value, 95.0, 60.0)],
            [datetime.now(UTC)],
        ]
    )
    with patch(
        "datacrawlr.api.routers.stats.cache_get_json", return_value=None
    ), patch(
        "datacrawlr.api.routers.stats.cache_set_json", return_value=None
    ):
        resp = client.get("/v1/stats/models")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["totalModels"] == 12_345
    assert body["byAccessType"]["open-weights"] == 10_000
    assert "meta-llama" in body["byOrganization"]
    assert body["topBenchmarks"][0]["benchmark"] == "mmlu-pro"


# --------------------------------------------------------------------------
# /v1/datasets/{slug}/models
# --------------------------------------------------------------------------


def test_reverse_lineage_returns_training_links(
    queued_client: tuple[TestClient, _QueuedSession],
) -> None:
    client, session = queued_client
    dataset = DatasetRow(
        id=uuid.uuid4(),
        slug="hf-wikitext",
        name="wikitext",
        description="…",
        source_platform="huggingface",
        source_url="https://huggingface.co/datasets/wikitext",
        source_native_id="wikitext",
        access_type=AccessType.PUBLIC.value,
        creators=[],
        tags=[],
        modality=Modality.TEXT.value,
        ml_task=[],
        domain=[],
        file_formats=[],
        language=[],
        warnings=[],
        derived_from=[],
        related_to=[],
        indexed_at=datetime.now(UTC),
        last_seen_at=datetime.now(UTC),
    )
    model = _make_model_row(slug="hf-test-llm")
    link = ModelDatasetLink(
        id=uuid.uuid4(),
        model_id=model.id,
        dataset_id=dataset.id,
        relation_kind=ModelRelationKind.TRAINED_ON,
        confidence=0.95,
        source="hf-card",
    )
    # 1) get_by_slug dataset, 2) join SELECT
    session.set_queue([[dataset], [(link, model)]])

    resp = client.get("/v1/datasets/hf-wikitext/models?limit=5")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    item = body["items"][0]
    assert item["modelSlug"] == "hf-test-llm"
    assert item["relation"] == "trained-on"
    assert item["confidence"] == "high"
