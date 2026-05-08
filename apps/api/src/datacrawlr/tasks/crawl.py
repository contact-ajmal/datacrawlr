"""Crawl Celery tasks.

Stub for Phase 1; Phase 4 fills this in with per-source crawl tasks.
The module must be importable so ``celery_app.include`` resolves at startup.
"""

from __future__ import annotations

from datacrawlr.tasks.celery_app import app

__all__ = ["app"]
