"""Beat schedule definitions.

Importing this module mutates ``celery_app.conf.beat_schedule`` in place;
:mod:`datacrawlr.tasks.celery_app` imports it at module load so beat sees
the schedule on startup.
"""

from __future__ import annotations

from celery.schedules import crontab

from datacrawlr.tasks.celery_app import app


def apply_schedule() -> None:
    """Idempotently install the project's beat schedule on the Celery app."""
    app.conf.beat_schedule.update(
        {
            "refresh-due-sources": {
                "task": "crawl.tick_scheduler",
                "schedule": crontab(minute="*/15"),
                "options": {"expires": 600},
            },
        }
    )


apply_schedule()
