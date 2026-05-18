"""Connector source-health state machine.

Status values:

    ``active``    — the default; eligible for scheduling.
    ``degraded``  — a recent crawl failed but the latest one succeeded;
                    stays in this state for ``DEGRADED_TTL`` then auto-
                    returns to ``active``.
    ``failing``   — three or more consecutive failures; the scheduler
                    stops firing the source until an operator resets.
    ``paused``    — operator-set. The scheduler skips it but no auto-
                    recovery rule changes that state.
    ``inactive``  — legacy/seeded-but-not-yet-enabled (e.g. the
                    schema-org connector). Treated as ``paused``.

The evaluator is a *function* over the last ``WINDOW`` crawl-log rows
plus the source's current status; it doesn't write anything. The
caller persists the resulting status + the transition descriptor so
the notifier can pick it up.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from datacrawlr.models.orm import CrawlLogRow, SourceRow
from datacrawlr.utils.logger import get_logger

log = get_logger(__name__)


WINDOW = 3
DEGRADED_TTL = timedelta(hours=24)


# Allowed status string set — kept as constants rather than a StrEnum
# so the ORM column (varchar(32)) and the API filter strings agree
# without round-tripping through an Enum membership check.
STATUS_ACTIVE = "active"
STATUS_DEGRADED = "degraded"
STATUS_FAILING = "failing"
STATUS_PAUSED = "paused"
STATUS_INACTIVE = "inactive"

# Statuses the scheduler must skip outright.
NON_SCHEDULABLE: frozenset[str] = frozenset(
    {STATUS_FAILING, STATUS_PAUSED, STATUS_INACTIVE}
)


@dataclass(frozen=True)
class HealthTransition:
    """Result returned by :meth:`HealthEvaluator.evaluate`.

    ``old`` and ``new`` are equal when nothing changed; the notifier
    short-circuits in that case.
    """

    old_status: str
    new_status: str
    consecutive_failures: int
    recent_errors: list[str]

    @property
    def changed(self) -> bool:
        return self.old_status != self.new_status


class HealthEvaluator:
    """Decide the next ``status`` for one source after a crawl run."""

    def __init__(
        self,
        *,
        window: int = WINDOW,
        degraded_ttl: timedelta = DEGRADED_TTL,
    ) -> None:
        self._window = window
        self._degraded_ttl = degraded_ttl

    async def evaluate(
        self,
        session: AsyncSession,
        source: SourceRow,
    ) -> HealthTransition:
        """Return the recommended status transition.

        The caller is responsible for ``commit``ing the new status on
        ``source`` and surfacing the transition to the notifier — the
        evaluator stays pure (read + decide).
        """
        # Operator-set states aren't touched by the evaluator; the
        # operator unsets them explicitly via the reset endpoint.
        if source.status in {STATUS_PAUSED, STATUS_INACTIVE}:
            return HealthTransition(
                old_status=source.status,
                new_status=source.status,
                consecutive_failures=0,
                recent_errors=[],
            )

        recent = await self._recent_logs(session, source.id)
        consecutive = self._consecutive_failures(recent)
        last_success = self._last_success(recent)
        recent_errors = [r.error_summary or "" for r in recent if r.status != "succeeded"]

        new_status = self._next_status(
            current=source.status,
            consecutive_failures=consecutive,
            last_success=last_success,
        )
        return HealthTransition(
            old_status=source.status,
            new_status=new_status,
            consecutive_failures=consecutive,
            recent_errors=[e for e in recent_errors if e][: self._window],
        )

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------

    async def _recent_logs(
        self, session: AsyncSession, source_id: object
    ) -> list[CrawlLogRow]:
        stmt = (
            select(CrawlLogRow)
            .where(CrawlLogRow.source_id == source_id)
            .order_by(CrawlLogRow.started_at.desc())
            .limit(self._window)
        )
        return list((await session.execute(stmt)).scalars().all())

    @staticmethod
    def _consecutive_failures(rows: list[CrawlLogRow]) -> int:
        """Count failing runs starting from the newest, stopping at the
        first success. Open (``running``) rows are ignored so an in-
        flight crawl doesn't reset the counter."""
        count = 0
        for row in rows:
            if row.status == "succeeded":
                break
            if row.status in {"failed", "errored"}:
                count += 1
        return count

    @staticmethod
    def _last_success(rows: list[CrawlLogRow]) -> datetime | None:
        for row in rows:
            if row.status == "succeeded" and row.finished_at is not None:
                return row.finished_at
        return None

    def _next_status(
        self,
        *,
        current: str,
        consecutive_failures: int,
        last_success: datetime | None,
    ) -> str:
        """Pure rule table.

        * 3+ consecutive failures            → failing
        * 1+ consecutive failure but rolling ≥ window history shows a
          success at position 0 (latest)    → degraded
        * latest succeeded + current was   → active (degraded TTL elapsed)
          degraded for >= DEGRADED_TTL
        * latest succeeded + nothing wrong → active
        * everything else                  → keep current
        """
        if consecutive_failures >= self._window:
            return STATUS_FAILING
        if consecutive_failures >= 1:
            return STATUS_DEGRADED
        # No failures in window. Either we stay active, or we transition
        # out of degraded once the success is fresh enough.
        if current == STATUS_DEGRADED:
            if last_success is not None and self._degraded_long_enough(last_success):
                return STATUS_ACTIVE
            return STATUS_DEGRADED
        return STATUS_ACTIVE

    def _degraded_long_enough(self, last_success: datetime) -> bool:
        if last_success.tzinfo is None:
            last_success = last_success.replace(tzinfo=UTC)
        return datetime.now(UTC) - last_success >= self._degraded_ttl


__all__ = [
    "DEGRADED_TTL",
    "NON_SCHEDULABLE",
    "STATUS_ACTIVE",
    "STATUS_DEGRADED",
    "STATUS_FAILING",
    "STATUS_INACTIVE",
    "STATUS_PAUSED",
    "WINDOW",
    "HealthEvaluator",
    "HealthTransition",
]
