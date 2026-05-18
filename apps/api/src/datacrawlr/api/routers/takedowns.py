"""Public takedown submission + transparency endpoints.

Two endpoints live here:

    POST /v1/takedowns           public submission, rate-limited
    GET  /v1/transparency        aggregate stats, no PII

The admin-side approve / reject / list endpoints stay in
``api/routers/admin.py`` so they share the same auth gate as the rest
of the operator surface.
"""

from __future__ import annotations

import uuid
from collections import Counter
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from datacrawlr.api.deps.cache import (
    cache_get_json,
    cache_key,
    cache_set_json,
)
from datacrawlr.api.deps.throttle import throttle
from datacrawlr.api.schemas.compliance import (
    PublicTakedownRequest,
    PublicTakedownResponse,
    TakedownReason,
    TakedownStatus,
    TransparencyResponse,
)
from datacrawlr.db.repositories.dataset import DatasetRepository
from datacrawlr.db.session import get_session
from datacrawlr.models.orm import TakedownRow
from datacrawlr.utils.logger import get_logger

log = get_logger(__name__)

takedowns_router = APIRouter(prefix="/takedowns", tags=["takedowns"])
transparency_router = APIRouter(prefix="/transparency", tags=["transparency"])


_TRANSPARENCY_TTL = 300  # 5 min — the dashboard's a marketing surface
_TAKEDOWN_THROTTLE = throttle("takedown_submit", limit=20, window_seconds=3600)


# --------------------------------------------------------------------------
# POST /v1/takedowns
# --------------------------------------------------------------------------


@takedowns_router.post(
    "/",
    response_model=PublicTakedownResponse,
    response_model_by_alias=True,
    status_code=201,
)
async def submit_takedown(
    request: PublicTakedownRequest = Body(...),
    session: AsyncSession = Depends(get_session),
    _throttle: None = Depends(_TAKEDOWN_THROTTLE),
) -> PublicTakedownResponse:
    """Accept a public takedown request. Rate-limited per IP.

    Resolves the target dataset by ``dataset_id`` if provided, falling
    back to ``slug``. If neither resolves, we still persist the row
    (with ``dataset_id = NULL``) so the operator can investigate — the
    submitter may have a real claim against a dataset we've already
    de-indexed under a different slug.
    """
    if not request.dataset_id and not request.slug:
        raise HTTPException(
            status_code=400,
            detail="Either dataset_id or slug must be provided.",
        )

    dataset_uuid: uuid.UUID | None = None
    if request.dataset_id:
        try:
            dataset_uuid = uuid.UUID(request.dataset_id)
        except ValueError:
            dataset_uuid = None
    if dataset_uuid is None and request.slug:
        row = await DatasetRepository().get_by_slug(session, request.slug)
        if row is not None:
            dataset_uuid = row.id

    now = datetime.now(UTC)
    takedown = TakedownRow(
        dataset_id=dataset_uuid,
        requested_by=request.requester_name,
        requester_email=str(request.requester_email),
        requester_name=request.requester_name,
        reason=request.reason.value,
        reason_code=request.reason.value,
        details=request.details,
        evidence_url=str(request.evidence_url) if request.evidence_url else None,
        status=TakedownStatus.PENDING.value,
        requested_at=now,
    )
    session.add(takedown)
    await session.commit()

    # MVP "notify the operator" channel: a structured log line. A
    # transactional email service can subscribe by tailing this log
    # stream without code changes.
    log.info(
        "takedown_submitted",
        id=str(takedown.id),
        slug=request.slug,
        dataset_id=str(dataset_uuid) if dataset_uuid else None,
        reason=request.reason.value,
        requester_email=str(request.requester_email),
    )

    return PublicTakedownResponse(
        id=str(takedown.id),
        received_at=now,
    )


# --------------------------------------------------------------------------
# GET /v1/transparency
# --------------------------------------------------------------------------


@transparency_router.get(
    "/",
    response_model=TransparencyResponse,
    response_model_by_alias=True,
)
async def transparency(
    session: AsyncSession = Depends(get_session),
) -> TransparencyResponse:
    """Aggregate-only public stats. Cached 5min so a refresh storm on
    the marketing page doesn't pin the DB."""
    key = cache_key("transparency", "public")
    cached = await cache_get_json(key)
    if cached is not None:
        return TransparencyResponse.model_validate(cached)

    counts = await _counts_by_status(session)
    reasons = await _counts_by_reason(session)
    removed = await _datasets_removed_count(session)
    last_updated = await _last_updated_at(session)

    payload = TransparencyResponse(
        total_takedowns_received=sum(counts.values()),
        total_takedowns_approved=counts.get("approved", 0),
        total_takedowns_rejected=counts.get("rejected", 0),
        total_takedowns_pending=counts.get("pending", 0),
        total_datasets_removed=removed,
        top_reasons=reasons,
        last_updated_at=last_updated,
    )
    await cache_set_json(
        key, payload.model_dump(by_alias=True), ttl_seconds=_TRANSPARENCY_TTL
    )
    return payload


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------


async def _counts_by_status(session: AsyncSession) -> dict[str, int]:
    stmt = select(TakedownRow.status, func.count()).group_by(TakedownRow.status)
    rows = (await session.execute(stmt)).all()
    return {str(status): int(n) for status, n in rows}


async def _counts_by_reason(session: AsyncSession) -> dict[str, int]:
    """Top-N reasons by submission count. Sorted by count desc so the
    frontend can show them in display order without re-sorting."""
    stmt = (
        select(TakedownRow.reason_code, func.count())
        .where(TakedownRow.reason_code.is_not(None))
        .group_by(TakedownRow.reason_code)
    )
    rows = (await session.execute(stmt)).all()
    # Build a Counter so we get sort-by-value-desc semantics for free.
    counter: Counter[str] = Counter()
    for reason, count in rows:
        if not isinstance(reason, str):
            continue
        counter[reason] = int(count)
    return dict(counter.most_common())


async def _datasets_removed_count(session: AsyncSession) -> int:
    """Approved takedowns that resulted in a restricted dataset.

    We count distinct ``dataset_id``s across approved rows — a dataset
    with multiple takedowns shouldn't inflate the public figure.
    """
    stmt = (
        select(func.count(func.distinct(TakedownRow.dataset_id)))
        .where(TakedownRow.status == TakedownStatus.APPROVED.value)
        .where(TakedownRow.dataset_id.is_not(None))
    )
    return int((await session.execute(stmt)).scalar_one() or 0)


async def _last_updated_at(session: AsyncSession) -> datetime | None:
    stmt = select(func.max(TakedownRow.requested_at))
    return (await session.execute(stmt)).scalar_one_or_none()


# Re-export the enum types so future routers can reuse them without
# importing the schemas module twice.
_ = (TakedownReason, Any)


__all__ = ["takedowns_router", "transparency_router"]
