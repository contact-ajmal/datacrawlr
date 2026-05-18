"""HealthEvaluator state-machine tests.

The evaluator reads recent ``crawl_logs`` rows + the source's current
status and returns a HealthTransition. Tests construct in-memory rows
and a stub session so the rule-table is exercised without hitting
Postgres.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from datacrawlr.health.evaluator import (
    DEGRADED_TTL,
    STATUS_ACTIVE,
    STATUS_DEGRADED,
    STATUS_FAILING,
    STATUS_INACTIVE,
    STATUS_PAUSED,
    HealthEvaluator,
)
from datacrawlr.models.orm import CrawlLogRow, SourceRow

# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------


def _source(status: str = STATUS_ACTIVE) -> SourceRow:
    row = SourceRow(
        name="test-source",
        platform="huggingface",
        base_url="https://example.test",
        refresh_cadence_seconds=3600,
        rate_limit_rps=1.0,
        status=status,
        config={},
    )
    row.id = uuid.uuid4()
    return row


def _log(status: str, *, minutes_ago: int = 0, error: str | None = None) -> CrawlLogRow:
    started = datetime.now(UTC) - timedelta(minutes=minutes_ago)
    row = CrawlLogRow(
        source_id=uuid.uuid4(),
        started_at=started,
        finished_at=started + timedelta(seconds=30),
        status=status,
        datasets_seen=0,
        datasets_new=0,
        datasets_updated=0,
        errors_count=0 if status == "succeeded" else 1,
        error_summary=error,
        meta={},
    )
    row.id = uuid.uuid4()
    return row


class _StubSession:
    """Returns canned ``CrawlLogRow`` rows from any ``execute`` call."""

    def __init__(self, rows: list[CrawlLogRow]) -> None:
        self._rows = rows

    async def execute(self, _stmt: Any) -> Any:
        rows = self._rows

        class _R:
            def scalars(self_inner) -> Any:
                class _S:
                    def all(self_inner2) -> list[CrawlLogRow]:
                        return rows

                return _S()

        return _R()


# --------------------------------------------------------------------------
# State transitions
# --------------------------------------------------------------------------


async def test_three_consecutive_failures_flip_to_failing() -> None:
    session = _StubSession(
        [
            _log("failed", minutes_ago=5, error="boom"),
            _log("failed", minutes_ago=10, error="boom"),
            _log("failed", minutes_ago=15, error="boom"),
        ]
    )
    transition = await HealthEvaluator().evaluate(session, _source(STATUS_ACTIVE))  # type: ignore[arg-type]
    assert transition.new_status == STATUS_FAILING
    assert transition.consecutive_failures == 3
    assert transition.recent_errors[0] == "boom"


async def test_single_failure_marks_degraded() -> None:
    session = _StubSession(
        [
            _log("failed", minutes_ago=2, error="bad"),
            _log("succeeded", minutes_ago=60),
            _log("succeeded", minutes_ago=120),
        ]
    )
    transition = await HealthEvaluator().evaluate(session, _source(STATUS_ACTIVE))  # type: ignore[arg-type]
    assert transition.new_status == STATUS_DEGRADED
    assert transition.consecutive_failures == 1


async def test_recent_success_keeps_active() -> None:
    session = _StubSession(
        [
            _log("succeeded", minutes_ago=2),
            _log("succeeded", minutes_ago=60),
        ]
    )
    transition = await HealthEvaluator().evaluate(session, _source(STATUS_ACTIVE))  # type: ignore[arg-type]
    assert transition.new_status == STATUS_ACTIVE
    assert not transition.changed


async def test_degraded_returns_to_active_after_ttl() -> None:
    """A source that's already ``degraded`` flips back to ``active``
    once the latest successful run is older than ``DEGRADED_TTL``."""
    long_ago_minutes = int(DEGRADED_TTL.total_seconds() / 60) + 30
    session = _StubSession(
        [
            _log("succeeded", minutes_ago=long_ago_minutes),
            _log("succeeded", minutes_ago=long_ago_minutes + 60),
        ]
    )
    transition = await HealthEvaluator().evaluate(session, _source(STATUS_DEGRADED))  # type: ignore[arg-type]
    assert transition.new_status == STATUS_ACTIVE


async def test_degraded_stays_when_ttl_not_elapsed() -> None:
    session = _StubSession([_log("succeeded", minutes_ago=10)])
    transition = await HealthEvaluator().evaluate(session, _source(STATUS_DEGRADED))  # type: ignore[arg-type]
    assert transition.new_status == STATUS_DEGRADED
    assert not transition.changed


async def test_paused_status_is_left_alone() -> None:
    """Operator-set states are never auto-modified by the evaluator."""
    session = _StubSession([_log("failed", minutes_ago=1), _log("failed", minutes_ago=2)])
    transition = await HealthEvaluator().evaluate(session, _source(STATUS_PAUSED))  # type: ignore[arg-type]
    assert transition.new_status == STATUS_PAUSED
    assert not transition.changed


async def test_inactive_status_is_left_alone() -> None:
    session = _StubSession([_log("succeeded", minutes_ago=1)])
    transition = await HealthEvaluator().evaluate(session, _source(STATUS_INACTIVE))  # type: ignore[arg-type]
    assert transition.new_status == STATUS_INACTIVE


async def test_running_logs_dont_reset_failure_counter() -> None:
    """An in-flight ``running`` row shouldn't break the
    consecutive-failure count walk."""
    session = _StubSession(
        [
            _log("running", minutes_ago=1),
            _log("failed", minutes_ago=5),
            _log("failed", minutes_ago=10),
            _log("failed", minutes_ago=15),
        ]
    )
    transition = await HealthEvaluator().evaluate(session, _source(STATUS_ACTIVE))  # type: ignore[arg-type]
    assert transition.new_status == STATUS_FAILING
    assert transition.consecutive_failures == 3
