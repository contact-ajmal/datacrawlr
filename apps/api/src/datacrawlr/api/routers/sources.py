"""Sources and per-source health endpoints.

The list endpoint is a thin projection over :class:`SourceRow`. The
health endpoint groups across all sources sharing a platform (an
operator can configure two HuggingFace endpoints, for instance) and
returns the freshest signal of the bunch.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import UTC, datetime, timedelta
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from datacrawlr.api.schemas.source import (
    SourceHealthResponse,
    SourceResponse,
)
from datacrawlr.db.session import get_session
from datacrawlr.models.enums import SourcePlatform
from datacrawlr.models.orm import SourceRow

router = APIRouter(prefix="/sources", tags=["sources"])


# A source counts as ``stale`` if its last successful run is older than
# its configured cadence * this factor. Keeps "fresh-ish" cadence drift
# from triggering health alerts on the dashboard.
_STALE_MULTIPLIER = 2


@router.get(
    "/",
    response_model=list[SourceResponse],
    response_model_by_alias=True,
)
async def list_sources(
    session: AsyncSession = Depends(get_session),
) -> list[SourceResponse]:
    """All registered sources with their freshest run stats."""
    stmt = select(SourceRow).order_by(SourceRow.name.asc())
    rows = list((await session.execute(stmt)).scalars().all())
    return [_to_response(row) for row in rows]


@router.get(
    "/{platform}/health",
    response_model=SourceHealthResponse,
    response_model_by_alias=True,
)
async def source_health(
    platform: str,
    session: AsyncSession = Depends(get_session),
) -> SourceHealthResponse:
    """Aggregate health for every configured source on ``platform``."""
    try:
        platform_enum = SourcePlatform(platform)
    except ValueError as exc:
        raise HTTPException(
            status_code=404,
            detail=f"Unknown source platform: {platform!r}",
        ) from exc

    stmt = select(SourceRow).where(SourceRow.platform == platform_enum)
    rows = list((await session.execute(stmt)).scalars().all())
    if not rows:
        raise HTTPException(
            status_code=404,
            detail=f"No sources configured for platform {platform!r}",
        )

    last_success = _max_datetime(r.last_success_at for r in rows)
    last_run = _max_datetime(r.last_run_at for r in rows)
    total_datasets = sum(int(r.total_datasets or 0) for r in rows)
    cadence = max(int(r.refresh_cadence_seconds or 86_400) for r in rows)

    status, detail = _classify_health(rows, last_success=last_success, cadence=cadence)

    return SourceHealthResponse(
        platform=platform,
        status=status,
        last_success_at=last_success,
        last_run_at=last_run,
        total_datasets=total_datasets,
        detail=detail,
    )


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------


def _to_response(row: SourceRow) -> SourceResponse:
    platform = row.platform.value if hasattr(row.platform, "value") else str(row.platform)
    return SourceResponse(
        name=row.name,
        platform=platform,
        base_url=row.base_url,
        status=row.status,
        total_datasets=int(row.total_datasets or 0),
        last_run_at=row.last_run_at,
        last_success_at=row.last_success_at,
        refresh_cadence_seconds=int(row.refresh_cadence_seconds or 86_400),
    )


def _max_datetime(values: Iterable[datetime | None]) -> datetime | None:
    """Largest non-None datetime in an iterable, or None when all are None."""
    seen = [v for v in values if isinstance(v, datetime)]
    return max(seen) if seen else None


def _classify_health(
    rows: list[SourceRow],
    *,
    last_success: datetime | None,
    cadence: int,
) -> tuple[Literal["ok", "stale", "failing", "unknown"], str | None]:
    """Decide the health label for one platform."""
    statuses = {(r.status or "").lower() for r in rows}
    if statuses & {"failing", "error", "disabled"}:
        return "failing", "One or more sources are not active."
    if last_success is None:
        return "unknown", "No successful crawl on record."

    age = datetime.now(UTC) - last_success
    if age > timedelta(seconds=cadence * _STALE_MULTIPLIER):
        return "stale", f"Last success {int(age.total_seconds() // 3600)}h ago."
    return "ok", None


__all__ = ["router"]
