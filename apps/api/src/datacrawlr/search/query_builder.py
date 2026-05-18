"""Translate API search inputs into an OpenSearch query body."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from datacrawlr.api.schemas.search import SearchFilters

# The set of supported sort tokens. Anything else falls back to relevance.
_SORT_MODES: dict[str, list[dict[str, Any]]] = {
    "relevance": [{"_score": "desc"}],
    "newest": [{"updated_at": {"order": "desc", "missing": "_last"}}],
    "oldest": [{"updated_at": {"order": "asc", "missing": "_last"}}],
    "most_downloaded": [{"downloads_count": {"order": "desc", "missing": "_last"}}],
    "most_cited": [{"citations_count": {"order": "desc", "missing": "_last"}}],
    "popular": [{"popularity_score": {"order": "desc"}}],
    "quality": [{"quality_score": {"order": "desc"}}],
}


def build_search_query(
    q: str,
    filters: SearchFilters,
    sort: str = "relevance",
    page: int = 1,
    page_size: int = 20,
) -> dict[str, Any]:
    """Build an OpenSearch ``_search`` request body.

    Pagination is 1-indexed; the function converts to OpenSearch's
    0-indexed ``from`` cursor. Pages beyond ``max_result_window`` (50K
    by default — see ``index_definition.INDEX_SETTINGS``) will need to
    move to the search-after / scroll APIs.
    """
    must_clauses: list[dict[str, Any]] = []
    if q.strip():
        must_clauses.append(
            {
                "multi_match": {
                    "query": q,
                    "type": "best_fields",
                    "fields": [
                        "name^3",
                        "tags^2",
                        "description^2",
                        "long_description",
                        "ai_summary",
                    ],
                    "fuzziness": "AUTO",
                    "operator": "or",
                }
            }
        )
    else:
        must_clauses.append({"match_all": {}})

    filter_clauses = _build_filter_clauses(filters)

    body: dict[str, Any] = {
        "query": {"bool": {"must": must_clauses, "filter": filter_clauses}},
        "sort": _SORT_MODES.get(sort, _SORT_MODES["relevance"]),
        "from": max(0, (page - 1) * page_size),
        "size": page_size,
        "highlight": {
            "pre_tags": ["<mark>"],
            "post_tags": ["</mark>"],
            "fields": {
                "name": {"number_of_fragments": 0},
                "description": {"fragment_size": 160, "number_of_fragments": 1},
                "long_description": {
                    "fragment_size": 200,
                    "number_of_fragments": 1,
                },
            },
        },
        "aggs": {
            "modality": {"terms": {"field": "modality", "size": 20}},
            "license_type": {"terms": {"field": "license_type", "size": 20}},
            "source_platform": {"terms": {"field": "source_platform", "size": 20}},
            "language": {"terms": {"field": "language", "size": 50}},
            "ml_task": {"terms": {"field": "ml_task", "size": 30}},
        },
        "track_total_hits": True,
    }
    return body


def _build_filter_clauses(filters: SearchFilters) -> list[dict[str, Any]]:
    clauses: list[dict[str, Any]] = []

    # Compliance: never surface RESTRICTED (takedown-approved) datasets
    # in public search. Detail fetch still works — operators can audit
    # via /v1/datasets/{slug} — but they're invisible to the search
    # surface. We express this as a must_not on access_type=restricted
    # via a top-level "bool" wrapper since terms-include semantics
    # don't have a native "not" form.
    clauses.append(
        {
            "bool": {
                "must_not": [
                    {"term": {"access_type": "restricted"}}
                ]
            }
        }
    )

    if filters.modality:
        clauses.append({"terms": {"modality": [m.value for m in filters.modality]}})
    if filters.license_type:
        clauses.append({"terms": {"license_type": [lt.value for lt in filters.license_type]}})
    if filters.source_platform:
        clauses.append({"terms": {"source_platform": filters.source_platform}})

    size_range: dict[str, int] = {}
    if filters.min_size_bytes is not None:
        size_range["gte"] = filters.min_size_bytes
    if filters.max_size_bytes is not None:
        size_range["lte"] = filters.max_size_bytes
    if size_range:
        clauses.append({"range": {"size_bytes": size_range}})

    if filters.min_quality_score is not None:
        clauses.append({"range": {"quality_score": {"gte": filters.min_quality_score}}})

    if (days := filters.updated_within_days) is not None:
        cutoff = datetime.now(UTC) - timedelta(days=days)
        clauses.append({"range": {"updated_at": {"gte": cutoff.isoformat()}}})

    return clauses
