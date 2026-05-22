"""Search, trending, recent, and suggest endpoints.

The search endpoint translates the frontend's query params into a
:class:`~datacrawlr.api.schemas.search.SearchFilters`, builds an
OpenSearch body via :func:`build_search_query`, executes it, and
hydrates each hit from Postgres so the response matches the canonical
:class:`DatasetResponse` shape.

The trending and recent rails are direct Postgres reads with a 5min
Redis cache; suggest uses a single ``match_phrase_prefix`` against the
``name`` field for low-latency typeahead.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from datacrawlr.api.deps.cache import (
    cache_get_json,
    cache_key,
    cache_set_json,
)
from datacrawlr.api.schemas.dataset import (
    DatasetListResponse,
    DatasetResponse,
    SearchFacets,
    SearchResponse,
    SearchResultResponse,
)
from datacrawlr.api.schemas.search import SearchFilters, UpdatedWithin
from datacrawlr.api.schemas.source import DatasetSuggestionResponse
from datacrawlr.db.repositories.dataset import DatasetRepository
from datacrawlr.db.session import get_session
from datacrawlr.models.enums import LicenseType, Modality, SourcePlatform
from datacrawlr.models.orm import DatasetRow
from datacrawlr.observability.metrics import (
    search_latency_seconds,
    search_requests_total,
)
from datacrawlr.search.index_definition import INDEX_NAME
from datacrawlr.search.opensearch_client import get_opensearch_client
from datacrawlr.search.query_builder import build_search_query
from datacrawlr.utils.logger import get_logger

log = get_logger(__name__)

router = APIRouter(prefix="/search", tags=["search"])


_LIST_CACHE_TTL = 300  # 5 minutes for /trending + /recent
_SUGGEST_CACHE_TTL = 30  # Type-ahead is bursty; 30s keeps typing snappy
_SUGGEST_DESCRIPTION_MAX_CHARS = 120
_DEFAULT_PAGE_SIZE = 20
_MAX_PAGE_SIZE = 100


# --------------------------------------------------------------------------
# Optional OpenSearch dependency
# --------------------------------------------------------------------------


async def get_search_client() -> Any:
    """FastAPI dependency that returns the shared async OpenSearch client.

    Defined as a stand-alone dep (rather than imported into each handler)
    so tests can override it with a stub via ``app.dependency_overrides``.
    """
    return get_opensearch_client()


# --------------------------------------------------------------------------
# /search
# --------------------------------------------------------------------------


@router.get(
    "/",
    response_model=SearchResponse,
    response_model_by_alias=True,
)
async def search(
    q: str = Query("", description="Free-text query. Empty string = match_all."),
    modality: list[Modality] | None = Query(None),
    license_type: list[LicenseType] | None = Query(None),
    source: list[SourcePlatform] | None = Query(None),
    min_size: int | None = Query(None, ge=0, alias="minSize"),
    max_size: int | None = Query(None, ge=0, alias="maxSize"),
    min_quality: float = Query(0.0, ge=0.0, le=100.0, alias="minQuality"),
    updated_within: UpdatedWithin = Query(UpdatedWithin.ALL, alias="updatedWithin"),
    sort: str = Query("relevance"),
    page: int = Query(1, ge=1),
    page_size: int = Query(_DEFAULT_PAGE_SIZE, ge=1, le=_MAX_PAGE_SIZE, alias="pageSize"),
    session: AsyncSession = Depends(get_session),
    client: Any = Depends(get_search_client),
) -> SearchResponse:
    """Full-text + filter search backed by OpenSearch, hydrated from Postgres."""
    import time as _time

    search_requests_total.inc()
    _started = _time.perf_counter()

    filters = SearchFilters(
        modality=modality,
        license_type=license_type,
        source_platform=[s.value for s in source] if source else None,
        min_size_bytes=min_size,
        max_size_bytes=max_size,
        min_quality_score=min_quality if min_quality > 0 else None,
        updated_within=updated_within,
    )

    body = build_search_query(q, filters, sort=sort, page=page, page_size=page_size)
    response = await client.search(index=INDEX_NAME, body=body)

    hits = response.get("hits", {}).get("hits", [])
    total = _hits_total(response)
    max_score = _max_score(hits)

    slugs = [hit.get("_id") for hit in hits if hit.get("_id")]
    rows_by_slug = await _hydrate_rows(session, slugs)

    results: list[SearchResultResponse] = []
    for hit in hits:
        slug = hit.get("_id")
        row = rows_by_slug.get(slug)
        if row is None:
            continue
        base = DatasetResponse.from_row(row).model_dump()
        results.append(
            SearchResultResponse(
                **base,
                match_explanation=_explain(hit, q),
                match_score=_normalize_score(hit.get("_score"), max_score),
            )
        )

    facets = _facets_from_aggs(response.get("aggregations", {}))
    search_latency_seconds.observe(_time.perf_counter() - _started)
    return SearchResponse(results=results, total=total, facets=facets, query=q)


# --------------------------------------------------------------------------
# /search/trending  + /search/recent
# --------------------------------------------------------------------------


@router.get(
    "/trending",
    response_model=DatasetListResponse,
    response_model_by_alias=True,
)
async def trending(
    limit: int = Query(20, ge=1, le=100),
    session: AsyncSession = Depends(get_session),
) -> DatasetListResponse:
    key = cache_key("trending", limit)
    cached = await cache_get_json(key)
    if cached is not None:
        return DatasetListResponse.model_validate(cached)

    rows = await DatasetRepository().trending(session, limit=limit)
    payload = DatasetListResponse(
        items=[DatasetResponse.from_row(r) for r in rows],
        total=len(rows),
    )
    await cache_set_json(key, payload.model_dump(by_alias=True), ttl_seconds=_LIST_CACHE_TTL)
    return payload


@router.get(
    "/recent",
    response_model=DatasetListResponse,
    response_model_by_alias=True,
)
async def recently_updated(
    limit: int = Query(20, ge=1, le=100),
    session: AsyncSession = Depends(get_session),
) -> DatasetListResponse:
    key = cache_key("recent", limit)
    cached = await cache_get_json(key)
    if cached is not None:
        return DatasetListResponse.model_validate(cached)

    rows = await DatasetRepository().recently_updated(session, limit=limit)
    payload = DatasetListResponse(
        items=[DatasetResponse.from_row(r) for r in rows],
        total=len(rows),
    )
    await cache_set_json(key, payload.model_dump(by_alias=True), ttl_seconds=_LIST_CACHE_TTL)
    return payload


# --------------------------------------------------------------------------
# /search/suggest
# --------------------------------------------------------------------------


@router.get(
    "/suggest",
    response_model=list[DatasetSuggestionResponse],
    response_model_by_alias=True,
)
async def suggest(
    q: str = Query(..., min_length=2, max_length=120),
    limit: int = Query(8, ge=1, le=20),
    client: Any = Depends(get_search_client),
) -> list[DatasetSuggestionResponse]:
    """Type-ahead suggestion endpoint for the frontend search box.

    Returns a small list of `DatasetSuggestion` objects ranked by BM25
    on ``name^3``, ``description`` and the keyword field ``tags``,
    broken with ``popularity_score`` as the tie-breaker. The query
    type is ``phrase_prefix`` so partial words match as the user types
    ("imagenet-21" still matches "imagenet-21k").

    Cached in Redis for 30 seconds keyed on (lowercased q, limit) —
    live search will hammer this endpoint and per-keystroke
    OpenSearch round-trips are wasteful within the same burst.
    """
    cache_q = q.strip().lower()
    key = cache_key("suggest", cache_q, limit)
    cached = await cache_get_json(key)
    if cached is not None:
        return [DatasetSuggestionResponse.model_validate(row) for row in cached]

    body = _suggest_query(q, limit=limit)
    try:
        response = await client.search(index=INDEX_NAME, body=body)
    except Exception as exc:
        log.warning("suggest_search_failed", error=str(exc))
        return []

    suggestions: list[DatasetSuggestionResponse] = []
    seen_slugs: set[str] = set()
    for hit in response.get("hits", {}).get("hits", []):
        src = hit.get("_source") or {}
        slug = src.get("slug") or hit.get("_id")
        if not slug or slug in seen_slugs:
            continue
        seen_slugs.add(slug)
        suggestions.append(_hit_to_suggestion(src, slug=slug))

    await cache_set_json(
        key,
        [s.model_dump(by_alias=True) for s in suggestions],
        ttl_seconds=_SUGGEST_CACHE_TTL,
    )
    return suggestions


def _suggest_query(q: str, *, limit: int) -> dict[str, Any]:
    """Build the OpenSearch body for the suggest endpoint.

    Two ``should`` clauses run side by side:
      * ``phrase_prefix`` ``multi_match`` over the text fields
        (``name`` boosted x3, ``description``) — handles incomplete
        words and proper word-order matching.
      * ``prefix`` query on ``tags`` (keyword type; ``phrase_prefix``
        does nothing on a keyword field) — boosted x2 so a tag match
        ranks above a description-only match.
    """
    tag_value = q.strip().lower()
    return {
        "size": limit,
        "_source": [
            "slug",
            "name",
            "description",
            "modality",
            "source_platform",
            "popularity_score",
        ],
        "query": {
            "bool": {
                "should": [
                    {
                        "multi_match": {
                            "query": q,
                            "type": "phrase_prefix",
                            "fields": ["name^3", "description"],
                            "max_expansions": 50,
                        }
                    },
                    {"prefix": {"tags": {"value": tag_value, "boost": 2.0}}},
                ],
                "minimum_should_match": 1,
            }
        },
        # Tie-breaker on popularity keeps the typeahead stable when a
        # bunch of hits land at the same BM25 score (common for
        # short, popular query stems).
        "sort": ["_score", {"popularity_score": "desc"}],
    }


def _hit_to_suggestion(src: dict[str, Any], *, slug: str) -> DatasetSuggestionResponse:
    """Project an OpenSearch ``_source`` doc onto the lean response shape."""
    description = (src.get("description") or "").strip()
    if len(description) > _SUGGEST_DESCRIPTION_MAX_CHARS:
        # Hard cut at the limit minus a one-char ellipsis. We use the
        # ASCII "…" so the payload stays valid 1-byte JSON.
        description = description[: _SUGGEST_DESCRIPTION_MAX_CHARS - 1].rstrip() + "…"
    return DatasetSuggestionResponse(
        slug=slug,
        name=str(src.get("name") or slug),
        modality=str(src.get("modality") or Modality.OTHER.value),
        source_platform=str(src.get("source_platform") or SourcePlatform.OTHER.value),
        description=description,
        popularity_score=float(src.get("popularity_score") or 0.0),
    )


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------


def _hits_total(response: dict[str, Any]) -> int:
    """Extract the total hit count from an OpenSearch response."""
    total = response.get("hits", {}).get("total", 0)
    if isinstance(total, dict):
        return int(total.get("value", 0))
    return int(total)


def _max_score(hits: list[dict[str, Any]]) -> float:
    """Largest ``_score`` in the current page, used to normalize per-hit scores."""
    return max((float(h.get("_score") or 0.0) for h in hits), default=0.0)


def _normalize_score(score: Any, max_score: float) -> float:
    """Map BM25 ``_score`` to 0-100 using the page's top score as the ceiling.

    Page-relative normalization is rough but adequate for "show me a
    bar in the UI" — absolute BM25 numbers are unbounded and meaningless
    across different queries.
    """
    if not score or max_score <= 0:
        return 0.0
    return round(min(100.0, max(0.0, float(score) / max_score * 100.0)), 2)


def _explain(hit: dict[str, Any], query: str) -> str:
    """One-line human-readable reason for the hit.

    Prefers the OpenSearch ``highlight`` block when present (which already
    has the matched fragments). Falls back to listing the fields the hit
    contains when no highlight is available (e.g. ``match_all`` queries).
    """
    highlight = hit.get("highlight") or {}
    parts: list[str] = []
    for field in ("name", "description", "long_description"):
        if highlight.get(field):
            parts.append(f"matched {field}: {highlight[field][0]}")
    if parts:
        return "; ".join(parts)
    if not query.strip():
        return "browsing all datasets"
    return f"matches \"{query}\""


def _facets_from_aggs(aggs: dict[str, Any]) -> SearchFacets:
    """Turn OpenSearch terms-agg responses into ``{bucket: count}`` dicts."""

    def _terms(agg_name: str) -> dict[str, int]:
        buckets = aggs.get(agg_name, {}).get("buckets", []) or []
        return {str(b.get("key")): int(b.get("doc_count", 0)) for b in buckets if b.get("key")}

    return SearchFacets(
        modality=_terms("modality"),
        license_type=_terms("license_type"),
        source_platform=_terms("source_platform"),
        language=_terms("language"),
        ml_task=_terms("ml_task"),
    )


async def _hydrate_rows(
    session: AsyncSession,
    slugs: list[str],
) -> dict[str, DatasetRow]:
    """Load DatasetRows by slug, preserving the input order via the dict.

    Postgres is queried with a single ``slug IN (...)`` so latency stays
    O(1) on hit count regardless of page size.
    """
    if not slugs:
        return {}
    stmt = select(DatasetRow).where(DatasetRow.slug.in_(slugs))
    rows = list((await session.execute(stmt)).scalars().all())
    return {row.slug: row for row in rows}


# --------------------------------------------------------------------------
# /search/cross — combined dataset + model suggestions
# --------------------------------------------------------------------------


@router.get("/cross", response_model=None)
async def search_cross(
    q: str = Query(..., min_length=2, max_length=120),
    limit: int = Query(6, ge=1, le=20),
    client: Any = Depends(get_search_client),
    session: AsyncSession = Depends(get_session),
):
    """Single round-trip suggestion lookup across both indexes.

    Datasets resolve through the existing OpenSearch suggester (same
    code path as ``/v1/search/suggest``); models go through a
    name/tag ILIKE on the ``models`` table because we don't index
    models in OpenSearch yet. Wire shape matches
    ``apps/web/lib/api-client.ts::CrossSearchResult`` —
    ``{datasets: DatasetSuggestion[], models: Model[]}``.
    """
    from datacrawlr.api.schemas.model import ModelResponse
    from datacrawlr.models.orm import ModelRow

    # 1) Datasets — call the suggest endpoint's helper inline so the
    #    Redis cache + OpenSearch query stay one-shot.
    cache_q = q.strip().lower()
    cache_id = cache_key("cross", cache_q, limit)
    cached = await cache_get_json(cache_id)
    if cached is not None:
        return cached

    dataset_body = _suggest_query(q, limit=limit)
    try:
        dataset_resp = await client.search(index=INDEX_NAME, body=dataset_body)
    except Exception as exc:
        log.warning("search_cross_dataset_failed", error=str(exc))
        dataset_resp = {"hits": {"hits": []}}

    seen_slugs: set[str] = set()
    dataset_items: list[dict[str, Any]] = []
    for hit in dataset_resp.get("hits", {}).get("hits", []):
        src = hit.get("_source") or {}
        slug = src.get("slug") or hit.get("_id")
        if not slug or slug in seen_slugs:
            continue
        seen_slugs.add(slug)
        dataset_items.append(
            _hit_to_suggestion(src, slug=slug).model_dump(
                mode="json", by_alias=True
            )
        )

    # 2) Models — ILIKE on name / organization / tag. We deliberately
    #    don't fuzz here; the frontend's command palette layer can
    #    relevance-rank further on top.
    pattern = f"%{q.strip()}%"
    model_stmt = (
        select(ModelRow)
        .where(
            or_(
                ModelRow.name.ilike(pattern),
                ModelRow.organization.ilike(pattern),
                ModelRow.slug.ilike(pattern),
            )
        )
        .order_by(
            ModelRow.popularity_score.desc(),
            ModelRow.downloads_count.desc().nulls_last(),
        )
        .limit(limit)
    )
    model_rows = list((await session.execute(model_stmt)).scalars().all())
    model_items = [
        ModelResponse.from_row(r).model_dump(mode="json", by_alias=True)
        for r in model_rows
    ]

    payload = {"datasets": dataset_items, "models": model_items}
    await cache_set_json(cache_id, payload, ttl_seconds=_SUGGEST_CACHE_TTL)
    return payload


__all__ = ["get_search_client", "router"]
