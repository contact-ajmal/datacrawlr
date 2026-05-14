"""Cross-source deduplication.

The same dataset frequently appears on multiple platforms — a Zenodo
record cross-listed on HuggingFace, a Kaggle re-upload of an OpenML
benchmark, a CommonCrawl mirror of an arXiv corpus. The connector layer
treats each as a separate ``RawDataset``; the dedup layer collapses them
back into one canonical row with multiple :class:`DatasetSourceLink`
associations.

Public surface:

    Deduplicator.find_match(session, dataset) -> DatasetRow | None
        Cheapest-first cascade: DOI → checksum → exact title+creator →
        fuzzy title + modality + creator. Returns the canonical row if a
        confident match exists, ``None`` otherwise.

    Deduplicator.merge(session, existing, new, source_platform, ...) -> DatasetRow
        Promote field-by-field from ``new`` into ``existing`` using
        "prefer non-null, prefer higher-quality source", union the
        repeated fields (tags, creators, related_identifiers), and add a
        non-primary :class:`DatasetSourceLink` for the new source. The
        primary source stays put unless ``new`` is materially higher
        quality (see :func:`_should_promote_to_primary`).

Both methods are intentionally side-effect-light: ``find_match`` does
not write; ``merge`` only writes to the supplied session and leaves the
commit to the caller.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Any

from rapidfuzz import fuzz
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from datacrawlr.models.dataset import Dataset
from datacrawlr.models.orm import DatasetRow, DatasetSourceLink
from datacrawlr.utils.logger import get_logger

log = get_logger(__name__)

# --------------------------------------------------------------------------
# Tunables
# --------------------------------------------------------------------------

#: Fuzzy match threshold — token-sort ratio above this (combined with same
#: modality + same primary creator) is treated as a confident dupe.
FUZZY_TITLE_THRESHOLD: float = 0.92

#: Quality-score gap that justifies re-promoting a secondary source to
#: primary during a merge. A 10-point lead is enough; smaller is noise.
PRIMARY_PROMOTION_DELTA: float = 10.0

#: Fields where we promote a non-null incoming value over a null on
#: ``existing``. Quality-score-weighted fields go through
#: :func:`_pick_higher_quality_field` instead.
_NULL_BACKFILL_FIELDS: tuple[str, ...] = (
    "long_description",
    "license",
    "license_type",
    "license_intelligence",
    "citation",
    "doi",
    "organization",
    "download_url",
    "version",
    "update_frequency",
    "checksum",
    "size_bytes",
    "num_files",
    "num_rows",
    "schema",
    "created_at",
    "updated_at",
    "ai_summary",
    "ai_insights",
)

#: Repeated fields merged via set-union (preserving order on ``existing``).
_UNION_FIELDS: tuple[str, ...] = (
    "tags",
    "domain",
    "file_formats",
    "language",
    "derived_from",
    "related_to",
)


# --------------------------------------------------------------------------
# Pure helpers (no DB / no I/O — easy to unit-test)
# --------------------------------------------------------------------------


_PUNCT_RE = re.compile(r"[^\w\s]+", flags=re.UNICODE)
_WS_RE = re.compile(r"\s+")


def normalize_title(name: str) -> str:
    """Lowercase, strip punctuation, collapse whitespace.

    Unicode-normalised (NFKD) so "café" and "cafe" both fold to "cafe"
    after diacritic stripping.
    """
    folded = unicodedata.normalize("NFKD", name or "")
    folded = folded.encode("ascii", "ignore").decode("ascii")
    folded = folded.lower()
    folded = _PUNCT_RE.sub(" ", folded)
    folded = _WS_RE.sub(" ", folded).strip()
    return folded


def title_similarity(a: str, b: str) -> float:
    """Return a 0..1 token-sort ratio between two titles."""
    if not a or not b:
        return 0.0
    return fuzz.token_sort_ratio(normalize_title(a), normalize_title(b)) / 100.0


def primary_creator_name(creators: list[Any] | None) -> str | None:
    """Pull the first creator's display name from either ORM/list-of-dicts
    or Pydantic Creator objects."""
    if not creators:
        return None
    first = creators[0]
    if isinstance(first, dict):
        return first.get("name") or first.get("given_name")
    name = getattr(first, "name", None)
    return name


def _union_preserving_order(left: list[Any] | None, right: list[Any] | None) -> list[Any]:
    """Merge two lists keeping ``left`` order, then appending unseen
    members of ``right``."""
    seen: set[Any] = set()
    out: list[Any] = []
    for item in (*(left or ()), *(right or ())):
        key = _hashable(item)
        if key in seen:
            continue
        seen.add(key)
        out.append(item)
    return out


def _hashable(item: Any) -> Any:
    """Convert dicts/lists to a hashable representation for de-dup."""
    if isinstance(item, dict):
        return tuple(sorted(item.items(), key=lambda kv: kv[0]))
    if isinstance(item, list):
        return tuple(_hashable(x) for x in item)
    return item


def _should_promote_to_primary(
    existing_quality: float,
    incoming_quality: float,
) -> bool:
    """Re-promote a secondary source to primary only if the incoming
    metadata's quality score beats the current primary by ``PRIMARY_PROMOTION_DELTA``."""
    return incoming_quality - existing_quality >= PRIMARY_PROMOTION_DELTA


# --------------------------------------------------------------------------
# Deduplicator
# --------------------------------------------------------------------------


class Deduplicator:
    """Resolve cross-platform duplicates against the canonical store."""

    # ------------------------------------------------------------------
    # Matching
    # ------------------------------------------------------------------

    async def find_match(
        self,
        session: AsyncSession,
        dataset: Dataset,
    ) -> DatasetRow | None:
        """Return the existing canonical row matching ``dataset``, if any.

        Cascade (cheapest, highest confidence first):

            1. DOI exact match
            2. Checksum exact match
            3. Normalized-title + primary-creator-name exact match
            4. Fuzzy title (>= ``FUZZY_TITLE_THRESHOLD``) + same modality
               + same primary creator
        """
        # ---- 1. DOI ----------------------------------------------------
        if dataset.doi:
            stmt = select(DatasetRow).where(DatasetRow.doi == dataset.doi).limit(1)
            row = (await session.execute(stmt)).scalar_one_or_none()
            if row is not None:
                log.info(
                    "dedup_match",
                    strategy="doi",
                    incoming=dataset.source_native_id,
                    existing=str(row.id),
                )
                return row

        # ---- 2. Checksum ----------------------------------------------
        if dataset.checksum:
            stmt = select(DatasetRow).where(DatasetRow.checksum == dataset.checksum).limit(1)
            row = (await session.execute(stmt)).scalar_one_or_none()
            if row is not None:
                log.info(
                    "dedup_match",
                    strategy="checksum",
                    incoming=dataset.source_native_id,
                    existing=str(row.id),
                )
                return row

        # ---- 3 + 4: Title-based ---------------------------------------
        creator = primary_creator_name(dataset.creators)
        if not creator:
            return None

        norm_title = normalize_title(dataset.name)
        if not norm_title:
            return None

        # Narrow the candidate set with a cheap SQL filter so we don't
        # pull every row into Python. ``LOWER(name) LIKE '%<token>%'`` on
        # the longest title token tends to keep recall high while
        # collapsing the working set to dozens of rows even on a large
        # database. Index-friendly: relies on the existing FTS GIN
        # introduced in revision b1a2c3d4e5f6.
        biggest_token = max(norm_title.split(), key=len, default="")
        if len(biggest_token) < 4:
            # Title is too short for a confident fuzzy match — bail.
            return None
        like_pattern = f"%{biggest_token}%"

        stmt = (
            select(DatasetRow)
            .where(DatasetRow.modality == dataset.modality)
            .where(func.lower(DatasetRow.name).like(like_pattern))
            .limit(200)
        )
        candidates = list((await session.execute(stmt)).scalars().all())

        best_row: DatasetRow | None = None
        best_score: float = 0.0

        for cand in candidates:
            cand_creator = primary_creator_name(cand.creators)
            if not cand_creator or cand_creator.lower() != creator.lower():
                continue

            cand_norm = normalize_title(cand.name)
            # 3. Exact normalized title — strong confidence.
            if cand_norm == norm_title:
                log.info(
                    "dedup_match",
                    strategy="title_exact",
                    incoming=dataset.source_native_id,
                    existing=str(cand.id),
                )
                return cand

            # 4. Fuzzy title within threshold.
            score = title_similarity(dataset.name, cand.name)
            if score >= FUZZY_TITLE_THRESHOLD and score > best_score:
                best_score = score
                best_row = cand

        if best_row is not None:
            log.info(
                "dedup_match",
                strategy="title_fuzzy",
                score=round(best_score, 3),
                incoming=dataset.source_native_id,
                existing=str(best_row.id),
            )
            return best_row

        return None

    # ------------------------------------------------------------------
    # Merging
    # ------------------------------------------------------------------

    async def merge(
        self,
        session: AsyncSession,
        existing: DatasetRow,
        new: Dataset,
    ) -> DatasetRow:
        """Merge ``new`` into ``existing`` in place.

        Adds a non-primary :class:`DatasetSourceLink` for ``new``'s
        source, backfills null fields on ``existing`` from ``new``,
        unions repeated-list fields, and optionally promotes ``new``'s
        source to primary if its quality score outclasses the current
        primary by :data:`PRIMARY_PROMOTION_DELTA`.

        Does **not** commit. Caller owns the transaction.
        """
        # Snapshot the existing primary's quality before step 3's max
        # overwrites it; step 5's promotion check needs the *pre-merge*
        # delta, not the post-merge max.
        prior_existing_quality = existing.metadata_quality_score or 0.0

        # 1) Field-level promotion for nullable scalars + JSON fields.
        for field in _NULL_BACKFILL_FIELDS:
            incoming = getattr(new, field, None)
            if incoming is None or incoming == "" or incoming == []:
                continue
            current = getattr(existing, field, None)
            if current is None or current == "" or current == []:
                setattr(existing, field, incoming)

        # 2) Repeated-field unions.
        for field in _UNION_FIELDS:
            incoming = getattr(new, field, None) or []
            current = getattr(existing, field, None) or []
            setattr(existing, field, _union_preserving_order(current, incoming))

        # Creators are list[BaseModel]; the ORM stores them as JSONB list
        # of dicts. Dump to dicts before union so equality / hashing work.
        new_creators = [c.model_dump(mode="json") for c in (new.creators or [])]
        existing_creators = existing.creators or []
        existing.creators = _union_preserving_order(existing_creators, new_creators)

        # 3) Quality scores: keep the max (we're claiming the union, not
        # any one source's view).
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

        # 4) Add the new source link. UPSERT semantics — if the same
        # source pair already linked here, just refresh discovered_at.
        existing_link_stmt = (
            select(DatasetSourceLink)
            .where(DatasetSourceLink.source_platform == new.source_platform)
            .where(DatasetSourceLink.source_native_id == new.source_native_id)
            .limit(1)
        )
        link = (await session.execute(existing_link_stmt)).scalar_one_or_none()

        if link is None:
            link = DatasetSourceLink(
                dataset_id=existing.id,
                source_platform=new.source_platform,
                source_native_id=new.source_native_id,
                source_url=str(new.source_url),
                is_primary=False,
            )
            session.add(link)
        else:
            link.source_url = str(new.source_url)
            if link.dataset_id != existing.id:
                # The link previously belonged to a different canonical
                # row — record provenance and re-target.
                link.merged_from = link.dataset_id
                link.dataset_id = existing.id

        # 5) Optional primary promotion — uses the pre-merge baseline.
        if _should_promote_to_primary(
            prior_existing_quality,
            new.metadata_quality_score or 0.0,
        ):
            await self._reset_primary(session, existing.id)
            link.is_primary = True
            existing.source_platform = new.source_platform
            existing.source_native_id = new.source_native_id
            existing.source_url = str(new.source_url)
            log.info(
                "dedup_primary_promoted",
                dataset_id=str(existing.id),
                new_primary=new.source_platform,
            )

        await session.flush()
        return existing

    async def _reset_primary(
        self,
        session: AsyncSession,
        dataset_id: Any,
    ) -> None:
        """Clear ``is_primary`` on all current links for ``dataset_id``.

        Called before promoting a new link to primary; keeps the partial
        unique index ``uq_dataset_source_links_primary`` happy.
        """
        stmt = (
            select(DatasetSourceLink)
            .where(DatasetSourceLink.dataset_id == dataset_id)
            .where(DatasetSourceLink.is_primary.is_(True))
        )
        for link in (await session.execute(stmt)).scalars().all():
            link.is_primary = False
        await session.flush()


__all__ = [
    "FUZZY_TITLE_THRESHOLD",
    "PRIMARY_PROMOTION_DELTA",
    "Deduplicator",
    "normalize_title",
    "primary_creator_name",
    "title_similarity",
]
