"""Audit log: per-fetch structured logs + persistent takedown records.

``record_fetch`` is *fine-grained* — every individual upstream request goes
through it. We deliberately don't write a row to ``crawl_logs`` per fetch
(that table is per-run); instead the limiter aggregates counters in memory
and the run's ``CrawlLogRow`` is updated at run-end via
``SourceRepository.mark_run_completed``.

``record_takedown`` is *durable* — it persists a row to the ``takedowns``
table that the ops UI surfaces.
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import UTC, datetime

from sqlalchemy.ext.asyncio import AsyncSession

from datacrawlr.models.orm import TakedownRow
from datacrawlr.utils.logger import get_logger

log = get_logger(__name__)


@dataclass
class FetchCounters:
    fetches: int = 0
    bytes_logged: int = 0
    statuses: dict[int, int] = field(default_factory=lambda: defaultdict(int))
    total_duration_ms: float = 0.0


class AuditLog:
    """Structured-log per fetch, durable persistence for compliance events.

    Counters are kept per source so a single ``CrawlLogRow.metadata`` can
    flush them on run completion.
    """

    def __init__(self) -> None:
        self._counters: dict[str, FetchCounters] = defaultdict(FetchCounters)

    # ------------------------------------------------------------------
    # Per-fetch
    # ------------------------------------------------------------------

    async def record_fetch(
        self,
        source: str,
        url: str,
        status: int,
        duration_ms: int,
        datasets_seen: int = 0,
    ) -> None:
        counters = self._counters[source]
        counters.fetches += 1
        counters.statuses[status] += 1
        counters.total_duration_ms += duration_ms
        counters.bytes_logged += datasets_seen

        log.info(
            "audit_fetch",
            source=source,
            url=url,
            status=status,
            duration_ms=duration_ms,
            datasets_seen=datasets_seen,
        )

    def snapshot(self, source: str) -> dict[str, object]:
        """Return a JSON-serializable summary for a source."""
        c = self._counters.get(source)
        if c is None:
            return {"fetches": 0, "statuses": {}}
        return {
            "fetches": c.fetches,
            "datasets_seen": c.bytes_logged,
            "total_duration_ms": c.total_duration_ms,
            "statuses": dict(c.statuses),
        }

    def reset(self, source: str | None = None) -> None:
        if source is None:
            self._counters.clear()
        else:
            self._counters.pop(source, None)

    # ------------------------------------------------------------------
    # Durable: takedowns
    # ------------------------------------------------------------------

    async def record_takedown(
        self,
        session: AsyncSession,
        dataset_id: uuid.UUID | None,
        reason: str,
        requested_by: str,
        notes: str | None = None,
    ) -> TakedownRow:
        row = TakedownRow(
            dataset_id=dataset_id,
            requested_by=requested_by,
            reason=reason,
            status="open",
            requested_at=datetime.now(UTC),
            notes=notes,
        )
        session.add(row)
        await session.flush()
        log.warning(
            "audit_takedown",
            dataset_id=str(dataset_id) if dataset_id else None,
            requested_by=requested_by,
            reason=reason,
        )
        return row
