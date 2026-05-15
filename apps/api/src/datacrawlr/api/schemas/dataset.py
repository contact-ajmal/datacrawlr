"""Public response schemas for the dataset + search endpoints.

These are the wire shapes the frontend depends on. The Pydantic field
names stay snake_case for ergonomic Python, but every model serialises
with a ``to_camel`` alias generator so the JSON payload matches the
TypeScript types in ``apps/web/lib/types.ts`` exactly.

Notes on shape:

    * ``DatasetResponse`` is a *flattened* view of the canonical
      :class:`~datacrawlr.models.dataset.Dataset`. The frontend cares
      about a single ``size`` object and a list of human-readable
      ``sources``, not the full ORM column set — those projections happen
      in :meth:`DatasetResponse.from_row`.
    * ``SearchResultResponse`` extends ``DatasetResponse`` with
      ``matchExplanation`` (short string explaining why this row matched)
      and ``matchScore`` (0-100 normalized BM25 score).
    * Facet buckets are returned as ``{field: {bucket: count}}`` — the
      shape OpenSearch terms-aggs naturally produce.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel

from datacrawlr.models.dataset import Dataset, SchemaField
from datacrawlr.models.dataset import Warning as DatasetWarning
from datacrawlr.models.orm import DatasetRow


def _camel_config() -> ConfigDict:
    """Shared model config — camelCase JSON, snake_case Python, populate by name."""
    return ConfigDict(
        alias_generator=to_camel,
        populate_by_name=True,
        from_attributes=True,
    )


class DatasetSize(BaseModel):
    """Compact ``{rows, bytes}`` shape the frontend expects under ``size``."""

    model_config = _camel_config()

    rows: int = 0
    bytes: int = 0


class DatasetSource(BaseModel):
    """One source attribution. The frontend uses ``provider`` to pick an icon."""

    model_config = _camel_config()

    provider: str
    url: str
    title: str


class DatasetResponse(BaseModel):
    """Wire shape mirroring ``apps/web/lib/types.ts::Dataset``."""

    model_config = _camel_config()

    id: str
    slug: str
    name: str
    description: str
    long_description: str = ""
    tags: list[str] = []
    modality: str
    size: DatasetSize = DatasetSize()
    license: str = ""
    sources: list[DatasetSource] = []
    last_updated: datetime | None = None
    popularity: float = 0.0
    quality: float = 0.0
    warnings: list[DatasetWarning] = []
    ai_summary: str = ""
    # Frontend type calls this ``schema``. The Python attribute is renamed
    # to avoid shadowing :meth:`BaseModel.schema`; ``serialization_alias``
    # restores the wire name without affecting Python construction.
    schema_fields: list[SchemaField] | None = Field(
        default=None, serialization_alias="schema"
    )
    citations: list[dict[str, Any]] | None = None
    downloads: int | None = None

    @classmethod
    def from_row(cls, row: DatasetRow) -> DatasetResponse:
        """Project a single ORM row onto the response shape."""
        return cls(
            id=str(row.id),
            slug=row.slug,
            name=row.name,
            description=row.description or "",
            long_description=row.long_description or "",
            tags=list(row.tags or []),
            modality=_enum_value(row.modality),
            size=DatasetSize(
                rows=int(row.num_rows or 0),
                bytes=int(row.size_bytes or 0),
            ),
            license=row.license or "",
            sources=_sources_from_row(row),
            last_updated=row.updated_at,
            popularity=float(row.popularity_score or 0.0),
            quality=float(row.metadata_quality_score or 0.0),
            warnings=_warnings_from_row(row.warnings),
            ai_summary=row.ai_summary or "",
            schema_fields=_schema_from_row(row.schema),
            citations=None,
            downloads=row.downloads_count,
        )

    @classmethod
    def from_dataset(cls, dataset: Dataset) -> DatasetResponse:
        """Project a Pydantic Dataset (already validated) onto the response shape."""
        return cls(
            id=dataset.dataset_id,
            slug=dataset.slug,
            name=dataset.name,
            description=dataset.description or "",
            long_description=dataset.long_description or "",
            tags=list(dataset.tags or []),
            modality=str(dataset.modality),
            size=DatasetSize(
                rows=int(dataset.num_rows or 0),
                bytes=int(dataset.size_bytes or 0),
            ),
            license=dataset.license or "",
            sources=[
                DatasetSource(
                    provider=str(dataset.source_platform),
                    url=str(dataset.source_url),
                    title=dataset.name,
                )
            ],
            last_updated=dataset.updated_at,
            popularity=float(dataset.popularity_score or 0.0),
            quality=float(dataset.metadata_quality_score or 0.0),
            warnings=list(dataset.warnings or []),
            ai_summary=dataset.ai_summary or "",
            schema_fields=list(dataset.schema) if dataset.schema else None,
            citations=None,
            downloads=dataset.downloads_count,
        )


class SearchResultResponse(DatasetResponse):
    """A dataset plus the per-hit search annotations."""

    model_config = _camel_config()

    match_explanation: str = ""
    match_score: float = 0.0


class SearchFacets(BaseModel):
    """Aggregation buckets shaped for direct rendering in the filter sidebar."""

    model_config = _camel_config()

    modality: dict[str, int] = {}
    license_type: dict[str, int] = {}
    source_platform: dict[str, int] = {}
    language: dict[str, int] = {}
    ml_task: dict[str, int] = {}


class SearchResponse(BaseModel):
    model_config = _camel_config()

    results: list[SearchResultResponse]
    total: int
    facets: SearchFacets = SearchFacets()
    query: str = ""


class DatasetListResponse(BaseModel):
    model_config = _camel_config()

    items: list[DatasetResponse]
    total: int


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------


def _enum_value(value: Any) -> str:
    """Render a SQLAlchemy enum (or string) as a plain string."""
    return value.value if hasattr(value, "value") else str(value or "")


def _sources_from_row(row: DatasetRow) -> list[DatasetSource]:
    """Build the per-row sources list. The repo doesn't eagerly load
    ``dataset_source_links``, so for now we expose just the primary
    source the canonical row carries — additional secondary links can
    be folded in once the API needs them."""
    return [
        DatasetSource(
            provider=_enum_value(row.source_platform),
            url=row.source_url,
            title=row.name,
        )
    ]


def _warnings_from_row(raw: Any) -> list[DatasetWarning]:
    """Coerce JSONB warning dicts (or already-typed Warnings) into typed Warnings."""
    if not raw:
        return []
    out: list[DatasetWarning] = []
    for item in raw:
        if isinstance(item, DatasetWarning):
            out.append(item)
        elif isinstance(item, dict):
            try:
                out.append(DatasetWarning.model_validate(item))
            except Exception:
                continue
    return out


def _schema_from_row(raw: Any) -> list[SchemaField] | None:
    """Coerce JSONB schema entries into typed SchemaFields. ``None`` if absent."""
    if not raw:
        return None
    fields: list[SchemaField] = []
    for item in raw:
        if isinstance(item, SchemaField):
            fields.append(item)
        elif isinstance(item, dict):
            try:
                fields.append(SchemaField.model_validate(item))
            except Exception:
                continue
    return fields or None


__all__ = [
    "DatasetListResponse",
    "DatasetResponse",
    "DatasetSize",
    "DatasetSource",
    "SearchFacets",
    "SearchResponse",
    "SearchResultResponse",
]
