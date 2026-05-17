"""Curator-authored collections endpoints.

    GET /v1/collections/             — every collection (list view)
    GET /v1/collections/{slug}       — one hydrated collection
    GET /v1/curators/{slug}/collections — every collection by one curator
                                          (with optional exclusion)

Hydration is per-request: each collection's dataset list is fetched
fresh from the ordered join. No caching here — the marketing pages
re-fetch infrequently and we'd rather see edits land immediately than
chase 60-second TTLs.
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession

from datacrawlr.api.schemas.collection import CollectionResponse, CuratorResponse
from datacrawlr.api.schemas.dataset import DatasetResponse
from datacrawlr.db.repositories.collection import (
    CollectionRepository,
    CuratorRepository,
)
from datacrawlr.db.session import get_session
from datacrawlr.models.orm import CollectionRow, CuratorRow, DatasetRow

router = APIRouter(prefix="/collections", tags=["collections"])
curators_router = APIRouter(prefix="/curators", tags=["curators"])


# --------------------------------------------------------------------------
# /collections
# --------------------------------------------------------------------------


@router.get(
    "/",
    response_model=list[CollectionResponse],
    response_model_by_alias=True,
)
async def list_collections(
    limit: int = Query(50, ge=1, le=200),
    session: AsyncSession = Depends(get_session),
) -> list[CollectionResponse]:
    repo = CollectionRepository()
    collections = await repo.list_all(session, limit=limit)
    return [await _hydrate(session, repo, c) for c in collections]


@router.get(
    "/{slug}",
    response_model=CollectionResponse,
    response_model_by_alias=True,
)
async def get_collection(
    slug: str,
    session: AsyncSession = Depends(get_session),
) -> CollectionResponse:
    repo = CollectionRepository()
    collection = await repo.get_by_slug(session, slug)
    if collection is None:
        raise HTTPException(status_code=404, detail="Collection not found")
    return await _hydrate(session, repo, collection)


# --------------------------------------------------------------------------
# /curators
# --------------------------------------------------------------------------


@curators_router.get(
    "/",
    response_model=list[CuratorResponse],
    response_model_by_alias=True,
)
async def list_curators(
    session: AsyncSession = Depends(get_session),
) -> list[CuratorResponse]:
    from sqlalchemy import select

    stmt = select(CuratorRow).order_by(CuratorRow.name.asc())
    rows = list((await session.execute(stmt)).scalars().all())
    return [_curator_to_response(c) for c in rows]


@curators_router.get(
    "/{curator_ref}",
    response_model=CuratorResponse,
    response_model_by_alias=True,
)
async def get_curator(
    curator_ref: str,
    session: AsyncSession = Depends(get_session),
) -> CuratorResponse:
    curator = await _resolve_curator(session, curator_ref)
    if curator is None:
        raise HTTPException(status_code=404, detail="Curator not found")
    return _curator_to_response(curator)


@curators_router.get(
    "/{curator_ref}/collections",
    response_model=list[CollectionResponse],
    response_model_by_alias=True,
)
async def list_curator_collections(
    curator_ref: str,
    exclude_slug: str | None = Query(None, alias="excludeSlug"),
    limit: int = Query(50, ge=1, le=200),
    session: AsyncSession = Depends(get_session),
) -> list[CollectionResponse]:
    curator = await _resolve_curator(session, curator_ref)
    if curator is None:
        raise HTTPException(status_code=404, detail="Curator not found")
    repo = CollectionRepository()
    collections = await repo.list_by_curator(
        session,
        curator.id,
        exclude_slug=exclude_slug,
        limit=limit,
    )
    return [await _hydrate(session, repo, c) for c in collections]


async def _resolve_curator(
    session: AsyncSession, reference: str
) -> CuratorRow | None:
    """Look up a curator by slug, or by UUID id when ``reference`` parses
    as one. Lets the same path work for the frontend's opaque ``id``
    (currently the UUID) and human-readable slugs in scripts/curls."""
    try:
        as_uuid = uuid.UUID(reference)
    except ValueError:
        as_uuid = None
    if as_uuid is not None:
        by_id = await session.get(CuratorRow, as_uuid)
        if by_id is not None:
            return by_id
    return await CuratorRepository().get_by_slug(session, reference)


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------


def _curator_to_response(row: CuratorRow) -> CuratorResponse:
    return CuratorResponse(
        id=str(row.id),
        slug=row.slug,
        name=row.name,
        bio=row.bio or "",
        avatar=row.avatar_url,
    )


async def _hydrate(
    session: AsyncSession,
    repo: CollectionRepository,
    collection: CollectionRow,
) -> CollectionResponse:
    curator = await repo.curator_for(session, collection.curator_id)
    datasets = await repo.datasets_for(session, collection.id)
    return CollectionResponse(
        id=str(collection.id),
        slug=collection.slug,
        title=collection.title,
        description=collection.description,
        tag=collection.tag or "",
        note=collection.note or "",
        curator=_curator_to_response(curator) if curator else _empty_curator(collection.curator_id),
        dataset_slugs=[d.slug for d in datasets],
        datasets=[DatasetResponse.from_row(d) for d in datasets],
        created_at=collection.created_at,
        updated_at=collection.updated_at,
    )


def _empty_curator(curator_id: uuid.UUID) -> CuratorResponse:
    """Defensive fallback if the curator row was deleted out from under
    the collection (FK is CASCADE, so this shouldn't happen in practice,
    but the contract still requires a curator object)."""
    return CuratorResponse(
        id=str(curator_id),
        slug="unknown",
        name="Unknown curator",
        bio="",
    )


# Make DatasetRow's slug actually a column lookup the type checker
# tolerates; the helper above hydrates against the repo-provided rows.
_ = DatasetRow  # keep import for clarity if helpers are extracted later


__all__ = ["curators_router", "router"]
