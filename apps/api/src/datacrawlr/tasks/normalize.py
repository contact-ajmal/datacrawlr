"""Normalize a raw connector payload into a canonical Dataset.

Phase 5 brings the real per-source adapters online. Until then this task
is a thin stub that:

    - validates the incoming dict back into a ``RawDataset``,
    - calls a stub adapter that returns ``None`` (no canonical Dataset
      can be produced without the real adapter),
    - logs the would-be normalization for traceability.

The orchestrator's contract is stable: ``crawl.run_source`` fans out one
``normalize.dataset`` task per ``RawDataset`` regardless of whether the
adapter is real yet, so flipping this on later requires no upstream
changes.
"""

from __future__ import annotations

import asyncio
from typing import Any

from datacrawlr.connectors.base import RawDataset
from datacrawlr.models.dataset import Dataset
from datacrawlr.tasks.celery_app import app
from datacrawlr.utils.logger import get_logger

log = get_logger(__name__)


@app.task(name="normalize.dataset")  # type: ignore[untyped-decorator]
def normalize_dataset_task(raw_payload: dict[str, Any], source_platform: str) -> dict[str, Any]:
    """Adapter stub — Phase 5 fills in real per-source adapters."""
    return asyncio.run(_normalize_async(raw_payload, source_platform))


async def _normalize_async(
    raw_payload: dict[str, Any],
    source_platform: str,
) -> dict[str, Any]:
    raw = RawDataset.model_validate(raw_payload)
    canonical = _stub_adapter(raw)
    if canonical is None:
        log.info(
            "normalize_skipped_no_adapter",
            source_platform=source_platform,
            source_native_id=raw.source_native_id,
        )
        return {
            "status": "skipped",
            "reason": "no adapter implemented yet",
            "source_native_id": raw.source_native_id,
            "source_platform": source_platform,
        }

    # Phase 5 wires this into DatasetRepository.upsert_by_source +
    # index task; today we just log the would-be canonical id.
    log.info(
        "normalize_done",
        source_platform=source_platform,
        source_native_id=raw.source_native_id,
        slug=canonical.slug,
    )
    return {
        "status": "normalized",
        "slug": canonical.slug,
        "source_native_id": raw.source_native_id,
        "source_platform": source_platform,
    }


def _stub_adapter(_: RawDataset) -> Dataset | None:
    """Phase 5 swaps this for a registry-driven dispatch to real adapters."""
    return None
