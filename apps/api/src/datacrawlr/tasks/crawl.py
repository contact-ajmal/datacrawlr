"""Crawl orchestration tasks.

The Celery surface is intentionally thin: each task wraps an ``asyncio.run``
call into an async helper. That keeps the actual work testable without
spinning up Celery, and keeps the task functions readable.

Lifecycle of ``run_source_crawl``:

    1. Open a session, look up the ``SourceRow``, resolve the connector
       class from the registry by ``source_platform``.
    2. Call ``SourceRepository.mark_run_started`` to open a ``CrawlLogRow``
       and stamp ``last_run_at`` on the source so concurrent ticks don't
       double-fire it. Commit so the row is visible.
    3. Drive the connector in a fresh ``HttpClient`` + per-source rate
       limiter. For each batch, fan out one ``normalize.dataset`` task per
       ``RawDataset`` and advance the cursor.
    4. On clean exit: persist the new cursor on ``SourceRow.config`` and
       call ``mark_run_completed`` with the run stats.
    5. On failure: close the crawl log with ``status="failed"`` and a
       short error summary, then re-raise so Celery applies the retry
       policy declared on the task.
"""

from __future__ import annotations

import asyncio
import time
import uuid
from typing import Any

from datacrawlr.compliance.rate_limit import RateLimiter
from datacrawlr.connectors.base import ConnectorContext
from datacrawlr.connectors.registry import (
    ConnectorRegistrationError,
    get_benchmark_connector,
    get_connector,
    get_model_connector,
)
from datacrawlr.db.repositories.source import SourceRepository
from datacrawlr.db.session import get_sessionmaker
from datacrawlr.models.enums import ModelSourcePlatform, SourceKind, SourcePlatform
from datacrawlr.models.orm import CrawlLogRow, SourceRow
from datacrawlr.tasks._lifecycle import task_lifecycle
from datacrawlr.tasks.benchmarks import normalize_benchmark_task
from datacrawlr.tasks.celery_app import app
from datacrawlr.tasks.normalize import normalize_dataset_task, normalize_model_task
from datacrawlr.utils.http import HttpClient
from datacrawlr.utils.logger import get_logger

log = get_logger(__name__)


# ---------------------------------------------------------------------------
# Public Celery tasks
# ---------------------------------------------------------------------------


@app.task(  # type: ignore[untyped-decorator]
    name="crawl.run_source",
    bind=True,
    max_retries=3,
    default_retry_delay=300,
)
def run_source_crawl(
    self: Any,
    source_id: str,
    batch_size: int = 100,
    max_batches: int | None = None,
) -> dict[str, Any]:
    """Run a full crawl of one source. Retries with backoff on failure."""
    try:
        return asyncio.run(
            _run_source_crawl_async(
                uuid.UUID(source_id),
                batch_size=batch_size,
                max_batches=max_batches,
            )
        )
    except Exception as exc:  # pragma: no cover — exercised via Celery
        log.error("crawl_failed", source_id=source_id, error=str(exc))
        raise self.retry(exc=exc) from exc


@app.task(name="crawl.refresh_dataset")  # type: ignore[untyped-decorator]
def refresh_dataset_task(dataset_id: str) -> dict[str, Any]:
    """Refresh a single dataset's metadata from its source."""
    return asyncio.run(_refresh_dataset_async(uuid.UUID(dataset_id)))


@app.task(name="crawl.tick_scheduler")  # type: ignore[untyped-decorator]
def tick_scheduler() -> dict[str, Any]:
    """Find sources due for refresh and enqueue ``crawl.run_source`` for each."""
    return asyncio.run(_tick_scheduler_async())


# ---------------------------------------------------------------------------
# Async helpers — testable without Celery.
# ---------------------------------------------------------------------------


async def _run_source_crawl_async(
    source_id: uuid.UUID,
    batch_size: int = 100,
    max_batches: int | None = None,
) -> dict[str, Any]:
    async with task_lifecycle():
        return await _run_source_crawl_inner(source_id, batch_size, max_batches)


async def _run_source_crawl_inner(
    source_id: uuid.UUID,
    batch_size: int,
    max_batches: int | None,
) -> dict[str, Any]:
    sm = get_sessionmaker()
    sources = SourceRepository()

    # Open the run + capture the source snapshot.
    async with sm() as session:
        source = await session.get(SourceRow, source_id)
        if source is None:
            raise ValueError(f"source {source_id} not found")

        # Pick the registry that matches the source's kind — datasets
        # and models share the "huggingface" platform string but each
        # has its own connector class registered under its own enum.
        kind = source.kind or SourceKind.DATASETS.value
        try:
            if kind == SourceKind.MODELS.value:
                connector_cls = get_model_connector(
                    ModelSourcePlatform(_platform_value(source.platform))
                )
            elif kind == SourceKind.BENCHMARKS.value:
                # Benchmark connectors are keyed by source_name —
                # multiple connectors share ``ModelSourcePlatform.HUGGINGFACE``
                # so the source row's own name is the discriminator.
                connector_cls = get_benchmark_connector(source.name)
            else:
                connector_cls = get_connector(source.platform)
        except ConnectorRegistrationError as exc:
            raise ValueError(
                f"no connector registered for platform {source.platform!r} "
                f"(kind={kind})"
            ) from exc

        crawl_log = await sources.mark_run_started(session, source.id)
        await session.commit()

        crawl_log_id = crawl_log.id
        platform = source.platform
        base_url = source.base_url
        rps = source.rate_limit_rps
        # Use ``last_success_at`` for the incremental boundary —
        # ``last_run_at`` was just stamped to "now" by mark_run_started, so
        # passing it would truncate every freshly-modified item upstream.
        last_run_at = source.last_success_at
        config = dict(source.config or {})

    cursor = config.get("last_cursor")
    rate_limiter = RateLimiter(rps=rps)
    stats: dict[str, Any] = {
        "datasets_seen": 0,
        "datasets_new": 0,
        "datasets_updated": 0,
        "errors_count": 0,
    }
    error_summary: str | None = None

    # Observability: time the whole run; record the outcome counter on
    # both happy and sad paths in the same shape so the dashboard's
    # ``status`` label is a single source of truth.
    from datacrawlr.observability.metrics import (
        crawl_duration_seconds,
        crawl_runs_total,
    )

    _run_started = time.perf_counter()
    _platform_label = _platform_value(platform)

    try:
        async with HttpClient(base_url=base_url) as http:
            connector = connector_cls(http, rate_limiter, source_config=config)
            ctx = ConnectorContext(
                source_id=source_id,
                last_run_at=last_run_at,
                cursor=cursor,
                config=config,
            )

            batches_done = 0
            while True:
                started = time.perf_counter()
                result = await connector.fetch_batch(ctx, batch_size=batch_size)
                duration_ms = round((time.perf_counter() - started) * 1000, 1)
                log.info(
                    "crawl_batch_fetched",
                    source_id=str(source_id),
                    platform=_platform_value(platform),
                    batch=batches_done,
                    fetched=len(result.datasets),
                    has_more=result.has_more,
                    duration_ms=duration_ms,
                )

                # Datasets, models, and benchmark scores are reported
                # on separate fields of ConnectorResult; a single
                # result typically carries one of the three. We fan
                # all three out to keep crawl.py agnostic to lane.
                for raw in result.datasets:
                    normalize_dataset_task.delay(
                        raw.model_dump(mode="json"),
                        _platform_value(platform),
                    )
                    stats["datasets_seen"] += 1
                for raw_model in result.models:
                    normalize_model_task.delay(
                        raw_model.model_dump(mode="json"),
                        _platform_value(platform),
                    )
                    stats["datasets_seen"] += 1
                for raw_score in result.scores:
                    normalize_benchmark_task.delay(
                        raw_score.model_dump(mode="json"),
                    )
                    stats["datasets_seen"] += 1
                stats["errors_count"] += len(result.errors)

                ctx = ctx.model_copy(update={"cursor": result.next_cursor})
                cursor = result.next_cursor
                batches_done += 1

                if not result.has_more:
                    break
                if max_batches is not None and batches_done >= max_batches:
                    break
    except Exception as exc:
        error_summary = f"{type(exc).__name__}: {exc!s}"
        stats["errors_count"] += 1
        log.error(
            "crawl_run_failed",
            source_id=str(source_id),
            platform=_platform_value(platform),
            error=error_summary,
        )
        async with sm() as session:
            await sources.mark_run_completed(
                session,
                crawl_log_id,
                {**stats, "status": "failed", "error_summary": error_summary},
            )
            await session.commit()
        crawl_runs_total.labels(source=_platform_label, status="failed").inc()
        crawl_duration_seconds.labels(source=_platform_label).observe(
            time.perf_counter() - _run_started
        )
        # Phase 11.3: health evaluator runs on both paths — a failure
        # transition is the one we most need to surface to operators.
        await _evaluate_health(source_id)
        raise

    # Happy-path close-out: write back the new cursor and mark the run done.
    async with sm() as session:
        source = await session.get(SourceRow, source_id)
        if source is not None:
            new_config = dict(source.config or {})
            if cursor is None:
                new_config.pop("last_cursor", None)
            else:
                new_config["last_cursor"] = cursor
            source.config = new_config
        await sources.mark_run_completed(
            session,
            crawl_log_id,
            {**stats, "status": "succeeded"},
        )
        await session.commit()

    crawl_runs_total.labels(source=_platform_label, status="succeeded").inc()
    crawl_duration_seconds.labels(source=_platform_label).observe(
        time.perf_counter() - _run_started
    )

    # Phase 11.3: roll the source-health state machine forward once the
    # log has landed. Failure-path takes the same evaluator branch
    # below; consolidating here keeps the rule in one place.
    await _evaluate_health(source_id)

    log.info(
        "crawl_run_succeeded",
        source_id=str(source_id),
        platform=_platform_value(platform),
        **stats,
    )
    return {
        "source_id": str(source_id),
        "crawl_log_id": str(crawl_log_id),
        "status": "succeeded",
        **stats,
    }


async def _evaluate_health(source_id: uuid.UUID) -> None:
    """Compute + persist the post-crawl status; fire an alert on change.

    Runs in its own session because by the time we get here the crawl's
    main session is already committed + closed. Failures are logged
    rather than raised — the crawl itself succeeded, the dashboard
    just won't show the transition until the next pass.
    """
    from datacrawlr.health import HealthEvaluator, notify_transition

    sm = get_sessionmaker()
    try:
        async with sm() as session:
            source = await session.get(SourceRow, source_id)
            if source is None:
                return
            transition = await HealthEvaluator().evaluate(session, source)
            if transition.changed:
                source.status = transition.new_status
                await session.commit()
                log.info(
                    "source_status_transition",
                    source_id=str(source_id),
                    name=source.name,
                    old=transition.old_status,
                    new=transition.new_status,
                    consecutive_failures=transition.consecutive_failures,
                )
                platform_value = (
                    source.platform.value
                    if hasattr(source.platform, "value")
                    else str(source.platform)
                )
                await notify_transition(
                    transition,
                    source_name=source.name,
                    platform=platform_value,
                )
    except Exception as exc:  # pragma: no cover — defensive
        log.warning("health_evaluate_failed", source_id=str(source_id), error=str(exc))


async def _refresh_dataset_async(dataset_id: uuid.UUID) -> dict[str, Any]:
    async with task_lifecycle():
        return await _refresh_dataset_inner(dataset_id)


async def _refresh_dataset_inner(dataset_id: uuid.UUID) -> dict[str, Any]:
    """Look up the dataset, fetch the latest from its source, fan out normalize."""
    from datacrawlr.models.orm import DatasetRow  # local import — DB-only path

    sm = get_sessionmaker()
    async with sm() as session:
        row = await session.get(DatasetRow, dataset_id)
        if row is None:
            return {"status": "missing", "dataset_id": str(dataset_id)}

        try:
            platform_enum = SourcePlatform(row.source_platform)
            connector_cls = get_connector(platform_enum)
        except (ValueError, ConnectorRegistrationError) as exc:
            return {
                "status": "no_connector",
                "dataset_id": str(dataset_id),
                "error": str(exc),
            }

        # Look up the source for base_url + rate limit. We pick the first
        # source whose platform matches; multi-source-per-platform setups
        # should resolve via the dataset's source_native_id pattern in
        # later iterations.
        source_repo = SourceRepository()
        sources = await source_repo.list(session, {"platform": platform_enum}, limit=1)
        source = sources[0] if sources else None

    if source is None:
        return {
            "status": "no_source_configured",
            "dataset_id": str(dataset_id),
            "platform": platform_enum.value,
        }

    rate_limiter = RateLimiter(rps=source.rate_limit_rps)
    async with HttpClient(base_url=source.base_url) as http:
        connector = connector_cls(
            http, rate_limiter, source_config=dict(source.config or {})
        )
        raw = await connector.fetch_one(row.source_native_id)
        if raw is None:
            return {"status": "missing_upstream", "dataset_id": str(dataset_id)}
        normalize_dataset_task.delay(raw.model_dump(mode="json"), platform_enum.value)

    return {"status": "queued_normalize", "dataset_id": str(dataset_id)}


async def _tick_scheduler_async() -> dict[str, Any]:
    async with task_lifecycle():
        return await _tick_scheduler_inner()


async def _tick_scheduler_inner() -> dict[str, Any]:
    sm = get_sessionmaker()
    async with sm() as session:
        due = await SourceRepository().list_due_for_refresh(session)
    enqueued = []
    for source in due:
        run_source_crawl.delay(str(source.id))
        enqueued.append(str(source.id))
    log.info("tick_scheduler", enqueued_count=len(enqueued))
    return {"enqueued": enqueued, "count": len(enqueued)}


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _platform_value(platform: SourcePlatform | str) -> str:
    return platform.value if hasattr(platform, "value") else str(platform)


# Suppress "imported but unused" for CrawlLogRow — kept around so callers
# importing this module also get the row class for typing.
__all__ = [
    "CrawlLogRow",
    "_refresh_dataset_async",
    "_run_source_crawl_async",
    "_tick_scheduler_async",
    "refresh_dataset_task",
    "run_source_crawl",
    "tick_scheduler",
]
