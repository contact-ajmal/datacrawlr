"""Dataset detail, related, and list endpoints.

The router stays thin: each endpoint loads from
:class:`~datacrawlr.db.repositories.dataset.DatasetRepository` and
projects rows through :class:`DatasetResponse.from_row`. The detail
endpoint reads a 60s Redis cache; misses recompute and re-store.
"""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from datacrawlr.api.deps.cache import (
    cache_get_json,
    cache_key,
    cache_set_json,
)
from datacrawlr.api.schemas.dataset import (
    DatasetListResponse,
    DatasetResponse,
)
from datacrawlr.db.repositories.dataset import DatasetRepository
from datacrawlr.db.session import get_session
from datacrawlr.models.orm import DatasetRow

router = APIRouter(prefix="/datasets", tags=["datasets"])


SortMode = Literal["popular", "newest", "trending"]


_DETAIL_TTL = 60


@router.get(
    "/{slug}",
    response_model=DatasetResponse,
    response_model_by_alias=True,
)
async def get_dataset(
    slug: str,
    session: AsyncSession = Depends(get_session),
) -> DatasetResponse:
    """One canonical dataset, addressed by its slug. 60s response cache."""
    key = cache_key("dataset", slug)
    cached = await cache_get_json(key)
    if cached is not None:
        return DatasetResponse.model_validate(cached)

    row = await DatasetRepository().get_by_slug(session, slug)
    if row is None:
        raise HTTPException(status_code=404, detail="Dataset not found")
    payload = DatasetResponse.from_row(row)
    await cache_set_json(key, payload.model_dump(by_alias=True), ttl_seconds=_DETAIL_TTL)
    return payload


@router.get(
    "/{slug}/related",
    response_model=DatasetListResponse,
    response_model_by_alias=True,
)
async def get_related(
    slug: str,
    limit: int = Query(10, ge=1, le=50),
    session: AsyncSession = Depends(get_session),
) -> DatasetListResponse:
    """Vector-similar neighbours via pgvector cosine distance."""
    repo = DatasetRepository()
    anchor = await repo.get_by_slug(session, slug)
    if anchor is None:
        raise HTTPException(status_code=404, detail="Dataset not found")
    rows = await repo.get_related(session, anchor.id, limit=limit)
    items = [DatasetResponse.from_row(row) for row in rows]
    return DatasetListResponse(items=items, total=len(items))


@router.get(
    "/",
    response_model=DatasetListResponse,
    response_model_by_alias=True,
)
async def list_datasets(
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
    sort: SortMode = "popular",
    session: AsyncSession = Depends(get_session),
) -> DatasetListResponse:
    """Browse the canonical store with one of three orderings.

    - ``popular`` — by popularity_score desc (default).
    - ``newest`` — by source-reported updated_at desc, NULLs last.
    - ``trending`` — uses the repo's trending window for parity with
      the search ``/trending`` rail.
    """
    if sort == "trending":
        rows = await DatasetRepository().trending(session, limit=limit + offset)
        rows = rows[offset : offset + limit]
        total = len(rows)
    else:
        order = (
            DatasetRow.updated_at.desc().nulls_last()
            if sort == "newest"
            else DatasetRow.popularity_score.desc()
        )
        stmt = select(DatasetRow).order_by(order).limit(limit).offset(offset)
        rows = list((await session.execute(stmt)).scalars().all())
        total = offset + len(rows)
    items = [DatasetResponse.from_row(row) for row in rows]
    return DatasetListResponse(items=items, total=total)


__all__ = ["router"]
