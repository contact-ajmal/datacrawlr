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
            # Phase 10.2: weekly DOI citation-graph expansion. Sunday
            # 02:00 UTC is the lowest-traffic slot for most upstream
            # sources, so the DOI follow-through hits them off-peak.
            "citation-graph-expand": {
                "task": "discover.expand_citation_graph",
                "schedule": crontab(day_of_week=0, hour=2, minute=0),
                "kwargs": {
                    "seed_dataset_id": None,
                    "depth": 1,
                    "max_expansions": 200,
                },
                "options": {"expires": 21_600},  # 6h — don't re-fire if it backs up
            },
        }
    )


apply_schedule()
