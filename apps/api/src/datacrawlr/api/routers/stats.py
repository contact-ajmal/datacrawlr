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

``/stats/domains`` adds the per-domain rollup the homepage 'Browse
by domain' grid renders. Domains are a frontend-friendly grouping on
top of the Modality enum — see :data:`DOMAIN_MAP` below.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from datacrawlr.api.deps.cache import (
    cache_get_json,
    cache_key,
    cache_set_json,
)
from datacrawlr.api.schemas.source import DomainStatResponse, PublicStatsResponse
from datacrawlr.db.repositories.dataset import DatasetRepository
from datacrawlr.db.repositories.relationship import RelationshipRepository
from datacrawlr.db.session import get_session
from datacrawlr.models.enums import AccessType, Modality
from datacrawlr.models.orm import DatasetRow

router = APIRouter(tags=["stats"])


_STATS_TTL_SECONDS = 60
_DOMAIN_TTL_SECONDS = 300  # 5 minutes; refreshes on the next crawl


# Static "domain" grouping shown on the homepage. Each domain rolls
# up one or more modalities so the frontend gets a curated 8-tile
# grid instead of the raw 9-value Modality enum. The icon strings
# refer to Lucide icon names the React side resolves at render time.
#
# Tuple shape: (slug, label, lucide-icon, modalities[])
_DOMAIN_MAP: tuple[tuple[str, str, str, tuple[Modality, ...]], ...] = (
    ("nlp", "NLP", "file-text", (Modality.TEXT,)),
    ("cv", "Computer Vision", "image", (Modality.IMAGE, Modality.VIDEO)),
    ("audio", "Audio & Speech", "audio-lines", (Modality.AUDIO,)),
    ("tabular", "Tabular", "table-2", (Modality.TABULAR,)),
    ("multimodal", "Multimodal", "layers", (Modality.MULTIMODAL,)),
    # RL doesn't map cleanly onto a single modality — most RL
    # datasets land in OTHER (gym envs, trajectories). Better than
    # an empty card, and clicking through to `/search?modality=other`
    # is still useful.
    ("rl", "Reinforcement Learning", "gamepad-2", (Modality.OTHER,)),
    ("time-series", "Time Series", "line-chart", (Modality.TIME_SERIES,)),
    ("graph", "Graph", "network", (Modality.GRAPH,)),
)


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


# --------------------------------------------------------------------------
# /stats/domains
# --------------------------------------------------------------------------


@router.get(
    "/stats/domains",
    response_model=list[DomainStatResponse],
    response_model_by_alias=True,
)
async def domain_stats(
    session: AsyncSession = Depends(get_session),
) -> list[DomainStatResponse]:
    """Per-domain dataset counts for the homepage 'Browse by domain' grid.

    Domains are derived from the Modality enum via :data:`_DOMAIN_MAP`
    so the frontend gets stable slugs / labels / icons regardless of
    how Modality evolves on the backend.
    """
    key = cache_key("stats", "domains")
    cached = await cache_get_json(key)
    if cached is not None:
        return [DomainStatResponse.model_validate(row) for row in cached]

    # One GROUP BY query covers every modality. The DOMAIN_MAP loop
    # below sums whichever modality buckets each domain claims.
    stmt = (
        select(DatasetRow.modality, func.count())
        .where(DatasetRow.access_type == AccessType.PUBLIC)
        .group_by(DatasetRow.modality)
    )
    rows = (await session.execute(stmt)).all()
    counts: dict[str, int] = {}
    for modality, count in rows:
        key_str = modality.value if hasattr(modality, "value") else str(modality)
        counts[key_str] = int(count)

    payload: list[DomainStatResponse] = []
    for slug, label, icon, modalities in _DOMAIN_MAP:
        modality_keys = [m.value for m in modalities]
        total = sum(counts.get(k, 0) for k in modality_keys)
        payload.append(
            DomainStatResponse(
                slug=slug,
                label=label,
                icon=icon,
                count=total,
                modalities=modality_keys,
            )
        )

    await cache_set_json(
        key,
        [row.model_dump(by_alias=True) for row in payload],
        ttl_seconds=_DOMAIN_TTL_SECONDS,
    )
    return payload


# --------------------------------------------------------------------------
# /stats/models
# --------------------------------------------------------------------------


@router.get(
    "/stats/models",
    response_model=None,
    response_model_by_alias=True,
)
async def model_stats(
    session: AsyncSession = Depends(get_session),
) -> Any:
    """Aggregate model-index counters for the homepage / overview tab.

    Cached 60 s in Redis like the rest of /stats — counts move at
    crawl cadence, the dashboard hits the endpoint frequently.
    """
    from datetime import datetime as _datetime
    from typing import Any as _Any

    from sqlalchemy import desc

    from datacrawlr.api.schemas.model import (
        ModelStatsResponse,
        TopBenchmarkStat,
    )
    from datacrawlr.models.orm import BenchmarkScoreRow, ModelRow

    key = cache_key("stats", "models")
    cached = await cache_get_json(key)
    if cached is not None:
        return ModelStatsResponse.model_validate(cached)

    total = (
        await session.execute(select(func.count()).select_from(ModelRow))
    ).scalar_one() or 0

    by_access_rows = (
        await session.execute(
            select(ModelRow.model_access, func.count()).group_by(
                ModelRow.model_access
            )
        )
    ).all()
    by_access = {
        (m.value if hasattr(m, "value") else str(m)): int(c)
        for m, c in by_access_rows
        if m is not None
    }

    # Top organizations — keep cardinality bounded; the frontend
    # renders a horizontal bar with a top-15 cap anyway.
    org_rows = (
        await session.execute(
            select(ModelRow.organization, func.count())
            .where(ModelRow.organization.is_not(None))
            .group_by(ModelRow.organization)
            .order_by(desc(func.count()))
            .limit(20)
        )
    ).all()
    by_org = {str(org): int(c) for org, c in org_rows}

    # Per-benchmark median + top — one SELECT, aggregations done
    # database-side so we don't pull every row into Python.
    bench_rows = (
        await session.execute(
            select(
                BenchmarkScoreRow.benchmark,
                func.max(BenchmarkScoreRow.score),
                func.percentile_cont(0.5).within_group(
                    BenchmarkScoreRow.score
                ),
            ).group_by(BenchmarkScoreRow.benchmark)
        )
    ).all()
    top_benchmarks = [
        TopBenchmarkStat(
            benchmark=(b.value if hasattr(b, "value") else str(b)),
            median_score=float(median or 0.0),
            top_score=float(top or 0.0),
        )
        for b, top, median in bench_rows
    ]

    last_updated: _datetime | None = (
        await session.execute(select(func.max(ModelRow.indexed_at)))
    ).scalar_one()

    payload: _Any = ModelStatsResponse(
        total_models=int(total),
        by_access_type=by_access,
        by_organization=by_org,
        top_benchmarks=top_benchmarks,
        last_updated_at=last_updated,
    )
    await cache_set_json(
        key,
        payload.model_dump(by_alias=True),
        ttl_seconds=_STATS_TTL_SECONDS,
    )
    return payload


__all__ = ["router"]
