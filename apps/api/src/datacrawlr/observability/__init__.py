"""Observability layer: Prometheus metrics + request-id middleware.

Public surface:
    metrics.*             — counters, histograms, gauges (single REGISTRY)
    register_app(app)     — installs the request middleware + /metrics route
"""

from datacrawlr.observability.metrics import (
    crawl_duration_seconds,
    crawl_runs_total,
    datasets_total,
    enrichment_errors_total,
    http_request_duration_seconds,
    http_requests_total,
    llm_tokens_total,
    normalization_errors_total,
    search_latency_seconds,
    search_requests_total,
)
from datacrawlr.observability.middleware import register_app

__all__ = [
    "crawl_duration_seconds",
    "crawl_runs_total",
    "datasets_total",
    "enrichment_errors_total",
    "http_request_duration_seconds",
    "http_requests_total",
    "llm_tokens_total",
    "normalization_errors_total",
    "register_app",
    "search_latency_seconds",
    "search_requests_total",
]
