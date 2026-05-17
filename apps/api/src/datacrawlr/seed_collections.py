"""Seed data for curators + collections.

Mirrors the marketing-page mock fixtures (``apps/web/lib/mock-data.ts``)
but with one important difference: each collection no longer points at
hand-authored mock slugs. Instead it carries a :class:`CollectionSpec`
describing how to populate its dataset list from the *live* indexed
corpus — typically "top-N by popularity in modality X" with an optional
tag filter.

Run via ``datacrawlr seed-collections``. Idempotent: re-running upserts
curators by slug, upserts collections by slug, and replaces each
collection's dataset list. Safe to invoke on every deploy.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from datacrawlr.db.repositories.collection import CollectionRepository
from datacrawlr.models.enums import Modality
from datacrawlr.models.orm import (
    CollectionRow,
    CuratorRow,
    DatasetRow,
)


@dataclass(frozen=True)
class CuratorSpec:
    slug: str
    name: str
    bio: str
    avatar_url: str | None = None


@dataclass(frozen=True)
class CollectionSpec:
    """One collection plus the recipe for filling it from live data.

    ``modality`` is the primary filter; ``tag_keywords`` further narrows
    by case-insensitive substring against any of the dataset's tags or
    its name. ``size`` caps the resulting list — collections are meant
    to feel curated, not exhaustive.
    """

    slug: str
    title: str
    description: str
    tag: str
    note: str
    curator_slug: str
    modality: Modality | None = None
    tag_keywords: tuple[str, ...] = ()
    size: int = 8


CURATORS: tuple[CuratorSpec, ...] = (
    CuratorSpec(
        slug="maya-chen",
        name="Maya Chen",
        bio=(
            "ML platform engineer, ex-Google Research. Cares more about data "
            "than parameters; runs eval suites for fun."
        ),
    ),
    CuratorSpec(
        slug="diego-romero",
        name="Diego Romero",
        bio=(
            "Researcher at TUM working on foundation models for science. "
            "Author of two of the OpenWebMath follow-up papers."
        ),
    ),
    CuratorSpec(
        slug="priya-nair",
        name="Priya Nair",
        bio=(
            "Senior data scientist at a healthcare startup. Has trained more "
            "medical models than is reasonable, broken at least three."
        ),
    ),
    CuratorSpec(
        slug="sam-voss",
        name="Sam Voss",
        bio=(
            "Time series forecasting at a quant fund. Maintains "
            "FlightDelay-Decade and the AudioSet re-cleaning toolchain."
        ),
    ),
    CuratorSpec(
        slug="pavel-iyer",
        name="Pavel Iyer",
        bio=(
            "Audio ML engineer, former member of the AudioSet team. "
            "Believes most audio benchmarks lie about SNR."
        ),
    ),
)


COLLECTIONS: tuple[CollectionSpec, ...] = (
    CollectionSpec(
        slug="best-nlp-fine-tuning",
        title="Best NLP datasets for fine-tuning",
        description=(
            "What we actually pick when we need to teach a model a new "
            "domain in a few hours."
        ),
        tag="NLP",
        curator_slug="maya-chen",
        modality=Modality.TEXT,
        size=8,
        note=(
            "## Why this list\n\n"
            "After running ~40 fine-tuning experiments across two teams, "
            "these are the corpora I keep coming back to. The shared "
            "property: each one has *enough internal structure* that a "
            "model can learn patterns without overfitting to surface "
            "artifacts.\n\n"
            "## How to read it\n\n"
            "Start at the top. The picks ranked by popularity reflect "
            "what the community is actually shipping with this quarter."
        ),
    ),
    CollectionSpec(
        slug="computer-vision-essentials",
        title="Computer vision under 1GB",
        description=(
            "Vision corpora small enough to fit on a laptop, useful enough "
            "to ship something with."
        ),
        tag="Computer Vision",
        curator_slug="diego-romero",
        modality=Modality.IMAGE,
        size=6,
        note=(
            "## A note on \"under 1GB\"\n\n"
            "Strict under-1GB image datasets are vanishingly rare in 2026 "
            "— the field has moved toward foundation-scale corpora that "
            "don't fit on a workstation, let alone a laptop. The picks "
            "below are the smallest-and-shippable shortlist."
        ),
    ),
    CollectionSpec(
        slug="privacy-safe-medical",
        title="Privacy-safe medical datasets",
        description=(
            "Medical-domain corpora where the PHI risk is either zero or "
            "genuinely engineered out."
        ),
        tag="Medical",
        curator_slug="priya-nair",
        modality=None,
        tag_keywords=("medical", "health", "clinical"),
        size=6,
        note=(
            "## Why \"privacy-safe\" needs scare quotes\n\n"
            "Most \"de-identified\" medical datasets I've audited still "
            "leak. So when I say \"privacy-safe,\" I mean *engineered to "
            "be private from the start* — synthetic, or aggressively "
            "de-identified with documented methodology."
        ),
    ),
    CollectionSpec(
        slug="time-series-forecasting",
        title="Time series for forecasting",
        description=(
            "Real-world signals with enough history to actually train a "
            "model on."
        ),
        tag="Time Series",
        curator_slug="sam-voss",
        modality=Modality.TIME_SERIES,
        size=6,
        note=(
            "## What makes a good time-series dataset\n\n"
            "Three things, in order of importance: enough history to "
            "capture seasonality, clean timestamps with a documented "
            "timezone, an exogenous covariate or two."
        ),
    ),
    CollectionSpec(
        slug="multilingual-benchmarks",
        title="Multilingual benchmarks",
        description=(
            "Cross-lingual corpora that aren't just English with a "
            "translation layer bolted on."
        ),
        tag="Multilingual",
        curator_slug="maya-chen",
        modality=Modality.TEXT,
        tag_keywords=("multilingual", "translation", "language"),
        size=6,
        note=(
            "## The \"but does it work in Hindi?\" test\n\n"
            "Most multilingual benchmarks are English with translations. "
            "That's not the same thing as being trained on, evaluated "
            "on, or even *competent* at low-resource languages."
        ),
    ),
    CollectionSpec(
        slug="audio-that-doesnt-suck",
        title="Audio datasets that don't suck",
        description=(
            "Audio corpora where the labels are correct, the SNR is "
            "documented, and the licensing is clear."
        ),
        tag="Audio",
        curator_slug="pavel-iyer",
        modality=Modality.AUDIO,
        size=6,
        note=(
            "## A confession\n\n"
            "Audio benchmarks are full of noisy labels and undocumented "
            "SNR. The picks below all have clear provenance, even if a "
            "few of them I co-maintain."
        ),
    ),
)


# --------------------------------------------------------------------------
# Seeding
# --------------------------------------------------------------------------


async def seed(session: AsyncSession) -> dict[str, int]:
    """Upsert every curator + collection. Returns ``{curators, collections, datasets}``.

    Two-phase: curators first so the FK lookups during collection upsert
    are guaranteed to resolve. The dataset list is *replaced* every run,
    so re-running picks up freshly indexed rows.
    """
    curator_ids: dict[str, uuid.UUID] = {}
    for curator_spec in CURATORS:
        existing = await _get_curator_by_slug(session, curator_spec.slug)
        if existing is None:
            row = CuratorRow(
                slug=curator_spec.slug,
                name=curator_spec.name,
                bio=curator_spec.bio,
                avatar_url=curator_spec.avatar_url,
            )
            session.add(row)
            await session.flush()
            curator_ids[curator_spec.slug] = row.id
        else:
            existing.name = curator_spec.name
            existing.bio = curator_spec.bio
            existing.avatar_url = curator_spec.avatar_url
            curator_ids[curator_spec.slug] = existing.id
    await session.flush()

    repo = CollectionRepository()
    written_datasets = 0
    for collection_spec in COLLECTIONS:
        curator_id = curator_ids[collection_spec.curator_slug]
        collection = await repo.get_by_slug(session, collection_spec.slug)
        if collection is None:
            collection = CollectionRow(
                slug=collection_spec.slug,
                title=collection_spec.title,
                description=collection_spec.description,
                tag=collection_spec.tag,
                note=collection_spec.note,
                curator_id=curator_id,
            )
            session.add(collection)
            await session.flush()
        else:
            collection.title = collection_spec.title
            collection.description = collection_spec.description
            collection.tag = collection_spec.tag
            collection.note = collection_spec.note
            collection.curator_id = curator_id
        await session.flush()

        dataset_ids = await _pick_datasets(session, collection_spec)
        written_datasets += await repo.replace_datasets(
            session, collection.id, dataset_ids
        )

    await session.commit()
    return {
        "curators": len(CURATORS),
        "collections": len(COLLECTIONS),
        "datasets": written_datasets,
    }


# --------------------------------------------------------------------------
# Internals
# --------------------------------------------------------------------------


async def _get_curator_by_slug(
    session: AsyncSession, slug: str
) -> CuratorRow | None:
    stmt = select(CuratorRow).where(CuratorRow.slug == slug).limit(1)
    return (await session.execute(stmt)).scalar_one_or_none()


async def _pick_datasets(
    session: AsyncSession, spec: CollectionSpec
) -> list[uuid.UUID]:
    """Choose the top-N datasets that satisfy the spec's filters.

    Ranks by popularity_score desc. Tag keywords match against the
    dataset's tag array (case-insensitive ANY) and its name.
    """
    from sqlalchemy import func, or_

    stmt = select(DatasetRow.id).order_by(DatasetRow.popularity_score.desc())
    if spec.modality is not None:
        stmt = stmt.where(DatasetRow.modality == spec.modality.value)
    if spec.tag_keywords:
        clauses: list[Any] = []
        for keyword in spec.tag_keywords:
            kw_lower = keyword.lower()
            clauses.append(func.lower(DatasetRow.name).contains(kw_lower))
            # Postgres ARRAY contains a tag whose lower-cased form
            # matches the keyword — array_to_string + ILIKE keeps it
            # portable across pg versions without unnest gymnastics.
            clauses.append(
                func.lower(func.array_to_string(DatasetRow.tags, ",")).contains(kw_lower)
            )
        stmt = stmt.where(or_(*clauses))
    stmt = stmt.limit(spec.size)
    return [row[0] for row in (await session.execute(stmt)).all()]


__all__ = [
    "COLLECTIONS",
    "CURATORS",
    "CollectionSpec",
    "CuratorSpec",
    "seed",
]
