"""Model ↔ Dataset link harvester.

Connects models in the catalog to the datasets they were trained or
fine-tuned on. Datacrawlr already owns the dataset graph; this pass
extends it with the model lineage edges that make "what was this
model trained on?" a single query.

The linker is NOT a :class:`ModelEnricher` — it doesn't transform
the model row. It writes to :class:`ModelDatasetLink` as a side
effect, so the orchestrating Celery task invokes it directly after
the in-row enrichment chain has finished.

Strategy (in order of confidence):

    1. **HF card fields** — :attr:`Model.trained_on_dataset_slugs`
       and :attr:`Model.finetuned_on_dataset_slugs` are populated by
       the HF adapter from ``cardData.datasets`` /
       ``cardData.finetuned_on``. These are explicit author-supplied
       links and land with ``confidence=0.95`` /
       ``source="hf-card"``.
    2. **README parse** — sweep :attr:`Model.long_description` for
       HuggingFace dataset URLs and "trained on X" prose. Matches
       against the canonical datasets table by fuzzy name and write
       links at ``confidence=0.6`` / ``source="readme-parse"``.

Per-link unique constraint ``(model_id, dataset_id, relation_kind)``
on the storage layer is what makes the harvester idempotent — a
re-run with the same inputs upserts the row in place rather than
duplicating.
"""

from __future__ import annotations

import re
import uuid
from typing import Any

from rapidfuzz import fuzz
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from datacrawlr.models.enums import ModelRelationKind
from datacrawlr.models.model_card import Model
from datacrawlr.models.orm import DatasetRow, ModelDatasetLink
from datacrawlr.utils.logger import get_logger

log = get_logger(__name__)


# Confidence tiers — pinned constants so the UI can colour-code by
# source without re-deriving thresholds on every render.
CONFIDENCE_CARD = 0.95
CONFIDENCE_README = 0.6

# Fuzzy match threshold for the README parser. Same scale as the
# dataset deduplicator's title threshold; intentionally a touch
# higher here because a false link pollutes the lineage graph more
# than a false dedup merge.
README_FUZZY_THRESHOLD = 0.85

# Cap the candidate set the README walker pulls into memory. The
# parser is best-effort — once we've considered a few hundred
# candidates the marginal hit rate falls off a cliff.
README_CANDIDATE_LIMIT = 500


# HuggingFace dataset URLs in markdown / plain text. Captures the
# "{org}/{name}" slug after the path prefix.
_HF_DATASET_URL_RE = re.compile(
    r"https?://huggingface\.co/datasets/([\w./\-]+?)(?=[\s)\]\"'>,]|$)",
    re.IGNORECASE,
)

# Free-form prose hits. Intentionally conservative — high recall here
# means high false-positive risk because anything matching ``trained
# on X`` becomes a dataset candidate. The fuzzy match against our
# canonical name list filters the long tail.
_PROSE_TRAINED_RE = re.compile(
    r"(?:trained|pretrained|pre-trained|fine[-\s]?tuned)\s+on\s+(?:the\s+)?"
    r"([A-Za-z0-9][\w\-./]{2,40}(?:\s+[A-Za-z0-9][\w\-./]{2,40})?)",
    re.IGNORECASE,
)


class ModelDatasetLinker:
    """Discover and persist links from a model to its training datasets.

    The linker is stateless — instantiate once at task startup, reuse
    across calls. Each :meth:`link` call opens no transactions of its
    own; the caller's session owns the commit.
    """

    name: str = "model_dataset_linker"
    priority: int = 80

    async def link(
        self,
        model: Model,
        session: AsyncSession,
        *,
        model_row_id: uuid.UUID | str | None = None,
    ) -> int:
        """Discover + persist links. Returns the count of links written.

        ``model_row_id`` is the canonical :class:`ModelRow.id`. We
        accept either a uuid or its string form for ergonomics; the
        Pydantic ``Model.model_id`` is a string in JSON mode.
        """
        if model_row_id is None:
            model_row_id = model.model_id
        if not isinstance(model_row_id, uuid.UUID):
            try:
                model_row_id = uuid.UUID(str(model_row_id))
            except ValueError:
                log.warning(
                    "linker_invalid_model_id",
                    slug=model.slug,
                    model_id=str(model_row_id),
                )
                return 0

        written = 0
        # 1) Author-supplied card lists. Two relation kinds, same
        #    confidence + source.
        written += await self._link_from_slugs(
            session,
            model_row_id,
            slugs=model.trained_on_dataset_slugs,
            relation=ModelRelationKind.TRAINED_ON,
            source="hf-card",
            confidence=CONFIDENCE_CARD,
        )
        written += await self._link_from_slugs(
            session,
            model_row_id,
            slugs=model.finetuned_on_dataset_slugs,
            relation=ModelRelationKind.FINETUNED_ON,
            source="hf-card",
            confidence=CONFIDENCE_CARD,
        )

        # 2) README scrape. Long descriptions are stored on
        #    :attr:`Model.long_description`; the HF adapter copies
        #    the README into that field already.
        readme = model.long_description or ""
        if readme:
            written += await self._link_from_readme(
                session,
                model_row_id,
                readme=readme,
            )

        if written:
            log.info(
                "model_dataset_linked",
                slug=model.slug,
                links_written=written,
            )
        return written

    # ------------------------------------------------------------------
    # Card-list path
    # ------------------------------------------------------------------

    async def _link_from_slugs(
        self,
        session: AsyncSession,
        model_id: uuid.UUID,
        *,
        slugs: list[str],
        relation: ModelRelationKind,
        source: str,
        confidence: float,
    ) -> int:
        """Walk ``slugs``, resolve each to a DatasetRow, upsert a link."""
        if not slugs:
            return 0

        # Build the lookup variants once — HF entries are usually
        # ``"org/name"`` or just ``"name"``; our canonical slug is
        # ``"hf-org-name"``. Either form should match.
        candidates: dict[str, str] = {}
        for raw in slugs:
            if not isinstance(raw, str):
                continue
            for variant in _slug_variants(raw):
                candidates[variant] = raw

        if not candidates:
            return 0

        stmt = select(DatasetRow).where(DatasetRow.slug.in_(list(candidates)))
        rows = list((await session.execute(stmt)).scalars().all())
        by_slug = {row.slug: row for row in rows}

        written = 0
        for resolved_slug, original in candidates.items():
            row = by_slug.get(resolved_slug)
            if row is None:
                log.debug(
                    "linker_card_slug_unresolved",
                    model_id=str(model_id),
                    slug=original,
                    relation=relation.value,
                )
                continue
            if await self._upsert_link(
                session,
                model_id=model_id,
                dataset_id=row.id,
                relation=relation,
                source=source,
                confidence=confidence,
            ):
                written += 1
        return written

    # ------------------------------------------------------------------
    # README path
    # ------------------------------------------------------------------

    async def _link_from_readme(
        self,
        session: AsyncSession,
        model_id: uuid.UUID,
        *,
        readme: str,
    ) -> int:
        """Parse the README for HF dataset URLs + "trained on X" prose."""
        # 1) Explicit HF dataset URL hits — high confidence, slug-resolved.
        url_slugs: set[str] = set()
        for match in _HF_DATASET_URL_RE.finditer(readme):
            captured = match.group(1).strip().rstrip(".,;:)")
            if not captured:
                continue
            url_slugs.update(_slug_variants(captured))

        prose_terms: set[str] = set()
        for match in _PROSE_TRAINED_RE.finditer(readme):
            term = match.group(1).strip()
            if 3 <= len(term) <= 120:
                prose_terms.add(term)

        if not url_slugs and not prose_terms:
            return 0

        # Fetch the candidate dataset rows in one query.
        candidate_slugs = list(url_slugs)
        url_rows: dict[str, DatasetRow] = {}
        if candidate_slugs:
            stmt = select(DatasetRow).where(
                DatasetRow.slug.in_(candidate_slugs)
            )
            for row in (await session.execute(stmt)).scalars().all():
                url_rows[row.slug] = row

        written = 0

        # 1a) Persist URL-derived links — these still go in at
        #    README confidence because the README context isn't as
        #    structured as cardData.datasets.
        for row in url_rows.values():
            if await self._upsert_link(
                session,
                model_id=model_id,
                dataset_id=row.id,
                relation=ModelRelationKind.TRAINED_ON,
                source="readme-parse",
                confidence=CONFIDENCE_README,
            ):
                written += 1

        if not prose_terms:
            return written

        # 2) Prose fuzzy-match against our dataset name list.
        #
        # Strategy: narrow on the database side using the longest
        # token in the term (ILIKE %<token>%), then fuzzy-rank the
        # narrowed set in Python. Pure SELECT-then-fuzzy doesn't
        # scale once the catalogue is large — a fixed-size LIMIT
        # would miss the actual match.
        matched_dataset_ids: set[uuid.UUID] = set()
        for term in prose_terms:
            best_row = await self._best_fuzzy_match_for_term(session, term)
            if best_row is None:
                continue
            if best_row[0] in matched_dataset_ids:
                continue
            matched_dataset_ids.add(best_row[0])
            if await self._upsert_link(
                session,
                model_id=model_id,
                dataset_id=best_row[0],
                relation=ModelRelationKind.TRAINED_ON,
                source="readme-parse",
                confidence=CONFIDENCE_README,
            ):
                written += 1

        return written

    async def _best_fuzzy_match_for_term(
        self,
        session: AsyncSession,
        term: str,
    ) -> tuple[uuid.UUID, str, str] | None:
        """Narrow candidates via ILIKE on the longest token, then rank."""
        tokens = [t for t in re.split(r"[\s\-./]+", term) if len(t) >= 4]
        if not tokens:
            return None
        anchor = max(tokens, key=len)
        like = f"%{anchor.lower()}%"
        stmt = (
            select(DatasetRow.id, DatasetRow.slug, DatasetRow.name)
            .where(DatasetRow.name.is_not(None))
            .where(func.lower(DatasetRow.name).like(like))
            .limit(README_CANDIDATE_LIMIT)
        )
        candidates = list((await session.execute(stmt)).all())
        if not candidates:
            return None
        return _best_fuzzy_match(term, candidates)

    # ------------------------------------------------------------------
    # Upsert
    # ------------------------------------------------------------------

    async def _upsert_link(
        self,
        session: AsyncSession,
        *,
        model_id: uuid.UUID,
        dataset_id: uuid.UUID,
        relation: ModelRelationKind,
        source: str,
        confidence: float,
    ) -> bool:
        """Insert or refresh one ``ModelDatasetLink`` row.

        Returns ``True`` when the row was newly created or its
        confidence increased; ``False`` when it was already present
        at equal-or-higher confidence (so the caller doesn't
        over-count its write tally).
        """
        existing_stmt = (
            select(ModelDatasetLink)
            .where(ModelDatasetLink.model_id == model_id)
            .where(ModelDatasetLink.dataset_id == dataset_id)
            .where(ModelDatasetLink.relation_kind == relation)
            .limit(1)
        )
        existing = (await session.execute(existing_stmt)).scalar_one_or_none()
        if existing is None:
            session.add(
                ModelDatasetLink(
                    model_id=model_id,
                    dataset_id=dataset_id,
                    relation_kind=relation,
                    confidence=confidence,
                    source=source,
                )
            )
            await session.flush()
            return True
        if confidence > (existing.confidence or 0.0):
            existing.confidence = confidence
            existing.source = source
            await session.flush()
            return True
        return False


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------


def _slug_variants(raw: str) -> set[str]:
    """Generate plausible canonical-slug forms for an HF dataset id.

    Accepts ``"wikitext"``, ``"openwebtext/openwebtext"``,
    ``"the-pile"`` etc. Returns the set we'd query the slug column
    with: the input verbatim plus our HF-prefixed canonical form.
    """
    out: set[str] = set()
    cleaned = raw.strip().strip("\"'")
    if not cleaned:
        return out
    # Drop a leading ``datasets/`` prefix HF URLs sometimes survive with.
    if cleaned.lower().startswith("datasets/"):
        cleaned = cleaned[len("datasets/") :]
    out.add(cleaned.lower())
    # Our HF dataset adapter slugs as ``hf-{repo_id_lower}`` with
    # ``/`` → ``-``. Mirror that exactly.
    hf_form = "hf-" + cleaned.replace("/", "-").lower()
    out.add(hf_form)
    return out


def _best_fuzzy_match(
    term: str,
    candidates: list[Any],
) -> tuple[uuid.UUID, str, str] | None:
    """Pick the highest-scoring candidate above the threshold.

    ``candidates`` is the result of ``SELECT id, slug, name FROM datasets``.
    """
    needle = term.lower()
    best_score = 0.0
    best_row: tuple[uuid.UUID, str, str] | None = None
    for cand in candidates:
        dataset_id, slug, name = cand
        if not name:
            continue
        score = fuzz.token_sort_ratio(needle, name.lower()) / 100.0
        if score >= README_FUZZY_THRESHOLD and score > best_score:
            best_score = score
            best_row = (dataset_id, slug, name)
    return best_row


__all__ = [
    "CONFIDENCE_CARD",
    "CONFIDENCE_README",
    "README_FUZZY_THRESHOLD",
    "ModelDatasetLinker",
]
