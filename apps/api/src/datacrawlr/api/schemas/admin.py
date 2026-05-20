"""Request/response shapes for the admin sub-tree."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel


def _camel_config() -> ConfigDict:
    return ConfigDict(
        alias_generator=to_camel,
        populate_by_name=True,
        from_attributes=True,
    )


# --------------------------------------------------------------------------
# Acks for async actions (crawl, refresh, reindex, summary regen)
# --------------------------------------------------------------------------


class TaskAckResponse(BaseModel):
    """Returned by every fire-and-forget admin trigger.

    ``status`` is always ``"enqueued"`` on success — the task is in
    Celery's queue, not yet executed. Callers poll ``/admin/crawl-logs``
    (for crawls) or watch the dataset itself (for refresh/reindex) to
    observe completion.
    """

    model_config = _camel_config()

    status: Literal["enqueued"] = "enqueued"
    task: str
    task_id: str | None = None
    target: str | None = None


# --------------------------------------------------------------------------
# Takedowns
# --------------------------------------------------------------------------


class TakedownRequest(BaseModel):
    """Inbound takedown submission. Slug-addressed for ergonomics."""

    model_config = _camel_config()

    slug: str
    requested_by: str = Field(min_length=1, max_length=255)
    reason: str = Field(min_length=1)
    notes: str | None = None


class TakedownResponse(BaseModel):
    """Newly-created takedown record."""

    model_config = _camel_config()

    id: str
    slug: str
    requested_by: str
    reason: str
    status: str
    requested_at: datetime
    notes: str | None = None


# --------------------------------------------------------------------------
# Crawl logs
# --------------------------------------------------------------------------


class CrawlLogResponse(BaseModel):
    model_config = _camel_config()

    id: str
    source_id: str
    source_name: str | None = None
    platform: str | None = None
    started_at: datetime
    finished_at: datetime | None = None
    status: str
    datasets_seen: int = 0
    datasets_new: int = 0
    datasets_updated: int = 0
    errors_count: int = 0
    error_summary: str | None = None


# --------------------------------------------------------------------------
# System info
# --------------------------------------------------------------------------


class CountsBlock(BaseModel):
    """Pure-Postgres counts the operator dashboard needs."""

    model_config = _camel_config()

    datasets: int = 0
    relationships: int = 0
    sources: int = 0
    crawl_logs: int = 0
    takedowns_open: int = 0


class OpenSearchStats(BaseModel):
    model_config = _camel_config()

    index: str
    docs_count: int = 0
    size_in_bytes: int = 0
    reachable: bool = True
    error: str | None = None


class CeleryStats(BaseModel):
    model_config = _camel_config()

    queue_depth: int = 0
    queue: str = "default"
    reachable: bool = True
    error: str | None = None


class SystemInfoResponse(BaseModel):
    """Operational snapshot for the ``/admin/system/info`` dashboard view."""

    model_config = _camel_config()

    version: str
    env: str
    counts: CountsBlock
    opensearch: OpenSearchStats
    celery: CeleryStats
    recent_errors: int = 0
    extra: dict[str, Any] = Field(default_factory=dict)


class SystemMetricsResponse(BaseModel):
    """Curated metrics summary the operator UI renders without
    Prometheus access. The full series live at the un-versioned
    ``/metrics`` endpoint."""

    model_config = _camel_config()

    datasets_by_source: dict[str, int] = Field(default_factory=dict)
    crawl_runs_total: dict[str, int] = Field(default_factory=dict)
    enrichment_errors_total: dict[str, int] = Field(default_factory=dict)
    normalization_errors_total: int = 0
    search_requests_total: int = 0
    search_latency_p95_seconds: float = 0.0
    llm_tokens_total: dict[str, int] = Field(default_factory=dict)


class ModelDatasetLinkResponse(BaseModel):
    """One link surfaced by the model ↔ dataset link admin endpoint.

    Carries both ends of the join (slug + name) so the operator UI
    can render the row without a second lookup.
    """

    model_config = _camel_config()

    id: str
    model_id: str
    model_slug: str
    dataset_id: str
    dataset_slug: str
    dataset_name: str
    relation_kind: str
    confidence: float
    source: str
    discovered_at: datetime


class ModelDatasetLinkCreateRequest(BaseModel):
    """Inbound payload for ``POST /admin/model-links``.

    Slugs rather than UUIDs so an operator can hand-craft these from
    the dashboard without dereferencing ids first. ``relation_kind``
    is one of ``trained-on`` / ``finetuned-on`` / ``evaluated-on`` /
    ``distilled-from``.
    """

    model_config = _camel_config()

    model_slug: str
    dataset_slug: str
    relation_kind: str
    confidence: float = 1.0
    source: str = "manual"


class LLMBudgetWindow(BaseModel):
    """One row of the budget table — minute or day."""

    model_config = _camel_config()

    used: int
    limit: int
    remaining: int


class LLMBudgetResponse(BaseModel):
    """Reply to ``GET /v1/admin/llm/budget``.

    ``minuteResetsAt`` / ``dayResetsAt`` are the next wall-clock
    boundaries the operator can plan against — the per-minute counter
    rolls over at the next ``HH:MM:00``, the per-day counter at
    midnight UTC.
    """

    model_config = _camel_config()

    provider: str
    model: str
    per_minute: LLMBudgetWindow
    per_day: LLMBudgetWindow
    minute_resets_at: datetime
    day_resets_at: datetime


__all__ = [
    "CeleryStats",
    "CountsBlock",
    "CrawlLogResponse",
    "LLMBudgetResponse",
    "LLMBudgetWindow",
    "ModelDatasetLinkCreateRequest",
    "ModelDatasetLinkResponse",
    "OpenSearchStats",
    "SystemInfoResponse",
    "SystemMetricsResponse",
    "TakedownRequest",
    "TakedownResponse",
    "TaskAckResponse",
]
