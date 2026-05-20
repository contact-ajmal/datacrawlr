"""Cross-source model deduplication.

The same model frequently surfaces on multiple registries — an
open-weights Llama on HuggingFace, the same checkpoint served via
OpenRouter, a vendor's first-party API mirror, and so on. The
connector layer treats each as a separate ``RawModel``; this module
collapses the duplicates into a single canonical :class:`ModelRow`
with multiple :class:`ModelSourceLink` rows attached.

Match cascade (cheapest, highest confidence first):

    1. Same ``huggingface_repo`` — strongest cross-source key we have.
    2. Same ``(organization, normalized name)``.
    3. Fuzzy normalized name >= ``FUZZY_NAME_THRESHOLD`` AND same
       parameter bucket (70B↔72B treated as same size).

Merge semantics mirror :class:`~datacrawlr.normalization.dedup.Deduplicator`:
back-fill nulls, union repeated fields, attach a non-primary
:class:`ModelSourceLink`, optionally promote primary on a quality lead.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from datacrawlr.models.model_card import Model
from datacrawlr.models.orm import ModelRow, ModelSourceLink
from datacrawlr.normalization.dedup import (
    PRIMARY_PROMOTION_DELTA,
    _should_promote_to_primary,
    _union_preserving_order,
    normalize_title,
    title_similarity,
)
from datacrawlr.utils.logger import get_logger

log = get_logger(__name__)

# 0.94 a hair stricter than the dataset threshold — model names share
# more tokens than dataset titles ("Llama 3.3 70B Instruct" vs the
# fine-tune dump "Llama 3.3 70B Instruct DPO") and 0.92 produces
# false collapses across legitimate variants.
FUZZY_NAME_THRESHOLD: float = 0.94

# Two parameter counts land in the same "bucket" when their ratio is
# within ±10%. Lets us collapse "70B" / "72B" but keeps "8B" / "70B"
# apart.
PARAM_BUCKET_RATIO: float = 0.10

# Field promotion preferences. Pricing + free-tier come from OpenRouter
# (commercial source of truth); parameters + weights metadata come
# from HuggingFace (the open-weights authority).
_PREFER_OPENROUTER: frozenset[str] = frozenset(
    {"pricing", "free_tier_available"}
)
_PREFER_HUGGINGFACE: frozenset[str] = frozenset(
    {
        "parameters",
        "active_parameters",
        "trained_on_dataset_slugs",
        "finetuned_on_dataset_slugs",
        "downloads_count",
        "likes_count",
        "base_model_slug",
    }
)

_NULL_BACKFILL_FIELDS: tuple[str, ...] = (
    "long_description",
    "license",
    "license_type",
    "license_intelligence",
    "citation",
    "doi",
    "paper_url",
    "model_type",
    "model_family",
    "architecture",
    "model_card_url",
    "released_at",
    "created_at",
    "updated_at",
    "version",
    "deprecation_notice",
    "composite_score",
    "arena_elo",
    "context_window",
    "max_output_tokens",
    "huggingface_repo",
    "ai_summary",
    "ai_insights",
)

_UNION_FIELDS: tuple[str, ...] = (
    "tags",
    "modalities_input",
    "modalities_output",
    "languages",
    "quantizations",
    "trained_on_dataset_slugs",
    "finetuned_on_dataset_slugs",
)


def _param_bucket_match(a: int | None, b: int | None) -> bool:
    """True when two parameter counts sit within ``PARAM_BUCKET_RATIO``."""
    if a is None or b is None:
        return False
    if a == b:
        return True
    high = max(a, b)
    low = min(a, b)
    if high == 0:
        return False
    return (high - low) / high <= PARAM_BUCKET_RATIO


class ModelDeduplicator:
    """Resolve cross-platform duplicates against the canonical model store."""

    # ------------------------------------------------------------------
    # Matching
    # ------------------------------------------------------------------

    async def find_match(
        self, session: AsyncSession, model: Model
    ) -> ModelRow | None:
        """Return the existing :class:`ModelRow` matching ``model``, if any."""
        # 1. huggingface_repo — highest confidence cross-source key.
        if model.huggingface_repo:
            stmt = (
                select(ModelRow)
                .where(ModelRow.huggingface_repo == model.huggingface_repo)
                .limit(1)
            )
            row = (await session.execute(stmt)).scalar_one_or_none()
            if row is not None:
                log.info(
                    "model_dedup_match",
                    strategy="huggingface_repo",
                    incoming=model.source_native_id,
                    existing=str(row.id),
                )
                return row

        # 2. (organization, normalized name) exact.
        org = (model.organization or "").lower()
        norm_name = normalize_title(model.name)
        if org and norm_name:
            stmt = (
                select(ModelRow)
                .where(func.lower(ModelRow.organization) == org)
                .where(func.lower(ModelRow.name) == model.name.lower())
                .limit(1)
            )
            row = (await session.execute(stmt)).scalar_one_or_none()
            if row is not None:
                log.info(
                    "model_dedup_match",
                    strategy="org_name",
                    incoming=model.source_native_id,
                    existing=str(row.id),
                )
                return row

        # 3. Fuzzy name + parameter bucket.
        if not norm_name:
            return None
        biggest = max(norm_name.split(), key=len, default="")
        if len(biggest) < 4:
            return None
        like_pattern = f"%{biggest}%"
        stmt = (
            select(ModelRow)
            .where(func.lower(ModelRow.name).like(like_pattern))
            .limit(100)
        )
        candidates = list((await session.execute(stmt)).scalars().all())

        best: ModelRow | None = None
        best_score: float = 0.0
        for cand in candidates:
            score = title_similarity(model.name, cand.name)
            if score < FUZZY_NAME_THRESHOLD:
                continue
            if not _param_bucket_match(model.parameters, cand.parameters):
                # Same name, different sizes (e.g. 7B vs 70B) — not a dupe.
                continue
            if score > best_score:
                best_score = score
                best = cand

        if best is not None:
            log.info(
                "model_dedup_match",
                strategy="name_fuzzy_params",
                score=round(best_score, 3),
                incoming=model.source_native_id,
                existing=str(best.id),
            )
        return best

    # ------------------------------------------------------------------
    # Merging
    # ------------------------------------------------------------------

    async def merge(
        self,
        session: AsyncSession,
        existing: ModelRow,
        new: Model,
    ) -> ModelRow:
        """Merge ``new`` into ``existing`` in place.

        Adds a non-primary :class:`ModelSourceLink` for ``new``'s
        source. Field promotion honours the
        :data:`_PREFER_OPENROUTER` and :data:`_PREFER_HUGGINGFACE`
        lanes so pricing always comes from OpenRouter and
        parameter / weights metadata always come from HuggingFace,
        regardless of which side merged into which.
        """
        prior_quality = existing.metadata_quality_score or 0.0

        new_platform = (
            new.source_platform.value
            if hasattr(new.source_platform, "value")
            else str(new.source_platform)
        )
        existing_platform = (
            existing.source_platform.value
            if hasattr(existing.source_platform, "value")
            else str(existing.source_platform)
        )

        # 1) Null backfill for the easy cases.
        for field in _NULL_BACKFILL_FIELDS:
            incoming = getattr(new, field, None)
            if incoming is None or incoming == "" or incoming == []:
                continue
            current = getattr(existing, field, None)
            if current is None or current == "" or current == []:
                setattr(existing, field, _to_orm_value(incoming))

        # 2) Repeated-field unions.
        for field in _UNION_FIELDS:
            incoming = getattr(new, field, None) or []
            current = getattr(existing, field, None) or []
            setattr(
                existing,
                field,
                _union_preserving_order(current, incoming),
            )

        # 3) Lane-specific field promotion. Pricing always wins from
        #    OpenRouter; parameters always win from HuggingFace.
        for field in _PREFER_OPENROUTER:
            incoming = getattr(new, field, None)
            if incoming is None:
                continue
            if new_platform == "openrouter":
                setattr(existing, field, _to_orm_value(incoming))
            elif existing_platform != "openrouter" and getattr(
                existing, field, None
            ) in (None, False, 0):
                setattr(existing, field, _to_orm_value(incoming))

        for field in _PREFER_HUGGINGFACE:
            incoming = getattr(new, field, None)
            if incoming is None:
                continue
            if new_platform == "huggingface":
                setattr(existing, field, _to_orm_value(incoming))
            elif existing_platform != "huggingface" and not getattr(
                existing, field, None
            ):
                setattr(existing, field, _to_orm_value(incoming))

        # 4) Creators — JSONB list of dicts; union on dump shape.
        new_creators = [c.model_dump(mode="json") for c in (new.creators or [])]
        existing.creators = _union_preserving_order(
            existing.creators or [], new_creators
        )

        # 5) Quality / popularity / freshness — keep the max.
        existing.metadata_quality_score = max(
            existing.metadata_quality_score or 0.0,
            new.metadata_quality_score or 0.0,
        )
        existing.popularity_score = max(
            existing.popularity_score or 0.0,
            new.popularity_score or 0.0,
        )
        existing.freshness_score = max(
            existing.freshness_score or 0.0,
            new.freshness_score or 0.0,
        )

        # 6) Source link upsert.
        link_stmt = (
            select(ModelSourceLink)
            .where(ModelSourceLink.source_platform == new_platform)
            .where(ModelSourceLink.source_native_id == new.source_native_id)
            .limit(1)
        )
        link = (await session.execute(link_stmt)).scalar_one_or_none()

        if link is None:
            link = ModelSourceLink(
                model_id=existing.id,
                source_platform=new_platform,
                source_native_id=new.source_native_id,
                source_url=str(new.source_url),
                is_primary=False,
            )
            session.add(link)
        else:
            link.source_url = str(new.source_url)
            if link.model_id != existing.id:
                link.merged_from = link.model_id
                link.model_id = existing.id
                # Demote on re-target — the existing canonical row
                # already has its own primary link, and the partial
                # unique ``uq_model_source_links_primary`` allows at
                # most one. If the incoming source deserves primary
                # status, the promotion branch below flips it back.
                link.is_primary = False

        # 7) Optional primary promotion on a clear quality lead.
        if _should_promote_to_primary(
            prior_quality,
            new.metadata_quality_score or 0.0,
        ):
            await self._reset_primary(session, existing.id)
            link.is_primary = True
            existing.source_platform = new_platform
            existing.source_native_id = new.source_native_id
            existing.source_url = str(new.source_url)
            log.info(
                "model_dedup_primary_promoted",
                model_id=str(existing.id),
                new_primary=new_platform,
            )

        await session.flush()
        return existing

    async def _reset_primary(
        self,
        session: AsyncSession,
        model_id: Any,
    ) -> None:
        stmt = (
            select(ModelSourceLink)
            .where(ModelSourceLink.model_id == model_id)
            .where(ModelSourceLink.is_primary.is_(True))
        )
        for link in (await session.execute(stmt)).scalars().all():
            link.is_primary = False
        await session.flush()


def _to_orm_value(value: Any) -> Any:
    """Strip Pydantic shells so the asyncpg binder gets plain Python values.

    ``HttpUrl`` is a Pydantic v2 type — it serialises to a string, but
    asyncpg's parameter binder doesn't know about it. Same for nested
    BaseModel instances which need ``.model_dump()`` so JSONB columns
    receive a primitive dict.
    """
    if value is None:
        return None
    # Pydantic v2 BaseModel — dump for JSONB columns.
    if hasattr(value, "model_dump"):
        return value.model_dump(mode="json")
    # HttpUrl + other Pydantic Url subtypes: coerce to str.
    if value.__class__.__name__ in {"HttpUrl", "AnyUrl", "Url"}:
        return str(value)
    return value


__all__ = [
    "FUZZY_NAME_THRESHOLD",
    "PARAM_BUCKET_RATIO",
    "PRIMARY_PROMOTION_DELTA",
    "ModelDeduplicator",
]
