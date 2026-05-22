"""Public Model index endpoints — the surface the frontend reads.

Six routes:

    GET /v1/models/                     list + filters
    GET /v1/models/leaderboard          per-benchmark ranking
    GET /v1/models/compare              N-up compare view
    GET /v1/models/{slug}               canonical detail
    GET /v1/models/{slug}/related       pgvector neighbours
    GET /v1/models/{slug}/training-datasets    forward lineage

The list endpoint accepts every filter the frontend ships
(``ModelFilters``). Sort defaults to popularity desc — same as the
dataset surface — and can be flipped to ``params`` / ``composite`` /
``released`` via the ``sort`` query param.
"""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from datacrawlr.api.schemas.model import (
    LeaderboardEntryResponse,
    LeaderboardResponse,
    ModelListResponse,
    ModelResponse,
)
from datacrawlr.db.repositories.model import (
    BenchmarkScoreRepository,
    ModelRepository,
)
from datacrawlr.db.session import get_session
from datacrawlr.models.enums import (
    BenchmarkName,
    LicenseType,
    ModelAccessType,
    ModelRelationKind,
    ModelSourcePlatform,
)
from datacrawlr.models.orm import (
    BenchmarkScoreRow,
    DatasetRow,
    ModelDatasetLink,
    ModelRow,
)
from datacrawlr.utils.logger import get_logger

log = get_logger(__name__)


router = APIRouter(prefix="/models", tags=["models"])


# --------------------------------------------------------------------------
# /v1/models/  — list with filters
# --------------------------------------------------------------------------


_MAX_LIMIT = 100


@router.get(
    "/",
    response_model=ModelListResponse,
    response_model_by_alias=True,
)
async def list_models(
    access_type: list[str] | None = Query(None, alias="accessType"),
    organization: list[str] | None = Query(None),
    source_platform: list[str] | None = Query(None, alias="sourcePlatform"),
    license_type: list[str] | None = Query(None, alias="licenseType"),
    modality: list[str] | None = Query(None),
    min_parameters: int | None = Query(None, alias="minParameters", ge=0),
    max_parameters: int | None = Query(None, alias="maxParameters", ge=0),
    commercial_use_only: bool = Query(False, alias="commercialUseOnly"),
    free_tier_only: bool = Query(False, alias="freeTierOnly"),
    min_composite_score: float | None = Query(
        None, alias="minCompositeScore", ge=0.0, le=100.0
    ),
    search: str | None = Query(None, min_length=1, max_length=200),
    sort: str = Query("popularity"),
    limit: int = Query(25, ge=1, le=_MAX_LIMIT),
    offset: int = Query(0, ge=0),
    session: AsyncSession = Depends(get_session),
) -> ModelListResponse:
    """List models matching the supplied filters."""
    filters: dict[str, Any] = {}
    if access_type:
        filters["access_type"] = access_type
    if organization:
        filters["organization"] = organization
    if source_platform:
        # Translate to enum so the ``in_`` comparison hits the
        # postgres ENUM column cleanly.
        translated: list[str] = []
        for value in source_platform:
            try:
                translated.append(ModelSourcePlatform(value).value)
            except ValueError:
                continue
        if translated:
            filters["source_platform"] = translated
    if license_type:
        translated_license: list[str] = []
        for value in license_type:
            try:
                translated_license.append(LicenseType(value).value)
            except ValueError:
                continue
        if translated_license:
            filters["license_type"] = translated_license
    if modality:
        filters["modality_input"] = modality
    if min_parameters is not None:
        filters["min_params"] = min_parameters
    if max_parameters is not None:
        filters["max_params"] = max_parameters
    if min_composite_score is not None:
        filters["min_composite_score"] = min_composite_score
    if search:
        filters["search"] = search
    if free_tier_only:
        filters["free_tier_only"] = True
    if commercial_use_only:
        filters["commercial_use_only"] = True

    repo = ModelRepository()
    rows, total = await _list_with_filters(
        repo, session, filters, sort=sort, limit=limit, offset=offset
    )
    return ModelListResponse(
        items=[ModelResponse.from_row(r) for r in rows],
        total=total,
    )


# --------------------------------------------------------------------------
# /v1/models/leaderboard
# --------------------------------------------------------------------------


@router.get(
    "/leaderboard",
    response_model=LeaderboardResponse,
    response_model_by_alias=True,
)
async def leaderboard(
    benchmark: str = Query(..., min_length=1),
    limit: int = Query(25, ge=1, le=_MAX_LIMIT),
    access_type: list[str] | None = Query(None, alias="accessType"),
    session: AsyncSession = Depends(get_session),
) -> LeaderboardResponse:
    """Rank models by one benchmark, top-N descending."""
    try:
        bench_enum = BenchmarkName(benchmark)
    except ValueError as exc:
        raise HTTPException(
            status_code=422, detail=f"unknown benchmark {benchmark!r}"
        ) from exc

    repo = BenchmarkScoreRepository()
    rows = await repo.leaderboard(session, bench_enum, limit=limit * 2)
    # ``leaderboard`` returns (model, score) — apply post-filter for
    # access type here so the SQL stays simple.
    access_set: set[str] | None = None
    if access_type:
        access_set = set()
        for value in access_type:
            try:
                access_set.add(ModelAccessType(value).value)
            except ValueError:
                continue

    items: list[LeaderboardEntryResponse] = []
    rank = 0
    for model_row, score_row in rows:
        if access_set is not None and (
            (
                model_row.model_access.value
                if hasattr(model_row.model_access, "value")
                else str(model_row.model_access)
            )
            not in access_set
        ):
            continue
        rank += 1
        items.append(
            LeaderboardEntryResponse(
                rank=rank,
                model=ModelResponse.from_row(model_row),
                score=float(score_row.score),
                score_format=score_row.score_format or "percent",
            )
        )
        if rank >= limit:
            break

    return LeaderboardResponse(items=items)


# --------------------------------------------------------------------------
# /v1/models/compare
# --------------------------------------------------------------------------


@router.get(
    "/compare",
    response_model=ModelListResponse,
    response_model_by_alias=True,
)
async def compare(
    slug: list[str] = Query(..., min_length=1),
    session: AsyncSession = Depends(get_session),
) -> ModelListResponse:
    """Return one ModelResponse per slug — in the same order requested.

    The frontend's compare view lays out 2-4 models side by side; the
    return order matters because the columns line up to the request.
    Unknown slugs are silently dropped rather than 404'd.
    """
    if not slug:
        return ModelListResponse(items=[], total=0)

    stmt = select(ModelRow).where(ModelRow.slug.in_(slug))
    rows = list((await session.execute(stmt)).scalars().all())
    by_slug = {row.slug: row for row in rows}

    score_rows_by_model = await _benchmark_rows_for(
        session, [row.id for row in rows]
    )

    ordered: list[ModelResponse] = []
    for s in slug:
        row = by_slug.get(s)
        if row is None:
            continue
        ordered.append(
            ModelResponse.from_row(
                row, benchmark_rows=score_rows_by_model.get(row.id, [])
            )
        )
    return ModelListResponse(items=ordered, total=len(ordered))


# --------------------------------------------------------------------------
# /v1/models/{slug}
# --------------------------------------------------------------------------


@router.get(
    "/{slug}",
    response_model=ModelResponse,
    response_model_by_alias=True,
)
async def get_model(
    slug: str,
    session: AsyncSession = Depends(get_session),
) -> ModelResponse:
    """Canonical model detail. Includes every benchmark score on file."""
    row = await ModelRepository().get_by_slug(session, slug)
    if row is None:
        raise HTTPException(status_code=404, detail=f"model {slug!r} not found")
    bench_repo = BenchmarkScoreRepository()
    benchmark_rows = await bench_repo.list_for_model(session, row.id)
    return ModelResponse.from_row(row, benchmark_rows=benchmark_rows)


# --------------------------------------------------------------------------
# /v1/models/{slug}/related
# --------------------------------------------------------------------------


@router.get(
    "/{slug}/related",
    response_model=ModelListResponse,
    response_model_by_alias=True,
)
async def related(
    slug: str,
    limit: int = Query(6, ge=1, le=50),
    session: AsyncSession = Depends(get_session),
) -> ModelListResponse:
    """pgvector cosine-similarity neighbours for one model."""
    repo = ModelRepository()
    anchor = await repo.get_by_slug(session, slug)
    if anchor is None:
        raise HTTPException(status_code=404, detail=f"model {slug!r} not found")
    neighbours = await repo.get_related(session, anchor.id, limit=limit)
    return ModelListResponse(
        items=[ModelResponse.from_row(r) for r in neighbours],
        total=len(neighbours),
    )


# --------------------------------------------------------------------------
# /v1/models/{slug}/training-datasets
# --------------------------------------------------------------------------


@router.get(
    "/{slug}/training-datasets",
    response_model=dict[str, Any],
)
async def training_datasets(
    slug: str,
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Forward lineage — datasets this model was trained / fine-tuned on.

    Wire shape mirrors the dataset list endpoint
    (``{items: DatasetResponse[]}``) so the existing DatasetCard
    component on the frontend renders without changes.
    """
    from datacrawlr.api.schemas.dataset import DatasetResponse

    repo = ModelRepository()
    model = await repo.get_by_slug(session, slug)
    if model is None:
        raise HTTPException(status_code=404, detail=f"model {slug!r} not found")
    pairs = await repo.get_datasets_for_model(session, model.id)
    return {
        "items": [
            DatasetResponse.from_row(dataset).model_dump(
                mode="json", by_alias=True
            )
            for dataset, _link in pairs
        ]
    }


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------


async def _list_with_filters(
    repo: ModelRepository,
    session: AsyncSession,
    filters: dict[str, Any],
    *,
    sort: str,
    limit: int,
    offset: int,
) -> tuple[list[ModelRow], int]:
    """Augment the repo's list() with the public-only filter knobs.

    ``ModelRepository.list`` handles the structural filters (access
    type, organization, params bucket, modality, has_benchmark).
    Public fields not in that surface — search, source_platform,
    license_type, free_tier_only, commercial_use_only,
    min_composite_score — are layered on top with a thin subquery.
    """
    from sqlalchemy import func

    stmt = select(ModelRow)

    if (access := filters.get("access_type")):
        stmt = stmt.where(ModelRow.model_access.in_(access))
    if (org := filters.get("organization")):
        stmt = stmt.where(ModelRow.organization.in_(org))
    if (platform := filters.get("source_platform")):
        stmt = stmt.where(ModelRow.source_platform.in_(platform))
    if (license_types := filters.get("license_type")):
        stmt = stmt.where(ModelRow.license_type.in_(license_types))
    if (mi := filters.get("modality_input")):
        stmt = stmt.where(ModelRow.modalities_input.op("&&")(mi))
    if (lo := filters.get("min_params")) is not None:
        stmt = stmt.where(ModelRow.parameters >= int(lo))
    if (hi := filters.get("max_params")) is not None:
        stmt = stmt.where(ModelRow.parameters <= int(hi))
    if (min_comp := filters.get("min_composite_score")) is not None:
        stmt = stmt.where(ModelRow.composite_score >= float(min_comp))
    if filters.get("free_tier_only"):
        stmt = stmt.where(ModelRow.free_tier_available.is_(True))
    if filters.get("commercial_use_only"):
        # ``license_intelligence.commercial_use`` is a JSONB bool —
        # @> filter beats a function expression for index-friendliness.
        stmt = stmt.where(
            ModelRow.license_intelligence.op("@>")(
                {"commercial_use": True}
            )
        )
    if (term := filters.get("search")):
        pattern = f"%{term}%"
        stmt = stmt.where(
            or_(
                ModelRow.name.ilike(pattern),
                ModelRow.description.ilike(pattern),
                ModelRow.organization.ilike(pattern),
            )
        )

    count_stmt = select(func.count()).select_from(stmt.subquery())
    total = int((await session.execute(count_stmt)).scalar_one())

    order_clauses = _order_clauses(sort)
    stmt = stmt.order_by(*order_clauses).limit(limit).offset(offset)
    rows = list((await session.execute(stmt)).scalars().all())
    return rows, total


def _order_clauses(sort: str):
    if sort == "params":
        return (ModelRow.parameters.desc().nulls_last(),)
    if sort == "composite":
        return (
            ModelRow.composite_score.desc().nulls_last(),
            ModelRow.parameters.asc().nulls_last(),
        )
    if sort == "released":
        return (ModelRow.released_at.desc().nulls_last(),)
    if sort == "rank":
        return (ModelRow.composite_rank.asc().nulls_last(),)
    return (
        ModelRow.popularity_score.desc(),
        ModelRow.downloads_count.desc().nulls_last(),
    )


async def _benchmark_rows_for(
    session: AsyncSession,
    model_ids: list[uuid.UUID],
) -> dict[uuid.UUID, list[BenchmarkScoreRow]]:
    if not model_ids:
        return {}
    stmt = select(BenchmarkScoreRow).where(
        BenchmarkScoreRow.model_id.in_(model_ids)
    )
    rows = list((await session.execute(stmt)).scalars().all())
    out: dict[uuid.UUID, list[BenchmarkScoreRow]] = {}
    for row in rows:
        out.setdefault(row.model_id, []).append(row)
    return out


# Keep the unused linkage imports tied to the module so a future
# extension that exposes per-relation breakdowns doesn't have to
# rewrite the import block. (Suppressed via __all__-style binding.)
_KEEP_BINDINGS = (
    ModelDatasetLink,
    ModelRelationKind,
    DatasetRow,
)


__all__ = ["router"]
