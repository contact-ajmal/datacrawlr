"""Enrichment Celery tasks.

Stub for Phase 5; Phase 6 fills this in (ML task classifier, embeddings,
license intelligence, AI summary). The pipeline already fans out an
``enrich.dataset`` task per normalized row so the worker can drain it.
"""

from __future__ import annotations

from typing import Any

from datacrawlr.tasks.celery_app import app
from datacrawlr.utils.logger import get_logger

log = get_logger(__name__)


@app.task(name="enrich.dataset")  # type: ignore[untyped-decorator]
def enrich_dataset_task(dataset_id: str) -> dict[str, Any]:
    """Placeholder enrichment task.

    Phase 6 turns this into a real pipeline (modality classifier,
    embeddings, AI summary, license intelligence). For now we just
    acknowledge the work so the queue drains.
    """
    log.info("enrich_dataset_stub", dataset_id=dataset_id)
    return {"status": "noop", "dataset_id": dataset_id}


__all__ = ["app", "enrich_dataset_task"]
