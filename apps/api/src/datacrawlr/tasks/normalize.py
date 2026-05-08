"""Normalize a raw connector payload and persist the canonical Dataset.

The orchestrator hands us a JSON-serialized ``RawDataset`` and the
``source_platform`` it came from. We:

    1. Validate the dict back into a ``RawDataset``.
    2. Dispatch to the registered adapter for that platform.
    3. Upsert the canonical Dataset via ``DatasetRepository.upsert_by_source``.
    4. Enqueue ``search.index_dataset`` so the new/updated row lands in
       OpenSearch on its own time.

If no adapter is registered yet (Phase 1-3 sources, or anything we
haven't taught the system about), we log + skip rather than fail the
upstream crawl.
"""

from __future__ import annotations

import asyncio
import uuid
from typing import Any

from datacrawlr.connectors.base import RawDataset
from datacrawlr.db.repositories.dataset import DatasetRepository
from datacrawlr.db.session import get_sessionmaker
from datacrawlr.normalization.adapters import dispatch
from datacrawlr.tasks._lifecycle import task_lifecycle
from datacrawlr.tasks.celery_app import app
from datacrawlr.utils.logger import get_logger

log = get_logger(__name__)


@app.task(name="normalize.dataset")  # type: ignore[untyped-decorator]
def normalize_dataset_task(raw_payload: dict[str, Any], source_platform: str) -> dict[str, Any]:
    """Normalize + upsert + queue index. Lazy-imports the index task to
    sidestep the index module's eager OpenSearch client construction."""
    return asyncio.run(_normalize_async(raw_payload, source_platform))


async def _normalize_async(
    raw_payload: dict[str, Any],
    source_platform: str,
) -> dict[str, Any]:
    async with task_lifecycle():
        return await _normalize_inner(raw_payload, source_platform)


async def _normalize_inner(
    raw_payload: dict[str, Any],
    source_platform: str,
) -> dict[str, Any]:
    raw = RawDataset.model_validate(raw_payload)
    canonical = dispatch(raw)
    if canonical is None:
        log.info(
            "normalize_skipped_no_adapter",
            source_platform=source_platform,
            source_native_id=raw.source_native_id,
        )
        return {
            "status": "skipped",
            "reason": "no adapter registered",
            "source_native_id": raw.source_native_id,
            "source_platform": source_platform,
        }

    sm = get_sessionmaker()
    repo = DatasetRepository()
    async with sm() as session:
        row, was_created = await repo.upsert_by_source(session, canonical)
        await session.commit()
        dataset_id = row.id

    # Enqueue indexing as a fire-and-forget task. Lazy-imported because
    # ``datacrawlr.tasks.index`` constructs an OpenSearch client at import
    # time when the worker module loads — keeping the indexer task module
    # cold until needed avoids hard-failing crawls when OS is briefly down.
    from datacrawlr.tasks.index import index_dataset_task

    index_dataset_task.delay(str(dataset_id))

    log.info(
        "normalize_done",
        source_platform=source_platform,
        source_native_id=raw.source_native_id,
        slug=canonical.slug,
        dataset_id=str(dataset_id),
        was_created=was_created,
    )
    return {
        "status": "created" if was_created else "updated",
        "slug": canonical.slug,
        "dataset_id": str(dataset_id),
        "source_native_id": raw.source_native_id,
        "source_platform": source_platform,
    }


# Imported but currently unused outside type hints — keep here so callers
# can reach the UUID type without re-importing.
__all__ = ["normalize_dataset_task", "uuid"]
