"""Tests for /v1/stats."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from unittest.mock import patch

from fastapi.testclient import TestClient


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
