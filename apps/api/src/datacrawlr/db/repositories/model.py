"""Persistence for the Model index.

Two repos:

    :class:`ModelRepository`           — reads, upserts, and aggregates
                                         against ``models``.
    :class:`BenchmarkScoreRepository`  — per-benchmark CRUD + the
                                         leaderboard read path.

Layout mirrors :mod:`datacrawlr.db.repositories.dataset` so the
upsert / diff / vector-similarity patterns carry over verbatim.
Notable divergences:

    * Lookup-by-source uses ``(source_platform, source_native_id)``
      directly on the row (there's no separate source-link table for
      models — vendors register a model once, full stop).
    * ``trending`` is a pure popularity sort with no time window;
      release recency is its own surface.
    * ``top_by_benchmark`` joins ``benchmark_scores`` so the
      leaderboard surface is one repo call.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from datacrawlr.db.repositories.base import AsyncRepository
from datacrawlr.models.enums import BenchmarkName, ModelAccessType
from datacrawlr.models.model_card import BenchmarkScore, Model
from datacrawlr.models.orm import (
    BenchmarkScoreRow,
    DatasetRow,
    ModelDatasetLink,
    ModelRow,
    ModelSourceLink,
)


def _utcnow() -> datetime:
    return datetime.now(UTC)


# Pydantic Model field → ORM ModelRow column name. Identity for
# everything except ``model_id`` (which doesn't exist on the row — the
# row PK is ``id``, surfaced as a property).
_MODEL_INPUT_FIELDS: tuple[str, ...] = (
    "slug",
    "name",
    "description",
    "long_description",
    "source_platform",
    "source_url",
    "source_native_id",
    "model_card_url",
    "license",
    "license_type",
    "license_intelligence",
    "access_type",
    "model_access",
    "creators",
    "organization",
    "citation",
    "doi",
    "paper_url",
    "tags",
    "model_type",
    "model_family",
    "modalities_input",
    "modalities_output",
    "languages",
    "parameters",
    "active_parameters",
    "context_window",
    "max_output_tokens",
    "architecture",
    "quantizations",
    "base_model_slug",
    "trained_on_dataset_slugs",
    "finetuned_on_dataset_slugs",
    "huggingface_repo",
    "pricing",
    "free_tier_available",
    "composite_score",
    "composite_rank",
    "arena_elo",
    "released_at",
    "created_at",
    "updated_at",
    "version",
    "deprecated",
    "deprecation_notice",
    "metadata_quality_score",
    "popularity_score",
    "freshness_score",
    "downloads_count",
    "likes_count",
    "embedding",
    "embedding_model_version",
    "ai_summary",
    "ai_insights",
    "warnings",
)

# JSON mode renders these as ISO strings; asyncpg refuses to bind ISO
# strings to ``timestamptz``, so we copy the originals back from the
# Pydantic instance after the dump.
_MODEL_DATETIME_FIELDS: frozenset[str] = frozenset(
    {"released_at", "created_at", "updated_at"}
)

# Columns whose enriched value must survive a thinner re-crawl — never
# zero them out just because the new payload is ``None``.
_MODEL_NULLABLE_PRESERVE: frozenset[str] = frozenset(
    {
        "long_description",
        "license",
        "license_type",
        "license_intelligence",
        "citation",
        "doi",
        "paper_url",
        "model_type",
        "model_family",
        "active_parameters",
        "max_output_tokens",
        "architecture",
        "base_model_slug",
        "huggingface_repo",
        "pricing",
        "composite_score",
        "composite_rank",
        "arena_elo",
        "model_card_url",
        "released_at",
        "created_at",
        "updated_at",
        "version",
        "deprecation_notice",
        "downloads_count",
        "likes_count",
        "embedding",
        "embedding_model_version",
        "ai_summary",
        "ai_insights",
    }
)


def _model_to_row_payload(model: Model) -> dict[str, Any]:
    """Convert a Pydantic ``Model`` into ORM-column-keyed dict.

    Strategy mirrors ``_dataset_to_row_payload``: ``model_dump(mode='json')``
    for the JSON / ARRAY / Text columns, then restore the datetime
    columns from the Pydantic instance so asyncpg can bind them.
    """
    payload = model.model_dump(mode="json")
    out = {field: payload.get(field) for field in _MODEL_INPUT_FIELDS}
    for field in _MODEL_DATETIME_FIELDS:
        out[field] = getattr(model, field)
    return out


class ModelRepository(AsyncRepository[ModelRow]):
    """Reads, upserts, and aggregations against the ``models`` table."""

    model = ModelRow

    # ------------------------------------------------------------------
    # Upsert
    # ------------------------------------------------------------------

    async def upsert_by_source(
        self,
        session: AsyncSession,
        model: Model,
        *,
        deduplicator: Any | None = None,
    ) -> tuple[ModelRow, bool]:
        """Insert, update, or merge based on three lookup strategies.

        Resolution order, mirroring :class:`DatasetRepository`:

            1. **Source link match** — if a ``model_source_links`` row
               exists for ``(source_platform, source_native_id)``,
               update its canonical row in place.
            2. **Cross-source dedup** — otherwise consult
               :class:`ModelDeduplicator` (huggingface_repo →
               org+name → fuzzy name + params bucket). On hit, merge
               the incoming model into the matched canonical row and
               append a non-primary source link.
            3. **Fresh insert** — no match anywhere: create the row
               plus its primary source link.

        Returns ``(row, was_created)``. ``was_created`` is ``True``
        only in case 3.
        """
        # Lazy import to keep the dedup module optional in cold-start paths.
        from datacrawlr.normalization.model_dedup import ModelDeduplicator

        dedup = deduplicator or ModelDeduplicator()
        new_payload = _model_to_row_payload(model)
        now = _utcnow()
        platform_value = (
            model.source_platform.value
            if hasattr(model.source_platform, "value")
            else str(model.source_platform)
        )

        # ---- 1. Source link lookup ----------------------------------
        link_stmt = (
            select(ModelSourceLink)
            .where(ModelSourceLink.source_platform == platform_value)
            .where(ModelSourceLink.source_native_id == model.source_native_id)
            .limit(1)
        )
        link = (await session.execute(link_stmt)).scalar_one_or_none()
        existing: ModelRow | None = None
        if link is not None:
            existing = await session.get(ModelRow, link.model_id)

        # Fall back to the row's own (platform, native_id) UNIQUE for
        # legacy rows seeded before the source-links table existed.
        if existing is None:
            row_stmt = (
                select(ModelRow)
                .where(ModelRow.source_platform == platform_value)
                .where(ModelRow.source_native_id == model.source_native_id)
                .limit(1)
            )
            existing = (await session.execute(row_stmt)).scalar_one_or_none()

        if existing is not None:
            self._apply_in_place_diff(existing, new_payload)
            existing.last_seen_at = now
            if link is not None:
                link.source_url = str(model.source_url)
            await session.flush()
            return existing, False

        # ---- 2. Cross-source dedup ----------------------------------
        match = await dedup.find_match(session, model)
        if match is not None:
            merged = await dedup.merge(session, match, model)
            merged.last_seen_at = now
            await session.flush()
            return merged, False

        # ---- 3. Fresh insert ----------------------------------------
        row = ModelRow(
            **new_payload,
            indexed_at=new_payload.get("created_at") or model.indexed_at or now,
            last_seen_at=now,
        )
        session.add(row)
        await session.flush()
        session.add(
            ModelSourceLink(
                model_id=row.id,
                source_platform=platform_value,
                source_native_id=model.source_native_id,
                source_url=str(model.source_url),
                is_primary=True,
            )
        )
        await session.flush()
        return row, True

    @staticmethod
    def _apply_in_place_diff(existing: ModelRow, new_payload: dict[str, Any]) -> None:
        """Write only the columns whose Python values changed.

        ``None`` from a thinner re-crawl never blows away an enriched
        value — those columns are listed in ``_MODEL_NULLABLE_PRESERVE``.
        """
        for column, new_value in new_payload.items():
            if new_value is None and column in _MODEL_NULLABLE_PRESERVE:
                continue
            current = getattr(existing, column)
            if current != new_value:
                setattr(existing, column, new_value)

    # ------------------------------------------------------------------
    # Lookups
    # ------------------------------------------------------------------

    async def get_by_slug(
        self, session: AsyncSession, slug: str
    ) -> ModelRow | None:
        """Single-row lookup by URL slug. The /v1/models/{slug} endpoint
        joins with :class:`BenchmarkScoreRow` separately when it needs
        the per-benchmark detail."""
        stmt = select(ModelRow).where(ModelRow.slug == slug).limit(1)
        return (await session.execute(stmt)).scalar_one_or_none()

    async def list(
        self,
        session: AsyncSession,
        filters: dict[str, Any] | None = None,
        sort: str = "popularity",
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[ModelRow], int]:
        """List models with the operator dashboard filters applied.

        Supported filter keys: ``access_type`` (list[ModelAccessType]),
        ``modality_input`` (list[str]), ``modality_output`` (list[str]),
        ``min_params`` (int), ``max_params`` (int),
        ``has_benchmark`` (BenchmarkName — restricts to models with a
        score for that benchmark), ``organization`` (list[str]),
        ``model_family`` (list[str]).

        Sort: ``popularity`` (default), ``params``, ``composite``,
        ``released`` (most-recent first).
        """
        from sqlalchemy import func

        filters = filters or {}
        stmt = select(ModelRow)

        access = filters.get("access_type")
        if access:
            stmt = stmt.where(ModelRow.model_access.in_(_enum_values(access)))
        org = filters.get("organization")
        if org:
            stmt = stmt.where(ModelRow.organization.in_(org))
        family = filters.get("model_family")
        if family:
            stmt = stmt.where(ModelRow.model_family.in_(family))
        if (lo := filters.get("min_params")) is not None:
            stmt = stmt.where(ModelRow.parameters >= int(lo))
        if (hi := filters.get("max_params")) is not None:
            stmt = stmt.where(ModelRow.parameters <= int(hi))
        if (mi := filters.get("modality_input")) is not None:
            stmt = stmt.where(ModelRow.modalities_input.op("&&")(mi))
        if (mo := filters.get("modality_output")) is not None:
            stmt = stmt.where(ModelRow.modalities_output.op("&&")(mo))
        if (bench := filters.get("has_benchmark")) is not None:
            sub = select(BenchmarkScoreRow.model_id).where(
                BenchmarkScoreRow.benchmark == bench
            )
            stmt = stmt.where(ModelRow.id.in_(sub))

        count_stmt = select(func.count()).select_from(stmt.subquery())
        total = int((await session.execute(count_stmt)).scalar_one())

        stmt = stmt.order_by(*_order_by(sort)).limit(limit).offset(offset)
        rows = list((await session.execute(stmt)).scalars().all())
        return rows, total

    async def trending(
        self, session: AsyncSession, limit: int = 20
    ) -> list[ModelRow]:
        """Top by popularity_score. ``downloads_count`` is the tie-break."""
        stmt = (
            select(ModelRow)
            .order_by(
                ModelRow.popularity_score.desc(),
                ModelRow.downloads_count.desc().nulls_last(),
            )
            .limit(limit)
        )
        return list((await session.execute(stmt)).scalars().all())

    async def top_by_benchmark(
        self,
        session: AsyncSession,
        benchmark: BenchmarkName,
        limit: int = 10,
    ) -> list[ModelRow]:
        """Models sorted by score on a single benchmark, descending.

        Joins ``benchmark_scores`` filtered to one benchmark and orders
        by ``score DESC``. When the same model has multiple sources for
        the same benchmark we pick the max — vendor-reported numbers
        sometimes beat leaderboards on identical harnesses.
        """
        from sqlalchemy import func

        score_subq = (
            select(
                BenchmarkScoreRow.model_id.label("model_id"),
                func.max(BenchmarkScoreRow.score).label("best_score"),
            )
            .where(BenchmarkScoreRow.benchmark == benchmark)
            .group_by(BenchmarkScoreRow.model_id)
            .subquery()
        )
        stmt = (
            select(ModelRow)
            .join(score_subq, ModelRow.id == score_subq.c.model_id)
            .order_by(score_subq.c.best_score.desc())
            .limit(limit)
        )
        return list((await session.execute(stmt)).scalars().all())

    async def get_related(
        self,
        session: AsyncSession,
        model_id: uuid.UUID,
        limit: int = 10,
    ) -> list[ModelRow]:
        """Cosine-similar models via the pgvector ``embedding`` column.

        Mirrors :meth:`DatasetRepository.get_related`. Rows without an
        embedding are filtered out automatically.
        """
        stmt = text(
            """
            SELECT m.*
            FROM models AS m
            WHERE m.id != :id
              AND m.embedding IS NOT NULL
              AND (SELECT embedding FROM models WHERE id = :id) IS NOT NULL
            ORDER BY m.embedding <=> (SELECT embedding FROM models WHERE id = :id) ASC
            LIMIT :limit
            """
        ).bindparams(id=model_id, limit=limit)
        result = await session.execute(stmt)
        return [ModelRow(**row._mapping) for row in result.all()]

    async def get_datasets_for_model(
        self,
        session: AsyncSession,
        model_id: uuid.UUID,
    ) -> list[tuple[DatasetRow, ModelDatasetLink]]:
        """Datasets this model was trained / fine-tuned / evaluated on.

        Returns ``(dataset_row, link_row)`` pairs so the caller can
        render the relation kind + confidence next to each dataset
        without a second query.
        """
        stmt = (
            select(DatasetRow, ModelDatasetLink)
            .join(ModelDatasetLink, ModelDatasetLink.dataset_id == DatasetRow.id)
            .where(ModelDatasetLink.model_id == model_id)
            .order_by(
                ModelDatasetLink.confidence.desc(),
                ModelDatasetLink.relation_kind.asc(),
            )
        )
        result = await session.execute(stmt)
        return [(dataset, link) for dataset, link in result.all()]


class BenchmarkScoreRepository(AsyncRepository[BenchmarkScoreRow]):
    """CRUD + leaderboard reads for ``benchmark_scores``."""

    model = BenchmarkScoreRow

    async def upsert(
        self,
        session: AsyncSession,
        model_id: uuid.UUID,
        score: BenchmarkScore,
    ) -> tuple[BenchmarkScoreRow, bool]:
        """Insert or update by ``(model_id, benchmark, source)``.

        Returns ``(row, was_created)``. Existing rows are diffed in
        place — only changed columns are written, same shape as the
        dataset/model row diff.
        """
        stmt = (
            select(BenchmarkScoreRow)
            .where(BenchmarkScoreRow.model_id == model_id)
            .where(BenchmarkScoreRow.benchmark == score.benchmark)
            .where(BenchmarkScoreRow.source == score.source)
            .limit(1)
        )
        existing = (await session.execute(stmt)).scalar_one_or_none()

        payload: dict[str, Any] = {
            "score": score.score,
            "score_format": score.score_format,
            "rank": score.rank,
            "measured_at": score.measured_at,
            "notes": score.notes,
        }

        if existing is not None:
            for column, new_value in payload.items():
                if getattr(existing, column) != new_value:
                    setattr(existing, column, new_value)
            await session.flush()
            return existing, False

        row = BenchmarkScoreRow(
            model_id=model_id,
            benchmark=score.benchmark,
            source=score.source,
            **payload,
        )
        session.add(row)
        await session.flush()
        return row, True

    async def list_for_model(
        self,
        session: AsyncSession,
        model_id: uuid.UUID,
    ) -> list[BenchmarkScoreRow]:
        """Every score on file for one model, newest measurement first."""
        stmt = (
            select(BenchmarkScoreRow)
            .where(BenchmarkScoreRow.model_id == model_id)
            .order_by(
                BenchmarkScoreRow.benchmark.asc(),
                BenchmarkScoreRow.measured_at.desc().nulls_last(),
            )
        )
        return list((await session.execute(stmt)).scalars().all())

    async def leaderboard(
        self,
        session: AsyncSession,
        benchmark: BenchmarkName,
        limit: int = 50,
    ) -> list[tuple[ModelRow, BenchmarkScoreRow]]:
        """One row per (model, best-score) for a benchmark, sorted desc.

        Joins onto ``models`` so the dashboard renders both the rank
        + the model card without a second round-trip.
        """
        stmt = (
            select(ModelRow, BenchmarkScoreRow)
            .join(BenchmarkScoreRow, BenchmarkScoreRow.model_id == ModelRow.id)
            .where(BenchmarkScoreRow.benchmark == benchmark)
            .order_by(BenchmarkScoreRow.score.desc())
            .limit(limit)
        )
        result = await session.execute(stmt)
        return [(model_row, score_row) for model_row, score_row in result.all()]


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------


def _order_by(sort: str) -> tuple[Any, ...]:
    """Translate the public ``sort`` string into ORDER BY clauses."""
    if sort == "params":
        return (ModelRow.parameters.desc().nulls_last(),)
    if sort == "composite":
        return (ModelRow.composite_score.desc().nulls_last(),)
    if sort == "released":
        return (ModelRow.released_at.desc().nulls_last(),)
    # Default + alias for 'popularity'.
    return (
        ModelRow.popularity_score.desc(),
        ModelRow.downloads_count.desc().nulls_last(),
    )


def _enum_values(values: list[Any]) -> list[str]:
    """Coerce a list of ModelAccessType (or string) into raw values.

    The ``.in_`` filter takes string values; callers pass either enum
    members or already-stringified values from query parsing.
    """
    return [
        v.value if isinstance(v, ModelAccessType) else str(v)
        for v in values
    ]


__all__ = [
    "BenchmarkScoreRepository",
    "ModelRepository",
]
