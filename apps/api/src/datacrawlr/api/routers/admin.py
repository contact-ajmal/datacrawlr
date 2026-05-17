"""Operator-only admin endpoints.

Every route under this router is gated by :func:`require_admin_key`,
so callers must present the ``X-Admin-Key`` header on every request.
Routes are deliberately thin — the actual work is one of three shapes:

    * Enqueue a Celery task (crawl / refresh / reindex / regenerate
      summary) and immediately return an :class:`TaskAckResponse`.
    * Mutate a row directly (takedowns).
    * Read aggregate state across Postgres + OpenSearch + Redis/Celery
      (``/admin/crawl-logs`` and ``/admin/system/info``).
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from datacrawlr import __version__ as app_version
from datacrawlr.api.deps.admin_auth import require_admin_key
from datacrawlr.api.schemas.admin import (
    CeleryStats,
    CountsBlock,
    CrawlLogResponse,
    OpenSearchStats,
    SystemInfoResponse,
    TakedownRequest,
    TakedownResponse,
    TaskAckResponse,
)
from datacrawlr.db.repositories.dataset import DatasetRepository
from datacrawlr.db.session import get_session
from datacrawlr.models.enums import SourcePlatform
from datacrawlr.models.orm import (
    CrawlLogRow,
    DatasetRelationshipRow,
    DatasetRow,
    SourceRow,
    TakedownRow,
)
from datacrawlr.search.index_definition import INDEX_NAME
from datacrawlr.settings import get_settings
from datacrawlr.utils.logger import get_logger

log = get_logger(__name__)


router = APIRouter(
    prefix="/admin",
    tags=["admin"],
    dependencies=[Depends(require_admin_key)],
)


# --------------------------------------------------------------------------
# Triggers — enqueue Celery work
# --------------------------------------------------------------------------


@router.post(
    "/sources/{platform}/crawl",
    response_model=TaskAckResponse,
    response_model_by_alias=True,
)
async def trigger_crawl(
    platform: SourcePlatform,
    max_batches: int = Query(1, ge=1, le=100),
    session: AsyncSession = Depends(get_session),
) -> TaskAckResponse:
    """Manually fan out a crawl for one platform.

    The platform may map to multiple configured sources (e.g. two
    HuggingFace endpoints); we enqueue one ``crawl.run_source`` task per
    matching source so they run in parallel under Celery's concurrency.
    """
    stmt = select(SourceRow).where(SourceRow.platform == platform)
    sources = list((await session.execute(stmt)).scalars().all())
    if not sources:
        raise HTTPException(
            status_code=404,
            detail=f"No sources configured for platform {platform.value!r}",
        )

    # Lazy import so the API process doesn't transitively load the worker
    # graph at boot time.
    from datacrawlr.tasks.crawl import run_source_crawl

    task_ids: list[str] = []
    for source in sources:
        result = run_source_crawl.delay(str(source.id), max_batches=max_batches)
        task_ids.append(str(getattr(result, "id", "") or ""))

    log.info(
        "admin_trigger_crawl",
        platform=platform.value,
        source_count=len(sources),
        max_batches=max_batches,
    )
    return TaskAckResponse(
        task="crawl.run_source",
        task_id=",".join(t for t in task_ids if t) or None,
        target=platform.value,
    )


@router.post(
    "/datasets/{slug}/refresh",
    response_model=TaskAckResponse,
    response_model_by_alias=True,
)
async def refresh_dataset(
    slug: str,
    session: AsyncSession = Depends(get_session),
) -> TaskAckResponse:
    """Re-fetch one dataset's metadata from its primary source."""
    row = await DatasetRepository().get_by_slug(session, slug)
    if row is None:
        raise HTTPException(status_code=404, detail="Dataset not found")

    from datacrawlr.tasks.crawl import refresh_dataset_task

    result = refresh_dataset_task.delay(str(row.id))
    return TaskAckResponse(
        task="crawl.refresh_dataset",
        task_id=str(getattr(result, "id", "") or "") or None,
        target=slug,
    )


@router.post(
    "/datasets/{slug}/reindex",
    response_model=TaskAckResponse,
    response_model_by_alias=True,
)
async def reindex_dataset(
    slug: str,
    session: AsyncSession = Depends(get_session),
) -> TaskAckResponse:
    """Re-push one dataset into OpenSearch from its canonical row."""
    row = await DatasetRepository().get_by_slug(session, slug)
    if row is None:
        raise HTTPException(status_code=404, detail="Dataset not found")

    from datacrawlr.tasks.index import index_dataset_task

    result = index_dataset_task.delay(str(row.id))
    return TaskAckResponse(
        task="index.dataset",
        task_id=str(getattr(result, "id", "") or "") or None,
        target=slug,
    )


@router.post(
    "/datasets/{slug}/regenerate-summary",
    response_model=TaskAckResponse,
    response_model_by_alias=True,
)
async def regenerate_summary(
    slug: str,
    session: AsyncSession = Depends(get_session),
) -> TaskAckResponse:
    """Force a fresh LLM summary regardless of the existing one."""
    row = await DatasetRepository().get_by_slug(session, slug)
    if row is None:
        raise HTTPException(status_code=404, detail="Dataset not found")

    # Clear the existing summary so the AISummaryEnricher actually fires.
    row.ai_summary = None
    row.ai_insights = None
    await session.commit()

    from datacrawlr.tasks.enrich import ai_summary_task

    result = ai_summary_task.delay(str(row.id))
    return TaskAckResponse(
        task="enrich.ai_summary",
        task_id=str(getattr(result, "id", "") or "") or None,
        target=slug,
    )


# --------------------------------------------------------------------------
# Takedowns
# --------------------------------------------------------------------------


@router.post(
    "/takedowns",
    response_model=TakedownResponse,
    response_model_by_alias=True,
    status_code=201,
)
async def create_takedown(
    request: TakedownRequest = Body(...),
    session: AsyncSession = Depends(get_session),
) -> TakedownResponse:
    """Record a takedown request against one canonical dataset."""
    row = await DatasetRepository().get_by_slug(session, request.slug)
    if row is None:
        raise HTTPException(status_code=404, detail="Dataset not found")

    now = datetime.now(UTC)
    takedown = TakedownRow(
        dataset_id=row.id,
        requested_by=request.requested_by,
        reason=request.reason,
        status="open",
        requested_at=now,
        notes=request.notes,
    )
    session.add(takedown)
    await session.commit()

    log.info(
        "admin_takedown_created",
        slug=request.slug,
        dataset_id=str(row.id),
        requested_by=request.requested_by,
    )
    return TakedownResponse(
        id=str(takedown.id),
        slug=request.slug,
        requested_by=takedown.requested_by,
        reason=takedown.reason,
        status=takedown.status,
        requested_at=takedown.requested_at,
        notes=takedown.notes,
    )


# --------------------------------------------------------------------------
# Crawl logs
# --------------------------------------------------------------------------


@router.get(
    "/crawl-logs",
    response_model=list[CrawlLogResponse],
    response_model_by_alias=True,
)
async def list_crawl_logs(
    source: str | None = Query(None, description="Filter to one source by name."),
    limit: int = Query(50, ge=1, le=500),
    session: AsyncSession = Depends(get_session),
) -> list[CrawlLogResponse]:
    """Recent crawl runs, newest first. Joins the source name so the
    dashboard can render without a second round trip."""
    stmt = (
        select(CrawlLogRow, SourceRow)
        .join(SourceRow, CrawlLogRow.source_id == SourceRow.id)
        .order_by(CrawlLogRow.started_at.desc())
        .limit(limit)
    )
    if source:
        stmt = stmt.where(SourceRow.name == source)

    rows = (await session.execute(stmt)).all()
    return [_log_to_response(log_row, source_row) for log_row, source_row in rows]


# --------------------------------------------------------------------------
# System info
# --------------------------------------------------------------------------


@router.get(
    "/system/info",
    response_model=SystemInfoResponse,
    response_model_by_alias=True,
)
async def system_info(
    session: AsyncSession = Depends(get_session),
) -> SystemInfoResponse:
    """One-shot operational snapshot the dashboard renders into a tile grid."""
    counts = await _gather_counts(session)
    recent_errors = await _recent_error_count(session)
    return SystemInfoResponse(
        version=app_version,
        env=get_settings().app_env,
        counts=counts,
        opensearch=await _opensearch_stats(),
        celery=await _celery_stats(),
        recent_errors=recent_errors,
    )


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------


def _log_to_response(log_row: CrawlLogRow, source_row: SourceRow) -> CrawlLogResponse:
    platform = source_row.platform
    platform_value = platform.value if hasattr(platform, "value") else str(platform)
    return CrawlLogResponse(
        id=str(log_row.id),
        source_id=str(log_row.source_id),
        source_name=source_row.name,
        platform=platform_value,
        started_at=log_row.started_at,
        finished_at=log_row.finished_at,
        status=log_row.status,
        datasets_seen=int(log_row.datasets_seen or 0),
        datasets_new=int(log_row.datasets_new or 0),
        datasets_updated=int(log_row.datasets_updated or 0),
        errors_count=int(log_row.errors_count or 0),
        error_summary=log_row.error_summary,
    )


async def _gather_counts(session: AsyncSession) -> CountsBlock:
    async def _count(stmt: Any) -> int:
        return int((await session.execute(stmt)).scalar_one() or 0)

    return CountsBlock(
        datasets=await _count(select(func.count()).select_from(DatasetRow)),
        relationships=await _count(select(func.count()).select_from(DatasetRelationshipRow)),
        sources=await _count(select(func.count()).select_from(SourceRow)),
        crawl_logs=await _count(select(func.count()).select_from(CrawlLogRow)),
        takedowns_open=await _count(
            select(func.count())
            .select_from(TakedownRow)
            .where(TakedownRow.status == "open")
        ),
    )


async def _recent_error_count(session: AsyncSession) -> int:
    """Failed crawl runs in the last 24h."""
    cutoff = datetime.now(UTC) - timedelta(hours=24)
    stmt = (
        select(func.count())
        .select_from(CrawlLogRow)
        .where(CrawlLogRow.started_at >= cutoff)
        .where(CrawlLogRow.status.in_(["failed", "errored"]))
    )
    return int((await session.execute(stmt)).scalar_one() or 0)


async def _opensearch_stats() -> OpenSearchStats:
    """Document count + index size from OpenSearch ``_stats``.

    Reachability errors are swallowed and surfaced via ``reachable=False``
    so the dashboard still renders when the cluster is down.
    """
    from datacrawlr.search.opensearch_client import get_opensearch_client

    try:
        client = get_opensearch_client()
        response = await client.indices.stats(index=INDEX_NAME)
        index_block = response.get("indices", {}).get(INDEX_NAME, {})
        primaries = index_block.get("primaries", {})
        docs = int(primaries.get("docs", {}).get("count", 0))
        size = int(primaries.get("store", {}).get("size_in_bytes", 0))
        return OpenSearchStats(
            index=INDEX_NAME,
            docs_count=docs,
            size_in_bytes=size,
            reachable=True,
        )
    except Exception as exc:
        return OpenSearchStats(
            index=INDEX_NAME, docs_count=0, size_in_bytes=0, reachable=False, error=str(exc)
        )


async def _celery_stats() -> CeleryStats:
    """Queue depth from Redis (Celery's broker) — best-effort probe.

    Reading the broker key avoids importing celery into the API process
    just for an ``inspect`` call; depth comes back as 0 when the queue is
    empty *or* the broker is unreachable, the difference surfaced via
    ``reachable``.
    """
    import redis.asyncio as redis

    settings = get_settings()
    try:
        client = redis.Redis.from_url(
            str(settings.redis_url),
            decode_responses=False,
            socket_connect_timeout=1.0,
            socket_timeout=1.0,
        )
        depth = int(await client.llen("celery"))
        await client.aclose()
    except Exception as exc:
        return CeleryStats(queue_depth=0, queue="celery", reachable=False, error=str(exc))
    return CeleryStats(queue_depth=depth, queue="celery", reachable=True)


__all__ = ["router"]
