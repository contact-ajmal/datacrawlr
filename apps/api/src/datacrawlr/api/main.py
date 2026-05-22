"""FastAPI entrypoint for the Datacrawlr API.

The app is split into two routers: top-level health/liveness probes that
infrastructure can hit without any version coupling, and a ``/v1`` sub-app
where every public endpoint will mount.
"""

from __future__ import annotations

import os
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any
from urllib.parse import urlparse, urlunparse

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from datacrawlr import __version__ as app_version
from datacrawlr.api.routers import (
    admin,
    collections,
    datasets,
    graph,
    health,
    models,
    search,
    sources,
    stats,
    takedowns,
)
from datacrawlr.db.session import get_engine
from datacrawlr.observability import register_app as register_observability
from datacrawlr.settings import get_settings
from datacrawlr.utils.logger import get_logger

PRODUCTION_ORIGINS = [
    "https://datacrawlr.com",
    "https://www.datacrawlr.com",
]

START_MONOTONIC = time.monotonic()
BUILD_SHA = os.getenv("BUILD_SHA", "dev")

log = get_logger(__name__)


def _mask_credentials(url: str) -> str:
    """Replace the ``user:password`` segment of a URL with ``***`` for logs."""
    parsed = urlparse(url)
    if parsed.username is None:
        return url
    netloc = parsed.hostname or ""
    if parsed.port:
        netloc = f"{netloc}:{parsed.port}"
    netloc = f"***:***@{netloc}"
    return urlunparse(parsed._replace(netloc=netloc))


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    log.info(
        "api_starting",
        version=app_version,
        env=settings.app_env,
        build_sha=BUILD_SHA,
        database_url=_mask_credentials(settings.database_url),
        redis_url=_mask_credentials(str(settings.redis_url)),
        opensearch_url=str(settings.opensearch_url),
    )
    try:
        yield
    finally:
        log.info("api_stopping")
        await get_engine().dispose()


def _install_admin_openapi_security(app: FastAPI) -> None:
    """Patch the v1 sub-app's OpenAPI to declare the X-Admin-Key scheme.

    FastAPI auto-discovers security schemes from dependencies attached to
    individual routes, but :class:`APIRouter` ``dependencies=[...]`` are
    applied transparently and don't always surface in OpenAPI. We
    register the scheme + apply it to every ``/admin/*`` operation so
    Swagger UI renders an authorize box.
    """
    from fastapi.openapi.utils import get_openapi

    def _openapi() -> dict[str, Any]:
        if app.openapi_schema:
            return app.openapi_schema
        schema = get_openapi(
            title=app.title,
            version=app.version,
            description=app.description,
            routes=app.routes,
        )
        schema.setdefault("components", {}).setdefault("securitySchemes", {})[
            "AdminKey"
        ] = {
            "type": "apiKey",
            "in": "header",
            "name": "X-Admin-Key",
            "description": "Operator-only admin secret.",
        }
        for path, ops in schema.get("paths", {}).items():
            if "/admin" not in path:
                continue
            for op in ops.values():
                if isinstance(op, dict):
                    op.setdefault("security", []).append({"AdminKey": []})
        app.openapi_schema = schema
        return schema

    app.openapi = _openapi  # type: ignore[method-assign]


def create_app() -> FastAPI:
    settings = get_settings()

    app = FastAPI(
        title="Datacrawlr API",
        version=app_version,
        description=(
            "Datacrawlr indexes dataset metadata harvested from public catalogs "
            "(HuggingFace, OpenML, Zenodo, Kaggle, CKAN portals, ...). Metadata "
            "only — no data mirroring, no scraping behind auth."
        ),
        lifespan=lifespan,
        docs_url="/docs",
        redoc_url="/redoc",
        openapi_url="/openapi.json",
    )

    allowed_origins = sorted(set(settings.frontend_urls) | set(PRODUCTION_ORIGINS))
    app.add_middleware(
        CORSMiddleware,
        allow_origins=allowed_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # Observability: ``/metrics`` + per-request id / latency middleware.
    # Lives on the outer app so a Prometheus scraper hits an unversioned
    # path and request-id propagation covers both ``/v1`` and the
    # liveness probes.
    register_observability(app)

    # Top-level: liveness/readiness probes are kept un-versioned so probes
    # never need a coordinated deploy.
    app.include_router(health.public_router)

    # Versioned sub-app — every domain router will mount under here.
    v1 = FastAPI(
        title="Datacrawlr API v1",
        version=app_version,
        description="Versioned API surface. Mounted under /v1 by the parent app.",
    )
    v1.include_router(health.v1_router)
    v1.include_router(datasets.router)
    v1.include_router(search.router)
    v1.include_router(graph.router)
    v1.include_router(sources.router)
    v1.include_router(stats.router)
    v1.include_router(models.router)
    v1.include_router(collections.router)
    v1.include_router(collections.curators_router)
    v1.include_router(takedowns.takedowns_router)
    v1.include_router(takedowns.transparency_router)
    v1.include_router(admin.router)
    _install_admin_openapi_security(v1)
    app.mount("/v1", v1)
    # Expose the versioned sub-app so tests can apply dependency overrides
    # to it directly — mounting creates a separate FastAPI instance whose
    # ``dependency_overrides`` are independent of the outer app's.
    app.state.v1 = v1

    return app


app = create_app()
