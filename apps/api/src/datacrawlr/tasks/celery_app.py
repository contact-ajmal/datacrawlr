"""Celery application factory.

Importable as ``celery -A datacrawlr.tasks.celery_app worker`` /``beat``.
"""

from __future__ import annotations

from celery import Celery
from celery.schedules import crontab  # noqa: F401  (used by future schedules)

from datacrawlr.settings import get_settings

settings = get_settings()
broker_url = str(settings.redis_url)

app = Celery(
    "datacrawlr",
    broker=broker_url,
    backend=broker_url,
    include=[
        "datacrawlr.tasks.crawl",
        "datacrawlr.tasks.normalize",
        "datacrawlr.tasks.enrich",
        "datacrawlr.tasks.index",
    ],
)

app.conf.update(
    task_acks_late=True,
    worker_prefetch_multiplier=1,
    task_time_limit=3600,
    task_soft_time_limit=3000,
    broker_connection_retry_on_startup=True,
    timezone="UTC",
    enable_utc=True,
    # Beat schedule is intentionally empty — phases 4+ register periodic
    # crawls here.
    beat_schedule={},
)

if __name__ == "__main__":  # pragma: no cover
    app.start()
