"""Source-health admin schemas (Phase 11.3)."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict
from pydantic.alias_generators import to_camel


def _camel_config() -> ConfigDict:
    return ConfigDict(
        alias_generator=to_camel,
        populate_by_name=True,
        from_attributes=True,
    )


class CrawlLogEntry(BaseModel):
    """Trimmed crawl-log shape attached to each source-health row."""

    model_config = _camel_config()

    id: str
    started_at: datetime
    finished_at: datetime | None = None
    status: str
    datasets_seen: int = 0
    datasets_new: int = 0
    errors_count: int = 0
    error_summary: str | None = None


class SourceHealthEntry(BaseModel):
    """One source's current health plus the last few crawl outcomes."""

    model_config = _camel_config()

    id: str
    name: str
    platform: str
    status: str
    last_run_at: datetime | None = None
    last_success_at: datetime | None = None
    consecutive_failures: int = 0
    recent_logs: list[CrawlLogEntry] = []


class SourceResetRequest(BaseModel):
    """Body for the admin reset endpoint."""

    model_config = _camel_config()

    target_status: str = "active"
    notes: str | None = None


__all__ = [
    "CrawlLogEntry",
    "SourceHealthEntry",
    "SourceResetRequest",
]
