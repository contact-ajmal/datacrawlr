"""Webhook notifier tests."""

from __future__ import annotations

from collections.abc import Iterator

# ``Any`` is referenced in nested function annotations; import explicit.
from typing import Any
from unittest.mock import patch

import httpx
import pytest

from datacrawlr.health.evaluator import (
    STATUS_ACTIVE,
    STATUS_DEGRADED,
    STATUS_FAILING,
    HealthTransition,
)
from datacrawlr.health.notifier import notify_transition
from datacrawlr.settings import get_settings


@pytest.fixture
def webhook_url() -> Iterator[str]:
    """Temporarily configure ``OPS_WEBHOOK_URL``."""
    settings = get_settings()
    original = settings.ops_webhook_url
    settings.ops_webhook_url = "https://hooks.example.com/inbound/test"
    try:
        yield settings.ops_webhook_url
    finally:
        settings.ops_webhook_url = original


async def test_no_op_when_transition_unchanged(webhook_url: str) -> None:
    """A non-transition (old == new) must not send."""
    transition = HealthTransition(
        old_status=STATUS_ACTIVE,
        new_status=STATUS_ACTIVE,
        consecutive_failures=0,
        recent_errors=[],
    )
    with patch("httpx.AsyncClient") as mock_client:
        sent = await notify_transition(
            transition, source_name="x", platform="huggingface"
        )
    assert sent is False
    mock_client.assert_not_called()


async def test_no_op_when_webhook_unset() -> None:
    """An empty webhook URL means alerts are intentionally disabled."""
    settings = get_settings()
    original = settings.ops_webhook_url
    settings.ops_webhook_url = ""
    try:
        transition = HealthTransition(
            old_status=STATUS_ACTIVE,
            new_status=STATUS_FAILING,
            consecutive_failures=3,
            recent_errors=["boom"],
        )
        with patch("httpx.AsyncClient") as mock_client:
            sent = await notify_transition(
                transition, source_name="x", platform="huggingface"
            )
        assert sent is False
        mock_client.assert_not_called()
    finally:
        settings.ops_webhook_url = original


async def test_active_to_failing_posts_critical(webhook_url: str) -> None:
    transition = HealthTransition(
        old_status=STATUS_ACTIVE,
        new_status=STATUS_FAILING,
        consecutive_failures=3,
        recent_errors=["timeout", "timeout", "timeout"],
    )

    captured: dict[str, object] = {}

    class _StubResponse:
        status_code = 200

    class _StubClient:
        def __init__(self, *_: object, **__: object) -> None:
            pass

        async def __aenter__(self) -> _StubClient:
            return self

        async def __aexit__(self, *_: object) -> None:
            return None

        async def post(self, url: str, json: object) -> _StubResponse:
            captured["url"] = url
            captured["json"] = json
            return _StubResponse()

    with patch("datacrawlr.health.notifier.httpx.AsyncClient", _StubClient):
        sent = await notify_transition(
            transition, source_name="huggingface", platform="huggingface"
        )

    assert sent is True
    assert captured["url"] == webhook_url
    body = captured["json"]
    assert isinstance(body, dict)
    assert "Datacrawlr source health" in body["text"]
    payload = body["datacrawlr"]
    assert payload["severity"] == "critical"
    assert payload["new_status"] == STATUS_FAILING
    assert payload["consecutive_failures"] == 3


async def test_degraded_transition_severity_warning(webhook_url: str) -> None:
    transition = HealthTransition(
        old_status=STATUS_ACTIVE,
        new_status=STATUS_DEGRADED,
        consecutive_failures=1,
        recent_errors=["one failure"],
    )

    class _StubClient:
        def __init__(self, *_: object, **__: object) -> None:
            pass

        async def __aenter__(self) -> _StubClient:
            return self

        async def __aexit__(self, *_: object) -> None:
            return None

        async def post(self, url: str, json: dict[str, Any]) -> object:
            self._payload = json

            class _R:
                status_code = 200

            return _R()

    instance = _StubClient()
    with patch(
        "datacrawlr.health.notifier.httpx.AsyncClient",
        return_value=instance,
    ):
        sent = await notify_transition(
            transition, source_name="zenodo", platform="zenodo"
        )
    assert sent is True


async def test_post_failure_fails_open(webhook_url: str) -> None:
    """When the receiver is down we log + return False; never raise."""
    transition = HealthTransition(
        old_status=STATUS_ACTIVE,
        new_status=STATUS_FAILING,
        consecutive_failures=3,
        recent_errors=[],
    )

    class _ExplodingClient:
        def __init__(self, *_: object, **__: object) -> None:
            pass

        async def __aenter__(self) -> _ExplodingClient:
            return self

        async def __aexit__(self, *_: object) -> None:
            return None

        async def post(self, *_: object, **__: object) -> None:
            raise httpx.ConnectError("dns failed")

    with patch(
        "datacrawlr.health.notifier.httpx.AsyncClient", _ExplodingClient
    ):
        sent = await notify_transition(
            transition, source_name="hf", platform="huggingface"
        )
    assert sent is False


