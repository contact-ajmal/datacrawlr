"""Health, readiness, and liveness probes plus `/v1` version info.

Kept dependency-free at import time so a failing infra dep cannot prevent
the API process from starting (otherwise probes can't report what's wrong).
"""

from __future__ import annotations

import os
import time
from typing import Literal

import httpx
import redis.asyncio as redis
from fastapi import APIRouter
from pydantic import BaseModel
from sqlalchemy import text

from datacrawlr import __version__ as app_version
from datacrawlr.db.session import get_engine
from datacrawlr.settings import get_settings
from datacrawlr.utils.logger import get_logger

START_MONOTONIC = time.monotonic()
BUILD_SHA = os.getenv("BUILD_SHA", "dev")

log = get_logger(__name__)

public_router = APIRouter(tags=["health"])
v1_router = APIRouter(tags=["meta"])

DependencyStatus = Literal["ok", "error"]


class DependencyResult(BaseModel):
    status: DependencyStatus
    detail: str | None = None
    latency_ms: float | None = None


class HealthResponse(BaseModel):
    status: Literal["ok", "degraded"]
    version: str
    env: str
    dependencies: dict[str, DependencyResult]


class VersionResponse(BaseModel):
    name: str = "datacrawlr-api"
    version: str
    env: str
    build_sha: str
    uptime_seconds: float


async def _check_postgres() -> DependencyResult:
    started = time.perf_counter()
    try:
        engine = get_engine()
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
    except Exception as exc:  # pragma: no cover — exercised only on failure
        return DependencyResult(status="error", detail=str(exc))
    return DependencyResult(
        status="ok", latency_ms=round((time.perf_counter() - started) * 1000, 2)
    )


async def _check_redis() -> DependencyResult:
    started = time.perf_counter()
    settings = get_settings()
    client: redis.Redis | None = None
    try:
        client = redis.Redis.from_url(str(settings.redis_url))
        await client.ping()
    except Exception as exc:  # pragma: no cover
        return DependencyResult(status="error", detail=str(exc))
    finally:
        if client is not None:
            await client.aclose()
    return DependencyResult(
        status="ok", latency_ms=round((time.perf_counter() - started) * 1000, 2)
    )


async def _check_opensearch() -> DependencyResult:
    started = time.perf_counter()
    settings = get_settings()
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            resp = await client.get(f"{str(settings.opensearch_url).rstrip('/')}/_cluster/health")
            resp.raise_for_status()
    except Exception as exc:  # pragma: no cover
        return DependencyResult(status="error", detail=str(exc))
    return DependencyResult(
        status="ok", latency_ms=round((time.perf_counter() - started) * 1000, 2)
    )


@public_router.get("/health", response_model=HealthResponse)
async def health() -> HealthResponse:
    """Aggregate health: each dep probed in turn, status `degraded` if any fail."""
    settings = get_settings()
    deps = {
        "postgres": await _check_postgres(),
        "redis": await _check_redis(),
        "opensearch": await _check_opensearch(),
    }
    status: Literal["ok", "degraded"] = (
        "ok" if all(d.status == "ok" for d in deps.values()) else "degraded"
    )
    return HealthResponse(
        status=status, version=app_version, env=settings.app_env, dependencies=deps
    )


@public_router.get("/health/ready", response_model=HealthResponse)
async def ready() -> HealthResponse:
    """Readiness: identical to /health but semantically gates traffic."""
    return await health()


@public_router.get("/health/live")
async def live() -> dict[str, str]:
    """Liveness: process is up. No dependency checks."""
    return {"status": "ok"}


@v1_router.get("/", response_model=VersionResponse)
async def version_info() -> VersionResponse:
    """Service identity + uptime; mounted at GET /v1/."""
    settings = get_settings()
    return VersionResponse(
        version=app_version,
        env=settings.app_env,
        build_sha=BUILD_SHA,
        uptime_seconds=round(time.monotonic() - START_MONOTONIC, 2),
    )
