"""``GET /v1/admin/llm/budget`` smoke test."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from unittest.mock import patch

from fastapi.testclient import TestClient

from datacrawlr.settings import get_settings

ADMIN_KEY = "test-admin-key-zzzz"


def test_llm_budget_endpoint_returns_curated_shape(client: TestClient) -> None:
    """The endpoint wraps :meth:`LLMBudget.status` in the response
    schema. We stub the status method so the test is independent of
    Redis state."""
    settings = get_settings()
    original_key = settings.admin_api_key
    settings.admin_api_key = ADMIN_KEY

    from datacrawlr.enrichment.rate_budget import LLMBudgetStatus

    async def _fake_status(self: Any) -> LLMBudgetStatus:
        return LLMBudgetStatus(
            per_minute_used=5,
            per_minute_limit=18,
            per_minute_remaining=13,
            per_day_used=42,
            per_day_limit=180,
            per_day_remaining=138,
            minute_resets_at=datetime(2026, 5, 18, 12, 31, tzinfo=UTC),
            day_resets_at=datetime(2026, 5, 19, 0, 0, tzinfo=UTC),
        )

    try:
        with patch(
            "datacrawlr.enrichment.rate_budget.LLMBudget.status", _fake_status
        ):
            resp = client.get(
                "/v1/admin/llm/budget",
                headers={"X-Admin-Key": ADMIN_KEY},
            )
    finally:
        settings.admin_api_key = original_key

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["provider"] == settings.llm_provider
    assert body["model"] == settings.llm_model
    assert body["perMinute"] == {"used": 5, "limit": 18, "remaining": 13}
    assert body["perDay"] == {"used": 42, "limit": 180, "remaining": 138}
    assert body["minuteResetsAt"].startswith("2026-05-18T12:31")
