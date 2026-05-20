"""Celery application factory.

Importable as ``celery -A datacrawlr.tasks.celery_app worker`` /``beat``.
"""

from __future__ import annotations

import os
from typing import Any

from celery import Celery
from celery.schedules import crontab  # noqa: F401  (used by future schedules)
from celery.signals import worker_process_init, worker_process_shutdown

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
        "datacrawlr.tasks.discover",
        "datacrawlr.tasks.compliance",
        "datacrawlr.tasks.benchmarks",
    ],
    # Routing tasks to a queue is overkill for Phase 5; one default queue.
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

# Importing the schedules module installs entries on app.conf.beat_schedule.
# Done at the bottom because it depends on `app` being defined above.
from datacrawlr.tasks import schedules as _schedules  # noqa: E402, F401

# --------------------------------------------------------------------------
# Prometheus multi-process glue
#
# When PROMETHEUS_MULTIPROC_DIR is set, every Celery worker child
# writes its metric samples to an mmap file in that dir; the API's
# /metrics endpoint reads them back via MultiProcessCollector.
#
# The init signal makes sure the dir exists in each child (in case
# the volume mount lands empty); the shutdown signal removes the
# child's mmap files so retired PIDs don't leave stale samples behind.
# --------------------------------------------------------------------------


@worker_process_init.connect
def _on_worker_init(**_: Any) -> None:  # pragma: no cover — process-fork path
    from datacrawlr.observability.multiproc import init_multiproc_dir

    init_multiproc_dir()


@worker_process_shutdown.connect
def _on_worker_shutdown(**_: Any) -> None:  # pragma: no cover — process-exit path
    from datacrawlr.observability.multiproc import mark_dead

    mark_dead(os.getpid())


if __name__ == "__main__":  # pragma: no cover
    app.start()
