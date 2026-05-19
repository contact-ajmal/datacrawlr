"""Sources and per-source health endpoints.

The list endpoint is a thin projection over :class:`SourceRow`. The
health endpoint groups across all sources sharing a platform (an
operator can configure two HuggingFace endpoints, for instance) and
returns the freshest signal of the bunch.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import UTC, datetime, timedelta
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from datacrawlr.api.deps.cache import (
    cache_get_json,
    cache_key,
    cache_set_json,
)
from datacrawlr.api.schemas.source import (
    SourceHealthResponse,
    SourceResponse,
    SourceSummaryResponse,
)
from datacrawlr.db.session import get_session
from datacrawlr.models.enums import AccessType, SourcePlatform
from datacrawlr.models.orm import DatasetRow, SourceRow

router = APIRouter(prefix="/sources", tags=["sources"])


_SUMMARY_TTL_SECONDS = 300  # 5 minutes; sample slugs change slowly
_SAMPLE_SLUG_COUNT = 5


# Human-readable label per platform. Falls back to the SourceRow.name
# only when the platform isn't in this map (a non-default deployment
# could in principle add new ones).
SOURCE_LABELS: dict[SourcePlatform, str] = {
    SourcePlatform.HUGGINGFACE: "HuggingFace Datasets",
    SourcePlatform.OPENML: "OpenML",
    SourcePlatform.ZENODO: "Zenodo",
    SourcePlatform.KAGGLE: "Kaggle",
    SourcePlatform.CKAN: "CKAN Portals",
    SourcePlatform.FIGSHARE: "Figshare",
    SourcePlatform.DATAVERSE: "Harvard Dataverse",
    SourcePlatform.GITHUB: "GitHub",
    SourcePlatform.SCHEMA_ORG: "schema.org Discovery",
    SourcePlatform.ARXIV: "arXiv",
}

# Hand-written one-liners per source. These ship in the API rather
# than the frontend so external consumers (mobile, embeds) get the
# same copy. Tone matches the platform-comparison card on /sources.
SOURCE_DESCRIPTIONS: dict[SourcePlatform, str] = {
    SourcePlatform.HUGGINGFACE: (
        "The largest open hub for ML datasets — fine-tuning corpora, "
        "benchmarks, and community uploads."
    ),
    SourcePlatform.OPENML: (
        "A research-grade catalog of tabular ML datasets with rich "
        "schema metadata and benchmarking tasks."
    ),
    SourcePlatform.ZENODO: (
        "CERN-operated open research repository — peer-reviewed "
        "datasets with DOIs across scientific domains."
    ),
    SourcePlatform.KAGGLE: (
        "Competition datasets, community contributions, and corporate "
        "releases curated by Kaggle."
    ),
    SourcePlatform.CKAN: (
        "Government and institutional open data portals (data.gov, EU "
        "Open Data, and hundreds more)."
    ),
    SourcePlatform.FIGSHARE: (
        "Academic dataset hosting with strong life-sciences coverage."
    ),
    SourcePlatform.DATAVERSE: (
        "Harvard's open research data network used by hundreds of "
        "universities."
    ),
    SourcePlatform.GITHUB: (
        "Datasets discovered via repository topics and README signals."
    ),
    SourcePlatform.SCHEMA_ORG: (
        "Long-tail datasets discovered via schema.org Dataset markup "
        "across the open web."
    ),
}


# A source counts as ``stale`` if its last successful run is older than
# its configured cadence * this factor. Keeps "fresh-ish" cadence drift
# from triggering health alerts on the dashboard.
_STALE_MULTIPLIER = 2


@router.get(
    "/",
    response_model=list[SourceResponse],
    response_model_by_alias=True,
)
async def list_sources(
    session: AsyncSession = Depends(get_session),
) -> list[SourceResponse]:
    """All registered sources with their freshest run stats."""
    stmt = select(SourceRow).order_by(SourceRow.name.asc())
    rows = list((await session.execute(stmt)).scalars().all())
    return [_to_response(row) for row in rows]


@router.get(
    "/summary",
    response_model=list[SourceSummaryResponse],
    response_model_by_alias=True,
)
async def sources_summary(
    session: AsyncSession = Depends(get_session),
) -> list[SourceSummaryResponse]:
    """Per-source dashboard rollup.

    Returns one row per configured :class:`SourcePlatform`: the
    hand-written description, the live dataset count, the
    ``last_run_at`` timestamp, the platform status, and a handful
    of high-popularity dataset slugs the UI can render as chip-links.

    Cached for 5 minutes — the sample slugs are derived from a
    Postgres ``popularity_score`` index which changes only when
    crawls roll through.
    """
    key = cache_key("sources", "summary")
    cached = await cache_get_json(key)
    if cached is not None:
        return [SourceSummaryResponse.model_validate(row) for row in cached]

    # One query per data point keeps the SQL boring:
    #   1. SourceRow rows for status + last_run_at (aggregate per platform)
    #   2. DatasetRow GROUP BY for the live count
    #   3. DatasetRow filtered + ORDER BY popularity_score per platform
    #      for the sample slugs (one tiny query per active platform)
    source_rows = list(
        (await session.execute(select(SourceRow))).scalars().all()
    )
    rows_by_platform: dict[SourcePlatform, list[SourceRow]] = {}
    for row in source_rows:
        rows_by_platform.setdefault(row.platform, []).append(row)

    count_stmt = (
        select(DatasetRow.source_platform, func.count())
        .where(DatasetRow.access_type == AccessType.PUBLIC)
        .group_by(DatasetRow.source_platform)
    )
    count_rows = (await session.execute(count_stmt)).all()
    counts: dict[SourcePlatform, int] = {}
    for platform, count in count_rows:
        try:
            platform_enum = (
                platform if isinstance(platform, SourcePlatform)
                else SourcePlatform(platform)
            )
        except ValueError:
            continue
        counts[platform_enum] = int(count)

    payload: list[SourceSummaryResponse] = []
    for platform in SOURCE_DESCRIPTIONS:
        sources = rows_by_platform.get(platform, [])
        if not sources and counts.get(platform, 0) == 0:
            # Platform has no configured sources AND no datasets — skip
            # entirely rather than render an empty card.
            continue

        sample_slugs = await _sample_dataset_slugs(session, platform)
        payload.append(
            SourceSummaryResponse(
                platform=platform.value,
                name=SOURCE_LABELS.get(platform, platform.value.title()),
                description=SOURCE_DESCRIPTIONS[platform],
                total_datasets=counts.get(platform, 0),
                last_run_at=_max_datetime(s.last_run_at for s in sources),
                status=_worst_status(s.status for s in sources),
                sample_dataset_slugs=sample_slugs,
            )
        )

    await cache_set_json(
        key,
        [row.model_dump(by_alias=True) for row in payload],
        ttl_seconds=_SUMMARY_TTL_SECONDS,
    )
    return payload


@router.get(
    "/{platform}/health",
    response_model=SourceHealthResponse,
    response_model_by_alias=True,
)
async def source_health(
    platform: str,
    session: AsyncSession = Depends(get_session),
) -> SourceHealthResponse:
    """Aggregate health for every configured source on ``platform``."""
    try:
        platform_enum = SourcePlatform(platform)
    except ValueError as exc:
        raise HTTPException(
            status_code=404,
            detail=f"Unknown source platform: {platform!r}",
        ) from exc

    stmt = select(SourceRow).where(SourceRow.platform == platform_enum)
    rows = list((await session.execute(stmt)).scalars().all())
    if not rows:
        raise HTTPException(
            status_code=404,
            detail=f"No sources configured for platform {platform!r}",
        )

    last_success = _max_datetime(r.last_success_at for r in rows)
    last_run = _max_datetime(r.last_run_at for r in rows)
    total_datasets = sum(int(r.total_datasets or 0) for r in rows)
    cadence = max(int(r.refresh_cadence_seconds or 86_400) for r in rows)

    status, detail = _classify_health(rows, last_success=last_success, cadence=cadence)

    return SourceHealthResponse(
        platform=platform,
        status=status,
        last_success_at=last_success,
        last_run_at=last_run,
        total_datasets=total_datasets,
        detail=detail,
    )


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------


def _to_response(row: SourceRow) -> SourceResponse:
    platform = row.platform.value if hasattr(row.platform, "value") else str(row.platform)
    return SourceResponse(
        name=row.name,
        platform=platform,
        base_url=row.base_url,
        status=row.status,
        total_datasets=int(row.total_datasets or 0),
        last_run_at=row.last_run_at,
        last_success_at=row.last_success_at,
        refresh_cadence_seconds=int(row.refresh_cadence_seconds or 86_400),
    )


def _max_datetime(values: Iterable[datetime | None]) -> datetime | None:
    """Largest non-None datetime in an iterable, or None when all are None."""
    seen = [v for v in values if isinstance(v, datetime)]
    return max(seen) if seen else None


# Status precedence — the worst status across multiple SourceRows on
# the same platform wins. ``unknown`` is the bottom because a platform
# with no configured sources is reported as a missing card upstream.
_STATUS_RANK = {
    "failing": 4,
    "degraded": 3,
    "paused": 2,
    "active": 1,
    "unknown": 0,
}


def _worst_status(values: Iterable[str | None]) -> str:
    """Pick the most-severe status among a platform's sources."""
    worst = "unknown"
    worst_rank = -1
    for v in values:
        norm = (v or "").lower()
        rank = _STATUS_RANK.get(norm, 0)
        if rank > worst_rank:
            worst, worst_rank = norm or "unknown", rank
    return worst


async def _sample_dataset_slugs(
    session: AsyncSession,
    platform: SourcePlatform,
) -> list[str]:
    """Top-N most-popular slugs for a platform.

    One small query per platform keeps the SQL trivial; we call it
    inside a loop of 9 platforms which is well within budget.
    """
    stmt = (
        select(DatasetRow.slug)
        .where(
            DatasetRow.source_platform == platform,
            DatasetRow.access_type == AccessType.PUBLIC,
        )
        .order_by(DatasetRow.popularity_score.desc().nullslast())
        .limit(_SAMPLE_SLUG_COUNT)
    )
    rows = (await session.execute(stmt)).scalars().all()
    return [str(slug) for slug in rows]


def _classify_health(
    rows: list[SourceRow],
    *,
    last_success: datetime | None,
    cadence: int,
) -> tuple[Literal["ok", "stale", "failing", "unknown"], str | None]:
    """Decide the health label for one platform."""
    statuses = {(r.status or "").lower() for r in rows}
    if statuses & {"failing", "error", "disabled"}:
        return "failing", "One or more sources are not active."
    if last_success is None:
        return "unknown", "No successful crawl on record."

    age = datetime.now(UTC) - last_success
    if age > timedelta(seconds=cadence * _STALE_MULTIPLIER):
        return "stale", f"Last success {int(age.total_seconds() // 3600)}h ago."
    return "ok", None


__all__ = ["router"]
