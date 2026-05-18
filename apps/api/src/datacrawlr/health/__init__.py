"""Connector source-health monitoring.

Public surface:
    HealthEvaluator     — decides the new ``status`` after a crawl run
    HealthAlert         — payload sent to OPS_WEBHOOK_URL on transitions
    notify_transition   — POSTs the alert; fail-open
"""

from datacrawlr.health.evaluator import HealthEvaluator, HealthTransition
from datacrawlr.health.notifier import HealthAlert, notify_transition

__all__ = [
    "HealthAlert",
    "HealthEvaluator",
    "HealthTransition",
    "notify_transition",
]
