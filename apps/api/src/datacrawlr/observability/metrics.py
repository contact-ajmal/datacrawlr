"""Prometheus metric definitions.

The module is deliberately small and import-cheap: every metric is a
module-level constant so any code path (API handler, Celery task,
enricher) can import and increment without circular dependencies. All
metrics share the default ``prometheus_client.REGISTRY`` so the
``/metrics`` endpoint serves them as one expo dump.

Naming follows the Prometheus convention ``datacrawlr_<noun>_<unit>``.
We avoid per-dataset cardinality (no slugs, no DOIs) because Prometheus
TSDB blows up on high-cardinality labels — labels stay bounded to
short enums (source platform, error kind, model name).
"""

from __future__ import annotations

from prometheus_client import Counter, Gauge, Histogram

# --------------------------------------------------------------------------
# HTTP / API
# --------------------------------------------------------------------------


http_requests_total = Counter(
    "datacrawlr_http_requests_total",
    "Total HTTP requests served by the API.",
    labelnames=("method", "path", "status"),
)


# Latency buckets cover the realistic API range (5ms cached → 5s search).
http_request_duration_seconds = Histogram(
    "datacrawlr_http_request_duration_seconds",
    "Latency distribution for API requests.",
    labelnames=("method", "path"),
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0),
)


# --------------------------------------------------------------------------
# Search
# --------------------------------------------------------------------------


search_requests_total = Counter(
    "datacrawlr_search_requests_total",
    "Total /v1/search requests (post-validation).",
)


search_latency_seconds = Histogram(
    "datacrawlr_search_latency_seconds",
    "End-to-end /v1/search handler latency (OpenSearch + Postgres hydrate).",
    buckets=(0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.0, 5.0),
)


# --------------------------------------------------------------------------
# Crawl + normalization
# --------------------------------------------------------------------------


crawl_runs_total = Counter(
    "datacrawlr_crawl_runs_total",
    "Crawl runs by source and outcome.",
    labelnames=("source", "status"),  # source ∈ {huggingface, kaggle, ...}
)


# Crawl duration sits at minutes-to-hours; the buckets cover the
# realistic range and let p95 stay readable even at the long end.
crawl_duration_seconds = Histogram(
    "datacrawlr_crawl_duration_seconds",
    "Wall-clock duration of a single crawl run.",
    labelnames=("source",),
    buckets=(1, 5, 30, 60, 300, 900, 1800, 3600, 7200),
)


normalization_errors_total = Counter(
    "datacrawlr_normalization_errors_total",
    "Normalization failures, partitioned by source + error kind.",
    labelnames=("source", "error_kind"),
)


# --------------------------------------------------------------------------
# Enrichment + LLM
# --------------------------------------------------------------------------


enrichment_errors_total = Counter(
    "datacrawlr_enrichment_errors_total",
    "Per-enricher failures within the EnrichmentPipeline.",
    labelnames=("enricher",),
)


# Token counts are unbounded (could be millions/day) — Counter is the
# right shape. Cost calc happens in the dashboard layer via the static
# pricing table in :mod:`datacrawlr.enrichment.budget`.
llm_tokens_total = Counter(
    "datacrawlr_llm_tokens_total",
    "LLM tokens consumed, partitioned by model + direction.",
    labelnames=("model", "direction"),  # direction ∈ {input, output}
)


# --------------------------------------------------------------------------
# Inventory gauges
# --------------------------------------------------------------------------


datasets_total = Gauge(
    "datacrawlr_datasets_total",
    "Canonical datasets in the store, partitioned by source.",
    labelnames=("source",),
    # ``livesum`` makes this work under PROMETHEUS_MULTIPROC_DIR — each
    # process publishes its own view (here only the API server queries
    # Postgres, so the sum is just that one view); without an explicit
    # mode prometheus_client refuses to start in multiproc mode.
    multiprocess_mode="livesum",
)


__all__ = [
    "crawl_duration_seconds",
    "crawl_runs_total",
    "datasets_total",
    "enrichment_errors_total",
    "http_request_duration_seconds",
    "http_requests_total",
    "llm_tokens_total",
    "normalization_errors_total",
    "search_latency_seconds",
    "search_requests_total",
]
