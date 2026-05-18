"""Compliance background tasks.

For now the only task here is the weekly license-violation scanner. It
walks every dataset where ``access_type='public'`` and
``license_intelligence.risk_level='high'``, then writes a takedown-style
row with ``reason_code='license_violation'`` and ``status='auto_flagged'``
so the operator's existing triage view picks them up alongside
human-filed takedowns.

The dedup is idempotent: rows that already have an auto-flag in
``pending``/``auto_flagged`` state are skipped on re-scan. Resolved
flags (approved/rejected) aren't re-created either — once the operator
has triaged it, the scanner shouldn't re-surface it weekly.
"""

from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from datacrawlr.db.session import get_sessionmaker
from datacrawlr.models.enums import AccessType
from datacrawlr.models.orm import DatasetRow, TakedownRow
from datacrawlr.tasks._lifecycle import task_lifecycle
from datacrawlr.tasks.celery_app import app
from datacrawlr.utils.logger import get_logger

log = get_logger(__name__)


AUTO_FLAG_REASON = "license_violation"
AUTO_FLAG_STATUS = "auto_flagged"

# Statuses we treat as "already triaged" — re-scanning a flagged
# dataset shouldn't create a fresh row.
_TRIAGED_STATES: frozenset[str] = frozenset(
    {"pending", "auto_flagged", "approved", "rejected"}
)


@app.task(name="compliance.scan_license_violations")  # type: ignore[untyped-decorator]
def scan_license_violations_task() -> dict[str, Any]:
    """Sync Celery entry. See module docstring."""
    return asyncio.run(_scan_async())


async def _scan_async() -> dict[str, Any]:
    async with task_lifecycle():
        return await _scan_inner()


async def _scan_inner() -> dict[str, Any]:
    sm = get_sessionmaker()
    flagged = 0
    skipped = 0
    inspected = 0
    async with sm() as session:
        candidates = await _high_risk_public(session)
        for dataset in candidates:
            inspected += 1
            if await _already_flagged(session, dataset.id):
                skipped += 1
                continue
            session.add(_build_auto_flag(dataset))
            flagged += 1
        if flagged:
            await session.commit()

    log.info(
        "license_scan_done",
        inspected=inspected,
        flagged=flagged,
        skipped=skipped,
    )
    return {
        "status": "ok",
        "inspected": inspected,
        "flagged": flagged,
        "skipped": skipped,
    }


# --------------------------------------------------------------------------
# Internals
# --------------------------------------------------------------------------


async def _high_risk_public(session: AsyncSession) -> list[DatasetRow]:
    """Rows whose ``license_intelligence.risk_level == 'high'`` and that
    are still public.

    Postgres' JSONB ``->>`` lets us filter inside the column without a
    full Python-side scan. We bind the literal ``'high'`` rather than
    interpolating to keep the query SQL-injection-safe.
    """
    stmt = (
        select(DatasetRow)
        .where(DatasetRow.access_type == AccessType.PUBLIC)
        .where(
            DatasetRow.license_intelligence["risk_level"].astext == "high"
        )
    )
    return list((await session.execute(stmt)).scalars().all())


async def _already_flagged(
    session: AsyncSession, dataset_id: uuid.UUID
) -> bool:
    stmt = (
        select(TakedownRow.id)
        .where(TakedownRow.dataset_id == dataset_id)
        .where(TakedownRow.reason_code == AUTO_FLAG_REASON)
        .where(TakedownRow.status.in_(list(_TRIAGED_STATES)))
        .limit(1)
    )
    return (await session.execute(stmt)).scalar_one_or_none() is not None


def _build_auto_flag(dataset: DatasetRow) -> TakedownRow:
    """Construct a takedown-shaped row for the auto-flagger.

    ``requester_email``/``requester_name`` are intentionally ``None``:
    the operator's triage UI uses that as the discriminator between
    human submissions and machine flags.
    """
    now = datetime.now(UTC)
    return TakedownRow(
        dataset_id=dataset.id,
        requested_by="datacrawlr-license-scanner",
        reason="High-risk license; auto-flagged for review",
        reason_code=AUTO_FLAG_REASON,
        status=AUTO_FLAG_STATUS,
        requested_at=now,
        details=_summarise_intel(dataset),
    )


def _summarise_intel(dataset: DatasetRow) -> str:
    """A short audit string the operator can read in the triage UI."""
    intel = getattr(dataset, "license_intelligence", None) or {}
    risk = (
        intel.get("risk_level", "high") if isinstance(intel, dict) else "high"
    )
    notes = (
        intel.get("notes") if isinstance(intel, dict) else None
    ) or "no notes"
    return (
        f"Auto-flagged: license={dataset.license!r} risk_level={risk!r}. "
        f"License-intelligence notes: {notes}"
    )


__all__ = ["scan_license_violations_task"]
