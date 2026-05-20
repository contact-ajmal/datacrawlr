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
            # Phase 11.1: weekly license-violation scan. Sunday 03:00
            # UTC sits an hour after the citation-graph expand so the
            # two heavy weekly jobs don't pile onto the same worker
            # slot.
            "license-violation-scan": {
                "task": "compliance.scan_license_violations",
                "schedule": crontab(day_of_week=0, hour=3, minute=0),
                "options": {"expires": 21_600},
            },
            # M1.4: nightly composite-rank recompute. Daily so a fresh
            # leaderboard harvest lands a new global ranking the next
            # morning. 03:00 UTC sits in the low-traffic window
            # between the weekly heavy jobs.
            "recompute-composite-ranks": {
                "task": "enrich.recompute_composite_ranks",
                "schedule": crontab(hour=3, minute=0),
                "options": {"expires": 3_600},
            },
            # M1.7: weekly model ↔ dataset relink. Mondays 04:00 UTC.
            # Newly-indexed datasets may match models the linker
            # couldn't resolve on the original enrichment pass; this
            # batch closes that loop without anyone having to
            # manually re-run anything.
            "relink-all-models": {
                "task": "enrich.relink_all_models",
                "schedule": crontab(day_of_week=1, hour=4, minute=0),
                "options": {"expires": 14_400},
            },
        }
    )


apply_schedule()
