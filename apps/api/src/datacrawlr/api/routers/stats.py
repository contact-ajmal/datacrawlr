"""Top-level platform counters served at GET /v1/stats.

Drives the marketing-style hero strip on the frontend ("147K datasets
indexed, 23 sources, 4.2M relations, last update 3min ago"). Numbers
come from three cheap aggregates:

    * ``datasets`` count    — :meth:`DatasetRepository.stats`
    * ``sources`` count     — same
    * ``relationships``     — :meth:`RelationshipRepository.total`
    * ``last_updated_at``   — max(``datasets.indexed_at``) via stats

Cached for 60 seconds in Redis so refreshes from the frontend don't
hammer the counters during landing-page bursts.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from datacrawlr.api.deps.cache import (
    cache_get_json,
    cache_key,
    cache_set_json,
)
from datacrawlr.api.schemas.source import PublicStatsResponse
from datacrawlr.db.repositories.dataset import DatasetRepository
from datacrawlr.db.repositories.relationship import RelationshipRepository
from datacrawlr.db.session import get_session

router = APIRouter(tags=["stats"])


_STATS_TTL_SECONDS = 60


@router.get(
    "/stats",
    response_model=PublicStatsResponse,
    response_model_by_alias=True,
)
async def public_stats(
    session: AsyncSession = Depends(get_session),
) -> PublicStatsResponse:
    """Counts the home page shows in the hero strip."""
    key = cache_key("stats", "public")
    cached = await cache_get_json(key)
    if cached is not None:
        return PublicStatsResponse.model_validate(cached)

    aggregates = await DatasetRepository().stats(session)
    relationships = await RelationshipRepository().total(session)
    payload = PublicStatsResponse(
        total_datasets=int(aggregates.get("total_datasets", 0)),
        total_sources=int(aggregates.get("total_sources", 0)),
        total_relationships=int(relationships),
        last_updated_at=aggregates.get("last_indexed_at"),
    )
    await cache_set_json(key, payload.model_dump(by_alias=True), ttl_seconds=_STATS_TTL_SECONDS)
    return payload


__all__ = ["router"]
