"""Source-listing + health response shapes (Phase 7.2)."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict
from pydantic.alias_generators import to_camel


def _camel_config() -> ConfigDict:
    return ConfigDict(
        alias_generator=to_camel,
        populate_by_name=True,
        from_attributes=True,
    )


class SourceResponse(BaseModel):
    """One row in GET /v1/sources."""

    model_config = _camel_config()

    name: str
    platform: str
    base_url: str
    status: str
    total_datasets: int
    last_run_at: datetime | None = None
    last_success_at: datetime | None = None
    refresh_cadence_seconds: int


class SourceHealthResponse(BaseModel):
    """One-platform health snapshot for GET /v1/sources/{platform}/health."""

    model_config = _camel_config()

    platform: str
    status: Literal["ok", "stale", "failing", "unknown"]
    last_success_at: datetime | None = None
    last_run_at: datetime | None = None
    total_datasets: int
    detail: str | None = None


class PublicStatsResponse(BaseModel):
    """Top-level platform counters served at GET /v1/stats."""

    model_config = _camel_config()

    total_datasets: int
    total_sources: int
    total_relationships: int
    last_updated_at: datetime | None = None


__all__ = [
    "PublicStatsResponse",
    "SourceHealthResponse",
    "SourceResponse",
]
