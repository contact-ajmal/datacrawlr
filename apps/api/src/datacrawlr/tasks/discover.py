"""Discovery-layer Celery tasks.

Wraps the foreground :class:`CitationGraph` walker so beat can fire it on
schedule. The task signature mirrors the Phase 10.2 spec:

    discover.expand_citation_graph(seed_dataset_id=None, depth=1)

Beat fires it on Sundays at 02:00 UTC against the global frontier;
operators can also call it ad-hoc from the CLI (``datacrawlr discover``)
against a specific seed.
"""

from __future__ import annotations

import asyncio
import uuid
from dataclasses import asdict
from typing import Any

from datacrawlr.discovery.citation_graph import CitationGraph
from datacrawlr.tasks._lifecycle import task_lifecycle
from datacrawlr.tasks.celery_app import app
from datacrawlr.utils.logger import get_logger

log = get_logger(__name__)


@app.task(name="discover.expand_citation_graph")  # type: ignore[untyped-decorator]
def expand_citation_graph_task(
    seed_dataset_id: str | None = None,
    depth: int = 1,
    max_expansions: int = 200,
) -> dict[str, Any]:
    """Sync Celery entry. See module docstring."""
    return asyncio.run(_expand_async(seed_dataset_id, depth, max_expansions))


async def _expand_async(
    seed_dataset_id: str | None,
    depth: int,
    max_expansions: int,
) -> dict[str, Any]:
    async with task_lifecycle():
        seed_uuid = uuid.UUID(seed_dataset_id) if seed_dataset_id else None
        walker = CitationGraph(max_expansions=max_expansions)
        result = await walker.expand(seed_dataset_id=seed_uuid, depth=depth)
        log.info(
            "citation_graph_run_done",
            seed_dataset_id=seed_dataset_id,
            depth=depth,
            **asdict(result),
        )
        return {"status": "ok", **asdict(result)}


__all__ = ["expand_citation_graph_task"]
