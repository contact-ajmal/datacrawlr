"""HTTP-side observability glue.

Two pieces hang off ``register_app``:

    * ``/metrics`` route — serves the Prometheus expo format from the
      default registry. Lives on the *outer* FastAPI app so a
      Prometheus scraper hits ``GET /metrics`` (unversioned) without
      needing to know about ``/v1``.
    * Request middleware — generates a per-request UUID, stamps it on
      ``structlog`` contextvars + the response header, and records the
      HTTP counter + latency histogram once the response is sent.

Path normalisation: the histogram labels would explode if we used the
raw request path (every dataset slug becomes its own series). We use
the matched route template (``/v1/datasets/{slug}``) when available,
falling back to ``"unmatched"``.
"""

from __future__ import annotations

import time
import uuid
from collections.abc import Awaitable, Callable

import structlog
from fastapi import FastAPI, Request, Response
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest

from datacrawlr.observability.metrics import (
    http_request_duration_seconds,
    http_requests_total,
)
from datacrawlr.observability.multiproc import build_registry, init_multiproc_dir

REQUEST_ID_HEADER = "x-request-id"


def register_app(app: FastAPI) -> None:
    """Install ``/metrics`` + the per-request middleware on ``app``."""
    # Ensure PROMETHEUS_MULTIPROC_DIR exists *before* any metric is
    # serialised; in single-process mode this is a no-op.
    init_multiproc_dir()

    @app.get("/metrics", include_in_schema=False)
    async def _metrics() -> Response:
        # Refresh the inventory gauge from Postgres on each scrape.
        # Failures are swallowed so /metrics never 500s — a scraper
        # blip shouldn't take the whole observability stack down.
        try:
            await _refresh_datasets_gauge()
        except Exception:  # pragma: no cover — DB outage path
            pass
        # ``build_registry`` returns either the default REGISTRY (local
        # dev) or a fresh ``CollectorRegistry`` backed by
        # ``MultiProcessCollector`` (docker, where API + worker share a
        # dir). Same expo format either way.
        return Response(
            content=generate_latest(build_registry()),
            media_type=CONTENT_TYPE_LATEST,
        )

    @app.middleware("http")
    async def _observability_middleware(
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        # Honour upstream request ids if a proxy sent one — we still
        # want all logs in a chain to share an id when the operator
        # hands us a UUID from the edge.
        request_id = request.headers.get(REQUEST_ID_HEADER) or uuid.uuid4().hex
        structlog.contextvars.clear_contextvars()
        structlog.contextvars.bind_contextvars(
            request_id=request_id,
            method=request.method,
            path=request.url.path,
        )

        started = time.perf_counter()
        try:
            response = await call_next(request)
        except Exception:
            # Record a synthetic 5xx so the counter reflects truly
            # failed requests, then re-raise so the existing handler
            # chain runs.
            http_requests_total.labels(
                method=request.method,
                path=_path_label(request),
                status="500",
            ).inc()
            raise
        else:
            duration = time.perf_counter() - started
            path_label = _path_label(request)
            http_requests_total.labels(
                method=request.method,
                path=path_label,
                status=str(response.status_code),
            ).inc()
            http_request_duration_seconds.labels(
                method=request.method,
                path=path_label,
            ).observe(duration)
            response.headers[REQUEST_ID_HEADER] = request_id
            return response
        finally:
            structlog.contextvars.clear_contextvars()


def _path_label(request: Request) -> str:
    """Match-aware path for the histogram label.

    FastAPI exposes the matched route template at ``request.scope["route"]``
    once routing has run. Before that — and for mounts — we get the
    Starlette ``Route``/``Mount`` instance instead, so we fall back to
    the raw path with a one-shot truncation to keep cardinality bounded.
    """
    route = request.scope.get("route")
    template = getattr(route, "path", None)
    if isinstance(template, str) and template:
        return template
    raw = request.url.path
    # Crude collapse for anything we don't recognise: keep the first two
    # segments so ``/v1/datasets/abc`` collapses to ``/v1/datasets`` rather
    # than emitting a unique label per slug.
    parts = [p for p in raw.split("/") if p]
    if len(parts) >= 2:
        return "/" + "/".join(parts[:2])
    return raw or "/"


async def _refresh_datasets_gauge() -> None:
    """Set ``datacrawlr_datasets_total`` per source from a live DB count.

    Lives behind the /metrics handler rather than a periodic task so
    the gauge is always accurate at scrape time; the cost is one tiny
    aggregate query per Prometheus tick.
    """
    from sqlalchemy import func, select

    from datacrawlr.db.session import get_sessionmaker
    from datacrawlr.models.orm import DatasetRow
    from datacrawlr.observability.metrics import datasets_total

    sm = get_sessionmaker()
    async with sm() as session:
        stmt = (
            select(DatasetRow.source_platform, func.count())
            .group_by(DatasetRow.source_platform)
        )
        rows = (await session.execute(stmt)).all()
    # Reset known labels then re-publish — avoids stale entries when a
    # source has been disabled.
    datasets_total.clear()
    for source, count in rows:
        label = source.value if hasattr(source, "value") else str(source)
        datasets_total.labels(source=label).set(int(count))


__all__ = ["REQUEST_ID_HEADER", "register_app"]
