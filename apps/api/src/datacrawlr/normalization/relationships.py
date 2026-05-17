"""Resolve canonical Dataset references into ``dataset_relationships`` rows.

The connector adapters land structural references on the canonical
:class:`~datacrawlr.models.dataset.Dataset` as raw identifier strings
(DOIs, URLs, paperswithcode ids). After the dataset has been upserted
into Postgres we run this resolver to turn those strings into typed
edges keyed by the canonical UUIDs of the rows they refer to.

Strategy:

    * **DOI cascade** — for each entry in ``derived_from`` or
      ``related_to``, look up a canonical row whose ``doi`` matches and
      emit an edge.
    * **Citation match** — if the canonical's ``citation`` string
      contains a known DOI, emit a ``cites`` edge.
    * **HF benchmark** — left as a no-op for now; the spec calls this
      out as low-priority and the necessary cross-reference table
      (paperswithcode → canonical) doesn't exist yet.

Unknown identifiers are dropped silently — they're noise from upstream
that we can't resolve into a node, so the graph just doesn't get the
edge.
"""

from __future__ import annotations

import re
import uuid
from collections.abc import Iterable

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from datacrawlr.db.repositories.relationship import RelationshipRepository
from datacrawlr.models.dataset import Dataset
from datacrawlr.models.enums import EdgeKind
from datacrawlr.models.orm import DatasetRow
from datacrawlr.utils.logger import get_logger

log = get_logger(__name__)


# Loose DOI matcher: ``10.xxxx/...``. The character class for the suffix
# is intentionally permissive — DOIs may contain almost any printable.
_DOI_PATTERN = re.compile(r"\b(10\.\d{4,9}/[^\s\"'<>]+)", re.IGNORECASE)


class RelationshipResolver:
    """Turn one freshly upserted dataset's references into typed edges."""

    def __init__(self, repo: RelationshipRepository | None = None) -> None:
        self._repo = repo or RelationshipRepository()

    async def resolve(
        self,
        session: AsyncSession,
        canonical: Dataset,
        source_row_id: uuid.UUID,
    ) -> int:
        """Write every edge we can derive for ``canonical``.

        Returns the number of edges written. Self-edges and DOIs that
        don't resolve to a known canonical row are silently dropped.
        """
        written = 0
        written += await self._resolve_derived(
            session, source_row_id, canonical.derived_from, kind=EdgeKind.DERIVED
        )
        written += await self._resolve_derived(
            session, source_row_id, canonical.related_to, kind=EdgeKind.SIMILAR
        )
        if canonical.citation:
            written += await self._resolve_citation_dois(
                session, source_row_id, canonical.citation
            )
        return written

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------

    async def _resolve_derived(
        self,
        session: AsyncSession,
        source_row_id: uuid.UUID,
        identifiers: Iterable[str],
        *,
        kind: EdgeKind,
    ) -> int:
        """Look each DOI-like identifier up and emit a ``kind`` edge.

        Identifiers that aren't DOIs (some Zenodo URLs, ad-hoc strings)
        are skipped silently — the graph isn't a place to surface
        unresolved upstream noise.
        """
        raw_dois = [self._extract_doi(identifier) for identifier in identifiers or []]
        dois: list[str] = [doi for doi in raw_dois if doi]
        if not dois:
            return 0
        targets = await _lookup_ids_by_dois(session, dois)
        if not targets:
            return 0
        written = 0
        for target_id in targets:
            if target_id == source_row_id:
                continue
            await self._repo.upsert(
                session,
                source_dataset_id=source_row_id,
                target_dataset_id=target_id,
                kind=kind,
                weight=1.0,
                discovered_via=f"doi-match:{kind.value}",
            )
            written += 1
        return written

    async def _resolve_citation_dois(
        self,
        session: AsyncSession,
        source_row_id: uuid.UUID,
        citation: str,
    ) -> int:
        """Scan a citation string for DOIs and emit ``cites`` edges."""
        dois = list({m.group(1) for m in _DOI_PATTERN.finditer(citation)})
        if not dois:
            return 0
        targets = await _lookup_ids_by_dois(session, dois)
        written = 0
        for target_id in targets:
            if target_id == source_row_id:
                continue
            await self._repo.upsert(
                session,
                source_dataset_id=source_row_id,
                target_dataset_id=target_id,
                kind=EdgeKind.CITES,
                weight=1.0,
                discovered_via="citation-doi",
            )
            written += 1
        return written

    @staticmethod
    def _extract_doi(identifier: str) -> str | None:
        """Best-effort DOI extractor for an unconstrained identifier string."""
        if not identifier:
            return None
        match = _DOI_PATTERN.search(identifier)
        return match.group(1).rstrip(".,;)") if match else None


async def _lookup_ids_by_dois(
    session: AsyncSession,
    dois: list[str],
) -> list[uuid.UUID]:
    """Return the canonical row IDs whose ``doi`` matches any of ``dois``."""
    if not dois:
        return []
    stmt = select(DatasetRow.id).where(DatasetRow.doi.in_(dois))
    return [row[0] for row in (await session.execute(stmt)).all()]


__all__ = ["RelationshipResolver"]
