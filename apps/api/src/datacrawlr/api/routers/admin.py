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
    LLMBudgetResponse,
    LLMBudgetWindow,
    ModelDatasetLinkCreateRequest,
    ModelDatasetLinkResponse,
    OpenSearchStats,
    SystemInfoResponse,
    SystemMetricsResponse,
    TakedownRequest,
    TakedownResponse,
    TaskAckResponse,
)
from datacrawlr.api.schemas.compliance import (
    LicenseFlagResponse,
    TakedownDecisionRequest,
    TakedownDetailResponse,
    TakedownStatus,
)
from datacrawlr.api.schemas.health import (
    CrawlLogEntry,
    SourceHealthEntry,
    SourceResetRequest,
)
from datacrawlr.db.repositories.dataset import DatasetRepository
from datacrawlr.db.session import get_session
from datacrawlr.models.enums import SourcePlatform
from datacrawlr.models.orm import (
    CrawlLogRow,
    DatasetRelationshipRow,
    DatasetRow,
    ModelDatasetLink,
    ModelRow,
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


# --------------------------------------------------------------------------
# Source health (Phase 11.3)
# --------------------------------------------------------------------------


@router.get(
    "/sources/health",
    response_model=list[SourceHealthEntry],
    response_model_by_alias=True,
)
async def sources_health(
    session: AsyncSession = Depends(get_session),
) -> list[SourceHealthEntry]:
    """Operator view: every source + its current status + last 5 runs.

    The endpoint runs the health evaluator read-only so the
    ``consecutive_failures`` count matches what the next scheduled
    crawl would see (no surprise transitions).
    """
    from datacrawlr.health import HealthEvaluator

    stmt = select(SourceRow).order_by(SourceRow.name.asc())
    sources = list((await session.execute(stmt)).scalars().all())
    evaluator = HealthEvaluator()
    out: list[SourceHealthEntry] = []
    for source in sources:
        transition = await evaluator.evaluate(session, source)
        logs_stmt = (
            select(CrawlLogRow)
            .where(CrawlLogRow.source_id == source.id)
            .order_by(CrawlLogRow.started_at.desc())
            .limit(5)
        )
        log_rows = list((await session.execute(logs_stmt)).scalars().all())
        platform_value = (
            source.platform.value
            if hasattr(source.platform, "value")
            else str(source.platform)
        )
        out.append(
            SourceHealthEntry(
                id=str(source.id),
                name=source.name,
                platform=platform_value,
                status=source.status,
                last_run_at=source.last_run_at,
                last_success_at=source.last_success_at,
                consecutive_failures=transition.consecutive_failures,
                recent_logs=[
                    CrawlLogEntry(
                        id=str(log.id),
                        started_at=log.started_at,
                        finished_at=log.finished_at,
                        status=log.status,
                        datasets_seen=int(log.datasets_seen or 0),
                        datasets_new=int(log.datasets_new or 0),
                        errors_count=int(log.errors_count or 0),
                        error_summary=log.error_summary,
                    )
                    for log in log_rows
                ],
            )
        )
    return out


@router.post(
    "/sources/{name}/reset",
    response_model=SourceHealthEntry,
    response_model_by_alias=True,
)
async def reset_source(
    name: str,
    request: SourceResetRequest = Body(default_factory=SourceResetRequest),
    session: AsyncSession = Depends(get_session),
) -> SourceHealthEntry:
    """Operator override: flip a source to a target status (default
    ``active``). Useful for clearing ``failing`` after manually fixing
    the upstream issue."""
    from datacrawlr.health.evaluator import (
        STATUS_ACTIVE,
        STATUS_DEGRADED,
        STATUS_FAILING,
        STATUS_INACTIVE,
        STATUS_PAUSED,
    )

    allowed = {STATUS_ACTIVE, STATUS_DEGRADED, STATUS_FAILING, STATUS_PAUSED, STATUS_INACTIVE}
    if request.target_status not in allowed:
        raise HTTPException(
            status_code=422,
            detail=f"Status must be one of {sorted(allowed)}",
        )
    stmt = select(SourceRow).where(SourceRow.name == name).limit(1)
    source = (await session.execute(stmt)).scalar_one_or_none()
    if source is None:
        raise HTTPException(status_code=404, detail="Source not found")
    source.status = request.target_status
    if request.notes:
        existing = dict(source.config or {})
        existing.setdefault("status_notes", []).append(request.notes)
        source.config = existing
    await session.commit()

    log.info(
        "admin_source_reset",
        name=name,
        new_status=request.target_status,
    )
    # Reuse the read endpoint's shape so the operator UI can refresh in place.
    logs_stmt = (
        select(CrawlLogRow)
        .where(CrawlLogRow.source_id == source.id)
        .order_by(CrawlLogRow.started_at.desc())
        .limit(5)
    )
    log_rows = list((await session.execute(logs_stmt)).scalars().all())
    platform_value = (
        source.platform.value if hasattr(source.platform, "value") else str(source.platform)
    )
    return SourceHealthEntry(
        id=str(source.id),
        name=source.name,
        platform=platform_value,
        status=source.status,
        last_run_at=source.last_run_at,
        last_success_at=source.last_success_at,
        consecutive_failures=0,
        recent_logs=[
            CrawlLogEntry(
                id=str(log.id),
                started_at=log.started_at,
                finished_at=log.finished_at,
                status=log.status,
                datasets_seen=int(log.datasets_seen or 0),
                datasets_new=int(log.datasets_new or 0),
                errors_count=int(log.errors_count or 0),
                error_summary=log.error_summary,
            )
            for log in log_rows
        ],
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


@router.get(
    "/takedowns",
    response_model=list[TakedownDetailResponse],
    response_model_by_alias=True,
)
async def list_takedowns(
    status_filter: str | None = Query(None, alias="status"),
    limit: int = Query(100, ge=1, le=500),
    session: AsyncSession = Depends(get_session),
) -> list[TakedownDetailResponse]:
    """Operator triage view. Filter by status to focus on pending /
    auto-flagged work."""
    stmt = select(TakedownRow).order_by(TakedownRow.requested_at.desc()).limit(limit)
    if status_filter:
        stmt = stmt.where(TakedownRow.status == status_filter)
    rows = list((await session.execute(stmt)).scalars().all())
    # Hydrate the slug per-row from the dataset reference.
    slug_by_id: dict[Any, str] = {}
    dataset_ids = [r.dataset_id for r in rows if r.dataset_id is not None]
    if dataset_ids:
        slug_stmt = select(DatasetRow.id, DatasetRow.slug).where(
            DatasetRow.id.in_(dataset_ids)
        )
        for ds_id, slug in (await session.execute(slug_stmt)).all():
            slug_by_id[ds_id] = slug
    return [_takedown_to_response(row, slug_by_id) for row in rows]


@router.post(
    "/takedowns/{takedown_id}/approve",
    response_model=TakedownDetailResponse,
    response_model_by_alias=True,
)
async def approve_takedown(
    takedown_id: str,
    decision: TakedownDecisionRequest = Body(...),
    session: AsyncSession = Depends(get_session),
) -> TakedownDetailResponse:
    """Honour the takedown: flip the dataset to ``access_type=restricted``,
    delete it from OpenSearch, mark the row resolved.

    The canonical postgres row stays for the audit trail; only the
    public-facing index gets pruned. ``GET /v1/datasets/{slug}`` will
    still resolve but the search router filters out restricted rows
    (see ``query_builder._build_filter_clauses``).
    """
    row = await _load_takedown(session, takedown_id)
    now = datetime.now(UTC)

    if row.dataset_id is not None:
        dataset_row = await session.get(DatasetRow, row.dataset_id)
        if dataset_row is not None:
            from datacrawlr.models.enums import AccessType

            dataset_row.access_type = AccessType.RESTRICTED
            # Best-effort search delete. Failures are logged + ignored
            # so the takedown still resolves — re-running the indexer
            # later picks up the access_type and skips the doc.
            try:
                from datacrawlr.search.indexer import DatasetIndexer
                from datacrawlr.search.opensearch_client import get_opensearch_client

                indexer = DatasetIndexer(get_opensearch_client())
                await indexer.delete_dataset(dataset_row.slug, refresh="true")
            except Exception as exc:  # pragma: no cover — networked path
                log.warning(
                    "takedown_index_delete_failed",
                    slug=dataset_row.slug,
                    error=str(exc),
                )

    row.status = TakedownStatus.APPROVED.value
    row.resolved_at = now
    row.resolved_by = decision.resolved_by
    if decision.notes:
        row.notes = decision.notes
    await session.commit()

    log.info(
        "admin_takedown_approved",
        id=takedown_id,
        resolved_by=decision.resolved_by,
        dataset_id=str(row.dataset_id) if row.dataset_id else None,
    )
    slug_by_id = await _slug_lookup(session, [row.dataset_id] if row.dataset_id else [])
    return _takedown_to_response(row, slug_by_id)


@router.post(
    "/takedowns/{takedown_id}/reject",
    response_model=TakedownDetailResponse,
    response_model_by_alias=True,
)
async def reject_takedown(
    takedown_id: str,
    decision: TakedownDecisionRequest = Body(...),
    session: AsyncSession = Depends(get_session),
) -> TakedownDetailResponse:
    """Decline the takedown with an operator note."""
    row = await _load_takedown(session, takedown_id)
    row.status = TakedownStatus.REJECTED.value
    row.resolved_at = datetime.now(UTC)
    row.resolved_by = decision.resolved_by
    if decision.notes:
        row.notes = decision.notes
    await session.commit()

    log.info(
        "admin_takedown_rejected",
        id=takedown_id,
        resolved_by=decision.resolved_by,
    )
    slug_by_id = await _slug_lookup(session, [row.dataset_id] if row.dataset_id else [])
    return _takedown_to_response(row, slug_by_id)


# --------------------------------------------------------------------------
# License flags (auto-detected high-risk public datasets)
# --------------------------------------------------------------------------


@router.get(
    "/license-flags",
    response_model=list[LicenseFlagResponse],
    response_model_by_alias=True,
)
async def list_license_flags(
    status_filter: str = Query(
        TakedownStatus.AUTO_FLAGGED.value, alias="status"
    ),
    limit: int = Query(100, ge=1, le=500),
    session: AsyncSession = Depends(get_session),
) -> list[LicenseFlagResponse]:
    """Datasets the scanner has flagged as high-risk license violations.

    These are stored in the same ``takedowns`` table with
    ``reason_code='license_violation'`` and ``status='auto_flagged'``
    so the operator's existing triage view shows them alongside
    human-filed requests. The endpoint joins to the dataset row so the
    response is renderable without a follow-up fetch.
    """
    stmt = (
        select(TakedownRow, DatasetRow)
        .join(DatasetRow, TakedownRow.dataset_id == DatasetRow.id)
        .where(TakedownRow.reason_code == "license_violation")
        .where(TakedownRow.status == status_filter)
        .order_by(TakedownRow.requested_at.desc())
        .limit(limit)
    )
    rows = (await session.execute(stmt)).all()
    return [
        LicenseFlagResponse(
            id=str(takedown.id),
            dataset_id=str(dataset.id),
            slug=dataset.slug,
            name=dataset.name,
            risk_level=_extract_risk_level(dataset),
            license=dataset.license,
            flagged_at=takedown.requested_at,
            status=takedown.status,
        )
        for takedown, dataset in rows
    ]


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


@router.get(
    "/system/metrics",
    response_model=SystemMetricsResponse,
    response_model_by_alias=True,
)
async def system_metrics() -> SystemMetricsResponse:
    """Operator-friendly subset of the Prometheus series.

    Walks the in-process registry rather than re-scraping ``/metrics``;
    saves a round-trip and avoids parsing the text expo format. Series
    we don't recognise (default registry adds platform metrics on
    import) are simply ignored.
    """
    from prometheus_client import REGISTRY

    counters: dict[str, dict[str, float]] = {}
    summary = SystemMetricsResponse()

    for metric in REGISTRY.collect():
        if metric.name == "datacrawlr_datasets_total":
            for sample in metric.samples:
                if sample.name.endswith("_total") or sample.name.endswith("_created"):
                    continue
                summary.datasets_by_source[sample.labels.get("source", "unknown")] = int(
                    sample.value
                )
        elif metric.name == "datacrawlr_crawl_runs":
            for sample in metric.samples:
                if not sample.name.endswith("_total"):
                    continue
                source = sample.labels.get("source", "unknown")
                status = sample.labels.get("status", "unknown")
                key = f"{source}/{status}"
                counters.setdefault("crawl_runs", {})[key] = sample.value
        elif metric.name == "datacrawlr_enrichment_errors":
            for sample in metric.samples:
                if not sample.name.endswith("_total"):
                    continue
                key = sample.labels.get("enricher", "unknown")
                counters.setdefault("enrichment_errors", {})[key] = sample.value
        elif metric.name == "datacrawlr_normalization_errors":
            for sample in metric.samples:
                if sample.name.endswith("_total"):
                    summary.normalization_errors_total += int(sample.value)
        elif metric.name == "datacrawlr_search_requests":
            for sample in metric.samples:
                if sample.name.endswith("_total"):
                    summary.search_requests_total += int(sample.value)
        elif metric.name == "datacrawlr_search_latency_seconds":
            summary.search_latency_p95_seconds = _approx_p95(metric.samples)
        elif metric.name == "datacrawlr_llm_tokens":
            for sample in metric.samples:
                if not sample.name.endswith("_total"):
                    continue
                model = sample.labels.get("model", "unknown")
                direction = sample.labels.get("direction", "unknown")
                summary.llm_tokens_total[f"{model}/{direction}"] = int(sample.value)

    summary.crawl_runs_total = {
        k: int(v) for k, v in counters.get("crawl_runs", {}).items()
    }
    summary.enrichment_errors_total = {
        k: int(v) for k, v in counters.get("enrichment_errors", {}).items()
    }
    return summary


@router.get(
    "/llm/budget",
    response_model=LLMBudgetResponse,
    response_model_by_alias=True,
)
async def llm_budget_status() -> LLMBudgetResponse:
    """Snapshot of the request-count budget for the active LLM client.

    Counts are read from Redis (the same place ``LLMBudget.try_acquire``
    increments) so this endpoint is the truth source for "have we
    exhausted the day yet". The matching ``llm_model`` + provider
    are included so a UI can render which model is being rate-limited.
    """
    from datacrawlr.enrichment.rate_budget import LLMBudget

    budget = LLMBudget()
    snap = await budget.status()
    settings = get_settings()
    return LLMBudgetResponse(
        provider=settings.llm_provider,
        model=settings.llm_model,
        per_minute=LLMBudgetWindow(
            used=snap.per_minute_used,
            limit=snap.per_minute_limit,
            remaining=snap.per_minute_remaining,
        ),
        per_day=LLMBudgetWindow(
            used=snap.per_day_used,
            limit=snap.per_day_limit,
            remaining=snap.per_day_remaining,
        ),
        minute_resets_at=snap.minute_resets_at,
        day_resets_at=snap.day_resets_at,
    )


# --------------------------------------------------------------------------
# Model ↔ dataset link management
#
# Operator-only inspect / curate surface for the lineage edges the
# ``ModelDatasetLinker`` harvester writes. Useful both as a manual
# override (operator-added links with confidence=1.0 / source="manual")
# and as a triage view for the auto-harvested edges.
# --------------------------------------------------------------------------


@router.get(
    "/model-links/{model_slug}",
    response_model=list[ModelDatasetLinkResponse],
    response_model_by_alias=True,
)
async def list_model_links(
    model_slug: str,
    session: AsyncSession = Depends(get_session),
) -> list[ModelDatasetLinkResponse]:
    """List every dataset link attached to one model.

    Returns ``[]`` (not 404) when the slug is unknown — the operator
    UI uses this to render an empty table for newly-indexed models
    without retrying.
    """
    model = await _model_by_slug(session, model_slug)
    if model is None:
        return []

    stmt = (
        select(ModelDatasetLink, DatasetRow)
        .join(DatasetRow, DatasetRow.id == ModelDatasetLink.dataset_id)
        .where(ModelDatasetLink.model_id == model.id)
        .order_by(ModelDatasetLink.confidence.desc())
    )
    rows = (await session.execute(stmt)).all()
    return [
        ModelDatasetLinkResponse(
            id=str(link.id),
            model_id=str(link.model_id),
            model_slug=model.slug,
            dataset_id=str(dataset.id),
            dataset_slug=dataset.slug,
            dataset_name=dataset.name,
            relation_kind=(
                link.relation_kind.value
                if hasattr(link.relation_kind, "value")
                else str(link.relation_kind)
            ),
            confidence=float(link.confidence or 0.0),
            source=link.source,
            discovered_at=link.discovered_at,
        )
        for link, dataset in rows
    ]


@router.post(
    "/model-links",
    response_model=ModelDatasetLinkResponse,
    response_model_by_alias=True,
    status_code=201,
)
async def create_model_link(
    body: ModelDatasetLinkCreateRequest,
    session: AsyncSession = Depends(get_session),
) -> ModelDatasetLinkResponse:
    """Manually attach a dataset to a model.

    Idempotent on ``(model_id, dataset_id, relation_kind)`` — a
    repeat call with the same triple updates the confidence /
    source on the existing row rather than creating a duplicate.
    """
    from datacrawlr.models.enums import ModelRelationKind

    try:
        relation = ModelRelationKind(body.relation_kind)
    except ValueError as exc:
        raise HTTPException(
            status_code=422,
            detail=(
                f"unknown relation_kind {body.relation_kind!r}; "
                "expected one of trained-on / finetuned-on / "
                "evaluated-on / distilled-from"
            ),
        ) from exc

    model = await _model_by_slug(session, body.model_slug)
    if model is None:
        raise HTTPException(
            status_code=404,
            detail=f"no model with slug {body.model_slug!r}",
        )

    dataset_stmt = (
        select(DatasetRow).where(DatasetRow.slug == body.dataset_slug).limit(1)
    )
    dataset = (await session.execute(dataset_stmt)).scalar_one_or_none()
    if dataset is None:
        raise HTTPException(
            status_code=404,
            detail=f"no dataset with slug {body.dataset_slug!r}",
        )

    confidence = max(0.0, min(1.0, float(body.confidence)))
    existing_stmt = (
        select(ModelDatasetLink)
        .where(ModelDatasetLink.model_id == model.id)
        .where(ModelDatasetLink.dataset_id == dataset.id)
        .where(ModelDatasetLink.relation_kind == relation)
        .limit(1)
    )
    existing = (await session.execute(existing_stmt)).scalar_one_or_none()
    if existing is not None:
        existing.confidence = confidence
        existing.source = body.source or existing.source
        link = existing
    else:
        link = ModelDatasetLink(
            model_id=model.id,
            dataset_id=dataset.id,
            relation_kind=relation,
            confidence=confidence,
            source=body.source or "manual",
        )
        session.add(link)
    await session.commit()
    await session.refresh(link)

    return ModelDatasetLinkResponse(
        id=str(link.id),
        model_id=str(model.id),
        model_slug=model.slug,
        dataset_id=str(dataset.id),
        dataset_slug=dataset.slug,
        dataset_name=dataset.name,
        relation_kind=relation.value,
        confidence=float(link.confidence or 0.0),
        source=link.source,
        discovered_at=link.discovered_at,
    )


@router.delete(
    "/model-links/{link_id}",
    response_model=TaskAckResponse,
    response_model_by_alias=True,
)
async def delete_model_link(
    link_id: str,
    session: AsyncSession = Depends(get_session),
) -> TaskAckResponse:
    """Drop one link row by its UUID."""
    import uuid as _uuid

    try:
        link_uuid = _uuid.UUID(link_id)
    except ValueError as exc:
        raise HTTPException(
            status_code=422,
            detail=f"link_id is not a UUID: {link_id!r}",
        ) from exc

    link = await session.get(ModelDatasetLink, link_uuid)
    if link is None:
        raise HTTPException(
            status_code=404, detail=f"link {link_id!r} not found"
        )
    await session.delete(link)
    await session.commit()
    return TaskAckResponse(
        task="admin.delete_model_link",
        target=link_id,
    )


async def _model_by_slug(
    session: AsyncSession, slug: str
) -> ModelRow | None:
    stmt = select(ModelRow).where(ModelRow.slug == slug).limit(1)
    return (await session.execute(stmt)).scalar_one_or_none()


@router.get("/dashboard", include_in_schema=False)
async def admin_dashboard(
    session: AsyncSession = Depends(get_session),
) -> Any:
    """Plain-HTML status page for on-call.

    No Jinja, no JS, no fancy CSS framework — just a single response
    you can curl in a terminal or load in a browser without unlocking
    Grafana. Renders three tables: source health, counts snapshot,
    recent errors. Refresh manually.
    """
    from fastapi.responses import HTMLResponse

    from datacrawlr.health import HealthEvaluator

    counts = await _gather_counts(session)
    recent_errors_count = await _recent_error_count(session)

    stmt = select(SourceRow).order_by(SourceRow.name.asc())
    sources = list((await session.execute(stmt)).scalars().all())
    evaluator = HealthEvaluator()
    health_rows: list[tuple[SourceRow, int]] = []
    for source in sources:
        transition = await evaluator.evaluate(session, source)
        health_rows.append((source, transition.consecutive_failures))

    html = _render_dashboard(counts, recent_errors_count, health_rows)
    return HTMLResponse(content=html, status_code=200)


def _render_dashboard(
    counts: CountsBlock,
    recent_errors_count: int,
    sources: list[tuple[SourceRow, int]],
) -> str:
    """Build the dashboard HTML from a small inline template.

    Concatenation is uglier than a template engine but adds zero deps
    and renders the same way for every operator. CSS is inlined so the
    page loads in one round trip.
    """
    rows = "\n".join(_source_row(source, consecutive) for source, consecutive in sources)
    return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <title>Datacrawlr — admin dashboard</title>
  <style>
    body {{ font-family: -apple-system, system-ui, sans-serif; margin: 24px;
            background: #0f1115; color: #e4e6ea; }}
    h1 {{ font-size: 22px; margin: 0 0 8px 0; }}
    h2 {{ font-size: 16px; margin: 24px 0 8px 0; color: #9aa0a6; }}
    table {{ border-collapse: collapse; width: 100%; font-size: 14px; }}
    th, td {{ padding: 8px 12px; border-bottom: 1px solid #2a2e36; text-align: left; }}
    th {{ background: #1a1d23; color: #c4c7cf; font-weight: 600; }}
    .pill {{ display: inline-block; padding: 2px 8px; border-radius: 4px;
             font-size: 12px; font-weight: 600; }}
    .pill-active {{ background: #1b3d2f; color: #5fd28a; }}
    .pill-degraded {{ background: #3d3a1b; color: #e0c947; }}
    .pill-failing {{ background: #3d1b1b; color: #f0746a; }}
    .pill-paused, .pill-inactive {{ background: #2a2e36; color: #9aa0a6; }}
    .counts {{ display: grid; grid-template-columns: repeat(5, 1fr);
               gap: 12px; margin-bottom: 8px; }}
    .stat {{ background: #1a1d23; padding: 12px; border-radius: 6px; }}
    .stat .n {{ font-size: 24px; font-weight: 700; }}
    .stat .l {{ font-size: 12px; color: #9aa0a6; }}
  </style>
</head>
<body>
  <h1>Datacrawlr — admin dashboard</h1>
  <div class="counts">
    <div class="stat"><div class="n">{counts.datasets:,}</div><div class="l">datasets</div></div>
    <div class="stat"><div class="n">{counts.sources}</div><div class="l">sources</div></div>
    <div class="stat"><div class="n">{counts.relationships:,}</div>
      <div class="l">relationships</div></div>
    <div class="stat"><div class="n">{counts.crawl_logs:,}</div>
      <div class="l">crawl runs</div></div>
    <div class="stat"><div class="n">{recent_errors_count}</div>
      <div class="l">errors (24h)</div></div>
  </div>
  <h2>Source health</h2>
  <table>
    <thead>
      <tr>
        <th>Source</th><th>Platform</th><th>Status</th>
        <th>Consec. failures</th><th>Last success</th>
      </tr>
    </thead>
    <tbody>
{rows}
    </tbody>
  </table>
  <p style="margin-top: 24px; color: #6c7280; font-size: 12px;">
    Refresh manually. Live metrics + alerts in
    <a href="http://localhost:3001" style="color: #5b9aff;">Grafana</a>.
  </p>
</body>
</html>"""


def _source_row(source: SourceRow, consecutive: int) -> str:
    """One row of the dashboard's source-health table."""
    status = source.status
    pill_class = f"pill-{status}"
    last_success = source.last_success_at.isoformat() if source.last_success_at else "—"
    platform_value = (
        source.platform.value if hasattr(source.platform, "value") else str(source.platform)
    )
    return (
        f"      <tr><td>{_escape(source.name)}</td>"
        f"<td>{_escape(platform_value)}</td>"
        f'<td><span class="pill {pill_class}">{_escape(status)}</span></td>'
        f"<td>{consecutive}</td>"
        f"<td>{_escape(last_success)}</td></tr>"
    )


def _escape(value: object) -> str:
    """Tiny HTML-escape so a maliciously-named source can't inject."""
    import html as _html

    return _html.escape(str(value), quote=True)


def _approx_p95(samples: Any) -> float:
    """Crude p95 from a Histogram's bucket samples.

    We don't have the raw observations server-side, so we walk
    cumulative bucket counts and pick the first ``le`` whose count
    crosses 0.95 * total. Good enough for an operator dashboard;
    serious latency monitoring lives in Grafana.
    """
    buckets: list[tuple[float, float]] = []
    total = 0.0
    for sample in samples:
        if sample.name.endswith("_bucket"):
            le_raw = sample.labels.get("le", "+Inf")
            le = float("inf") if le_raw == "+Inf" else float(le_raw)
            buckets.append((le, sample.value))
        elif sample.name.endswith("_count"):
            total = sample.value
    if not total or not buckets:
        return 0.0
    target = total * 0.95
    buckets.sort(key=lambda kv: kv[0])
    for le, cumulative in buckets:
        if cumulative >= target:
            return 0.0 if le == float("inf") else float(le)
    return 0.0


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


async def _load_takedown(session: AsyncSession, takedown_id: str) -> TakedownRow:
    """Resolve + validate a takedown id; 404 if unknown."""
    import uuid as _uuid

    try:
        as_uuid = _uuid.UUID(takedown_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail="Takedown not found") from exc
    row = await session.get(TakedownRow, as_uuid)
    if row is None:
        raise HTTPException(status_code=404, detail="Takedown not found")
    return row


async def _slug_lookup(
    session: AsyncSession, ids: list[Any]
) -> dict[Any, str]:
    """Fetch ``{dataset_id: slug}`` for a small list of ids."""
    clean = [i for i in ids if i is not None]
    if not clean:
        return {}
    stmt = select(DatasetRow.id, DatasetRow.slug).where(DatasetRow.id.in_(clean))
    return {row[0]: row[1] for row in (await session.execute(stmt)).all()}


def _takedown_to_response(
    row: TakedownRow, slug_by_id: dict[Any, str]
) -> TakedownDetailResponse:
    return TakedownDetailResponse(
        id=str(row.id),
        dataset_id=str(row.dataset_id) if row.dataset_id else None,
        slug=slug_by_id.get(row.dataset_id) if row.dataset_id else None,
        requester_email=row.requester_email,
        requester_name=row.requester_name,
        requested_by=row.requested_by,
        reason=row.reason,
        reason_code=row.reason_code,
        details=row.details,
        evidence_url=row.evidence_url,
        status=row.status,
        requested_at=row.requested_at,
        resolved_at=row.resolved_at,
        resolved_by=row.resolved_by,
        notes=row.notes,
    )


def _extract_risk_level(dataset: DatasetRow) -> str:
    """Pull ``risk_level`` from ``dataset.license_intelligence``.

    The column is JSONB and may be ``None`` or a dict; we tolerate both
    so the endpoint stays robust against schema drift.
    """
    intel = getattr(dataset, "license_intelligence", None)
    if isinstance(intel, dict):
        level = intel.get("risk_level")
        if isinstance(level, str):
            return level
    return "unknown"


__all__ = ["router"]
