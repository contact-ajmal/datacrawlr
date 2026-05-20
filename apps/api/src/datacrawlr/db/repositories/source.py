"""Source registry persistence + crawl-run lifecycle."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from datacrawlr.db.repositories.base import AsyncRepository
from datacrawlr.models.orm import CrawlLogRow, SourceRow


def _utcnow() -> datetime:
    return datetime.now(UTC)


class SourceRepository(AsyncRepository[SourceRow]):
    model = SourceRow

    async def get_by_name(self, session: AsyncSession, name: str) -> SourceRow | None:
        return await self.get_by(session, "name", name)

    async def list_due_for_refresh(
        self,
        session: AsyncSession,
        now: datetime | None = None,
        *,
        kind: str | None = None,
    ) -> list[SourceRow]:
        """Sources whose refresh cadence has elapsed (or that have never run).

        Encoded as raw SQL because the cadence is per-row interval
        arithmetic — much cleaner than translating it to SQLAlchemy
        expression builders.

        ``failing`` / ``paused`` / ``inactive`` are excluded; ``degraded``
        sources stay schedulable (their UI flag is the only difference
        from ``active`` — the health evaluator promotes them back to
        ``active`` once the recovery TTL elapses).

        When ``kind`` is set, only sources of that kind ("datasets",
        "models", or "benchmarks") are returned. ``None`` means all
        kinds — keeps the historic call sites untouched.
        """
        cutoff_now = now or _utcnow()
        sql = """
            SELECT * FROM sources
            WHERE status IN ('active', 'degraded')
              AND (
                last_run_at IS NULL
                OR last_run_at + (refresh_cadence_seconds * interval '1 second') < :now
              )
        """
        params: dict[str, Any] = {"now": cutoff_now}
        if kind is not None:
            sql += " AND kind = :kind"
            params["kind"] = kind
        sql += "\n            ORDER BY last_run_at NULLS FIRST, name ASC"
        result = await session.execute(text(sql).bindparams(**params))
        return [SourceRow(**row._mapping) for row in result.all()]

    async def mark_run_started(self, session: AsyncSession, source_id: uuid.UUID) -> CrawlLogRow:
        """Open a new ``crawl_logs`` row in the ``running`` state."""
        now = _utcnow()
        log = CrawlLogRow(source_id=source_id, started_at=now, status="running")
        session.add(log)

        # Touch the source so concurrent schedulers don't double-fire it.
        await session.execute(
            update(SourceRow).where(SourceRow.id == source_id).values(last_run_at=now)
        )
        await session.flush()
        return log

    async def mark_run_completed(
        self,
        session: AsyncSession,
        crawl_log_id: uuid.UUID,
        stats: dict[str, Any],
    ) -> CrawlLogRow | None:
        """Close out a crawl-run record and bump source counters."""
        log = await session.get(CrawlLogRow, crawl_log_id)
        if log is None:
            return None

        now = _utcnow()
        status = stats.get("status", "succeeded")
        log.finished_at = now
        log.status = status
        log.datasets_seen = int(stats.get("datasets_seen", 0))
        log.datasets_new = int(stats.get("datasets_new", 0))
        log.datasets_updated = int(stats.get("datasets_updated", 0))
        log.errors_count = int(stats.get("errors_count", 0))
        log.error_summary = stats.get("error_summary")
        meta_payload = stats.get("metadata", {}) or {}
        if not isinstance(meta_payload, dict):
            meta_payload = {"value": meta_payload}
        log.meta = meta_payload

        if status == "succeeded":
            await session.execute(
                update(SourceRow)
                .where(SourceRow.id == log.source_id)
                .values(
                    last_success_at=now,
                    total_datasets=SourceRow.total_datasets + int(stats.get("datasets_new", 0)),
                )
            )

        await session.flush()
        return log


class CrawlLogRepository(AsyncRepository[CrawlLogRow]):
    model = CrawlLogRow

    async def list_for_source(
        self,
        session: AsyncSession,
        source_id: uuid.UUID,
        limit: int = 20,
    ) -> list[CrawlLogRow]:
        stmt = (
            select(CrawlLogRow)
            .where(CrawlLogRow.source_id == source_id)
            .order_by(CrawlLogRow.started_at.desc())
            .limit(limit)
        )
        return list((await session.execute(stmt)).scalars().all())
