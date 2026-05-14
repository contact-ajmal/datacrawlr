"""Dataset persistence.

The repository takes a canonical :class:`~datacrawlr.models.dataset.Dataset`
(produced by a connector + adapter) and writes it through to PostgreSQL,
handling upsert semantics, diff detection, and the assorted lookups the API
serves.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import func, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from datacrawlr.api.schemas.search import SearchFilters
from datacrawlr.db.repositories.base import AsyncRepository
from datacrawlr.models.dataset import Dataset
from datacrawlr.models.orm import DatasetRow, DatasetSourceLink, SourceRow
from datacrawlr.normalization.dedup import Deduplicator

# Pydantic field → ORM column name mapping. Identity for everything except
# ``dataset_id`` (which doesn't exist on the row — the row PK is ``id`` and
# is generated/looked up by us, not by the connector).
_INPUT_FIELDS: tuple[str, ...] = (
    "slug",
    "name",
    "description",
    "long_description",
    "source_platform",
    "source_url",
    "source_native_id",
    "download_url",
    "license",
    "license_type",
    "license_intelligence",
    "access_type",
    "citation",
    "doi",
    "creators",
    "organization",
    "tags",
    "modality",
    "ml_task",
    "domain",
    "file_formats",
    "language",
    "geographic_scope",
    "size_bytes",
    "num_files",
    "num_rows",
    "schema",
    "created_at",
    "updated_at",
    "version",
    "update_frequency",
    "api_available",
    "benchmark_available",
    "checksum",
    "metadata_quality_score",
    "popularity_score",
    "freshness_score",
    "citations_count",
    "downloads_count",
    "embedding",
    "embedding_model_version",
    "ai_summary",
    "ai_insights",
    "warnings",
    "derived_from",
    "related_to",
)


def _utcnow() -> datetime:
    return datetime.now(UTC)


_DATETIME_FIELDS: frozenset[str] = frozenset({"created_at", "updated_at"})

# Nullable columns whose enriched value must survive a thinner re-crawl —
# never set them to None just because the new payload is None.
_NULLABLE_PRESERVE: frozenset[str] = frozenset(
    {
        "long_description",
        "license",
        "license_type",
        "license_intelligence",
        "citation",
        "doi",
        "organization",
        "geographic_scope",
        "size_bytes",
        "num_files",
        "num_rows",
        "schema",
        "version",
        "update_frequency",
        "checksum",
        "downloads_count",
        "embedding",
        "embedding_model_version",
        "ai_summary",
        "ai_insights",
        "download_url",
        "created_at",
        "updated_at",
    }
)


def _dataset_to_row_payload(dataset: Dataset) -> dict[str, Any]:
    """Convert a Pydantic ``Dataset`` into a dict keyed by ORM column names.

    Strategy:
        - JSONB / ARRAY / Text columns get JSON-mode primitives so asyncpg
          can bind them directly (HttpUrl → str, nested Pydantic → dict, etc).
        - Datetime columns are restored from the original ``Dataset``
          attribute because JSON mode renders them as ISO strings, which
          asyncpg refuses to bind to ``timestamptz`` parameters.
    """
    payload = dataset.model_dump(mode="json")
    out = {field: payload.get(field) for field in _INPUT_FIELDS}
    for field in _DATETIME_FIELDS:
        out[field] = getattr(dataset, field)
    return out


class DatasetRepository(AsyncRepository[DatasetRow]):
    """Reads, upserts, and aggregations against the ``datasets`` table."""

    model = DatasetRow

    # ------------------------------------------------------------------
    # Upsert
    # ------------------------------------------------------------------

    async def upsert_by_source(
        self,
        session: AsyncSession,
        dataset: Dataset,
        *,
        deduplicator: Deduplicator | None = None,
    ) -> tuple[DatasetRow, bool]:
        """Insert, update, or merge based on three lookup strategies.

        Resolution order:

        1. **Source link match** — if a ``dataset_source_links`` row
           exists for ``(source_platform, source_native_id)``, update its
           canonical row in place. This is the natural path every
           connector takes on re-crawl.
        2. **Cross-source dedup** — otherwise consult :class:`Deduplicator`
           (DOI / checksum / title cascade). On hit, merge the incoming
           dataset into the matched canonical row and append a non-primary
           source link.
        3. **Fresh insert** — no match anywhere: create the row plus its
           primary source link.

        Returns ``(row, was_created)``. ``was_created`` is ``True`` only
        in case 3.
        """
        now = _utcnow()
        dedup = deduplicator or Deduplicator()

        # ---- 1. Source link lookup -----------------------------------
        link_stmt = (
            select(DatasetSourceLink)
            .where(DatasetSourceLink.source_platform == dataset.source_platform)
            .where(DatasetSourceLink.source_native_id == dataset.source_native_id)
            .limit(1)
        )
        link = (await session.execute(link_stmt)).scalar_one_or_none()
        existing: DatasetRow | None = None
        if link is not None:
            existing = await session.get(DatasetRow, link.dataset_id)

        new_payload = _dataset_to_row_payload(dataset)

        if existing is not None:
            self._apply_in_place_diff(existing, new_payload)
            existing.last_seen_at = now
            # Refresh the link's source_url in case it changed upstream.
            if link is not None:
                link.source_url = str(dataset.source_url)
            await session.flush()
            return existing, False

        # ---- 2. Cross-source dedup -----------------------------------
        match = await dedup.find_match(session, dataset)
        if match is not None:
            merged = await dedup.merge(session, match, dataset)
            merged.last_seen_at = now
            await session.flush()
            return merged, False

        # ---- 3. Fresh insert ----------------------------------------
        row = DatasetRow(
            **new_payload,
            indexed_at=new_payload.get("created_at") or dataset.indexed_at or now,
            last_seen_at=now,
        )
        session.add(row)
        await session.flush()
        # Primary link for the new canonical row.
        session.add(
            DatasetSourceLink(
                dataset_id=row.id,
                source_platform=dataset.source_platform,
                source_native_id=dataset.source_native_id,
                source_url=str(dataset.source_url),
                is_primary=True,
            )
        )
        await session.flush()
        return row, True

    @staticmethod
    def _apply_in_place_diff(existing: DatasetRow, new_payload: dict[str, Any]) -> None:
        """Write only the columns whose Python values changed.

        ``None`` from a thinner re-crawl never blows away an enriched value
        on the existing row — those columns are listed in
        ``_NULLABLE_PRESERVE`` and skipped when incoming is ``None``.
        """
        for column, new_value in new_payload.items():
            if new_value is None and column in _NULLABLE_PRESERVE:
                continue
            current = getattr(existing, column)
            if current != new_value:
                setattr(existing, column, new_value)

    # ------------------------------------------------------------------
    # Lookups
    # ------------------------------------------------------------------

    async def get_by_slug(self, session: AsyncSession, slug: str) -> DatasetRow | None:
        stmt = select(DatasetRow).where(DatasetRow.slug == slug).limit(1)
        return (await session.execute(stmt)).scalar_one_or_none()

    async def get_related(
        self, session: AsyncSession, dataset_id: uuid.UUID, limit: int = 10
    ) -> list[DatasetRow]:
        """Vector-similar datasets by cosine distance on ``embedding``.

        Uses the pgvector ``<=>`` operator. Rows without an embedding (which
        won't happen post-enrichment but does happen during early crawls)
        are skipped automatically because the subquery returns ``NULL`` and
        comparisons against ``NULL`` are filtered out.
        """
        stmt = text(
            """
            SELECT d.*
            FROM datasets AS d
            WHERE d.id != :id
              AND d.embedding IS NOT NULL
              AND (SELECT embedding FROM datasets WHERE id = :id) IS NOT NULL
            ORDER BY d.embedding <=> (SELECT embedding FROM datasets WHERE id = :id) ASC
            LIMIT :limit
            """
        ).bindparams(id=dataset_id, limit=limit)
        result = await session.execute(stmt)
        return [DatasetRow(**row._mapping) for row in result.all()]

    # ------------------------------------------------------------------
    # Search (Phase 7 swaps this out for OpenSearch)
    # ------------------------------------------------------------------

    async def search_text(
        self,
        session: AsyncSession,
        query: str,
        filters: SearchFilters,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[DatasetRow], int]:
        """ILIKE-on-name+description fallback search.

        OpenSearch (Phase 7) replaces this for production traffic; this
        keeps the API serving sensible-enough results before the index is
        wired up and gives integration tests something to lean on.
        """
        stmt = select(DatasetRow)

        if query:
            pattern = f"%{query}%"
            stmt = stmt.where(
                or_(
                    DatasetRow.name.ilike(pattern),
                    DatasetRow.description.ilike(pattern),
                )
            )

        stmt = self._apply_filters(stmt, filters)

        count_stmt = select(func.count()).select_from(stmt.subquery())
        total = (await session.execute(count_stmt)).scalar_one()

        stmt = stmt.order_by(DatasetRow.popularity_score.desc()).limit(limit).offset(offset)
        rows = list((await session.execute(stmt)).scalars().all())
        return rows, int(total)

    @staticmethod
    def _apply_filters(stmt: Any, filters: SearchFilters) -> Any:
        if filters.modality:
            stmt = stmt.where(DatasetRow.modality.in_(filters.modality))
        if filters.license_type:
            stmt = stmt.where(DatasetRow.license_type.in_(filters.license_type))
        if filters.source_platform:
            stmt = stmt.where(DatasetRow.source_platform.in_(filters.source_platform))
        if filters.min_size_bytes is not None:
            stmt = stmt.where(DatasetRow.size_bytes >= filters.min_size_bytes)
        if filters.max_size_bytes is not None:
            stmt = stmt.where(DatasetRow.size_bytes <= filters.max_size_bytes)
        if filters.min_quality_score is not None:
            stmt = stmt.where(DatasetRow.metadata_quality_score >= filters.min_quality_score)
        if (days := filters.updated_within_days) is not None:
            cutoff = _utcnow() - timedelta(days=days)
            stmt = stmt.where(DatasetRow.updated_at >= cutoff)
        return stmt

    # ------------------------------------------------------------------
    # Discovery rails
    # ------------------------------------------------------------------

    async def trending(
        self, session: AsyncSession, days: int = 7, limit: int = 20
    ) -> list[DatasetRow]:
        """Top by popularity_score, downloads_count desc within a window."""
        cutoff = _utcnow() - timedelta(days=days)
        stmt = (
            select(DatasetRow)
            .where(
                or_(
                    DatasetRow.updated_at.is_(None),
                    DatasetRow.updated_at >= cutoff,
                )
            )
            .order_by(
                DatasetRow.popularity_score.desc(),
                DatasetRow.downloads_count.desc().nulls_last(),
            )
            .limit(limit)
        )
        return list((await session.execute(stmt)).scalars().all())

    async def recently_updated(self, session: AsyncSession, limit: int = 20) -> list[DatasetRow]:
        stmt = select(DatasetRow).order_by(DatasetRow.updated_at.desc().nulls_last()).limit(limit)
        return list((await session.execute(stmt)).scalars().all())

    # ------------------------------------------------------------------
    # Aggregates
    # ------------------------------------------------------------------

    async def stats(self, session: AsyncSession) -> dict[str, Any]:
        """Counts the dashboard cares about: total, per-platform, per-modality."""
        total = (await session.execute(select(func.count()).select_from(DatasetRow))).scalar_one()

        by_platform_rows = (
            await session.execute(
                select(DatasetRow.source_platform, func.count()).group_by(
                    DatasetRow.source_platform
                )
            )
        ).all()
        by_platform = {platform: count for platform, count in by_platform_rows}

        by_modality_rows = (
            await session.execute(
                select(DatasetRow.modality, func.count()).group_by(DatasetRow.modality)
            )
        ).all()
        by_modality = {
            (modality.value if hasattr(modality, "value") else str(modality)): count
            for modality, count in by_modality_rows
        }

        total_sources = (
            await session.execute(select(func.count()).select_from(SourceRow))
        ).scalar_one()

        last_indexed_at = (
            await session.execute(select(func.max(DatasetRow.indexed_at)))
        ).scalar_one()

        return {
            "total_datasets": int(total),
            "by_source_platform": by_platform,
            "by_modality": by_modality,
            "total_sources": int(total_sources),
            "last_indexed_at": last_indexed_at,
        }
