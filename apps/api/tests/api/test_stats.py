"""Tests for /v1/stats and /v1/stats/domains."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from unittest.mock import patch

from fastapi.testclient import TestClient

from datacrawlr.models.enums import Modality

from .conftest import StubSession


def test_public_stats_aggregates_counters(client: TestClient) -> None:
    """The endpoint stitches together dataset stats + relationship total."""
    indexed_at = datetime(2026, 5, 1, tzinfo=UTC)
    fake_stats = {
        "total_datasets": 42,
        "by_source_platform": {},
        "by_modality": {},
        "total_sources": 5,
        "last_indexed_at": indexed_at,
    }

    async def _fake_stats(self: Any, session: Any) -> dict[str, Any]:
        return fake_stats

    async def _fake_total(self: Any, session: Any) -> int:
        return 123

    with patch(
        "datacrawlr.api.routers.stats.DatasetRepository.stats", _fake_stats
    ), patch(
        "datacrawlr.api.routers.stats.RelationshipRepository.total", _fake_total
    ), patch(
        "datacrawlr.api.routers.stats.cache_get_json", return_value=None
    ), patch(
        "datacrawlr.api.routers.stats.cache_set_json", return_value=None
    ):
        resp = client.get("/v1/stats")

    assert resp.status_code == 200, resp.text
    body = resp.json()
    # camelCase wire format
    assert body["totalDatasets"] == 42
    assert body["totalSources"] == 5
    assert body["totalRelationships"] == 123
    assert body["lastUpdatedAt"].startswith("2026-05-01")


def test_domain_stats_rollup_matches_modality_counts(
    client: TestClient, stub_session: StubSession
) -> None:
    """Each domain row reports the sum of its mapped Modality buckets.

    Total across all 8 domains should equal the sum of all modality
    counts (modulo modalities not assigned to any domain — there are
    none in the current map).
    """
    # GROUP BY modality result the route's SQLAlchemy executes.
    stub_session.set_rows(
        [
            (Modality.TEXT, 100),
            (Modality.IMAGE, 60),
            (Modality.VIDEO, 5),
            (Modality.AUDIO, 20),
            (Modality.TABULAR, 30),
            (Modality.MULTIMODAL, 10),
            (Modality.OTHER, 7),
            (Modality.TIME_SERIES, 12),
            (Modality.GRAPH, 4),
        ]
    )

    with patch(
        "datacrawlr.api.routers.stats.cache_get_json", return_value=None
    ), patch(
        "datacrawlr.api.routers.stats.cache_set_json", return_value=None
    ):
        resp = client.get("/v1/stats/domains")
    assert resp.status_code == 200, resp.text

    rows = resp.json()
    by_slug = {row["slug"]: row for row in rows}
    assert by_slug["nlp"]["count"] == 100
    # CV rolls up IMAGE + VIDEO.
    assert by_slug["cv"]["count"] == 65
    assert by_slug["audio"]["count"] == 20
    assert by_slug["tabular"]["count"] == 30
    assert by_slug["multimodal"]["count"] == 10
    # RL borrows the OTHER bucket as a best-effort proxy.
    assert by_slug["rl"]["count"] == 7
    assert by_slug["time-series"]["count"] == 12
    assert by_slug["graph"]["count"] == 4

    # The sum of every domain count should equal the sum of the
    # input modality counts (no modality dropped on the floor).
    total = sum(row["count"] for row in rows)
    assert total == 100 + 60 + 5 + 20 + 30 + 10 + 7 + 12 + 4

    # Icon + modalities round-trip into the camelCase payload.
    nlp = by_slug["nlp"]
    assert nlp["icon"] == "file-text"
    assert nlp["modalities"] == ["text"]


def test_domain_stats_cache_hit_skips_db(
    client: TestClient, stub_session: StubSession
) -> None:
    cached = [
        {
            "slug": "nlp",
            "label": "NLP",
            "icon": "file-text",
            "count": 7,
            "modalities": ["text"],
        }
    ]
    with patch(
        "datacrawlr.api.routers.stats.cache_get_json", return_value=cached
    ), patch(
        "datacrawlr.api.routers.stats.cache_set_json", return_value=None
    ):
        resp = client.get("/v1/stats/domains")
    assert resp.status_code == 200
    body = resp.json()
    assert body[0]["slug"] == "nlp"
    assert body[0]["count"] == 7
    # No DB queries since the cache short-circuited.
    assert stub_session.executed == []
