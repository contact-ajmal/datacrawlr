"""BFS walker over the DOI citation graph.

The canonical store already records DOI references on every row
(``citation``, ``derived_from``, ``related_to``). This walker treats
those references as edges of a directed graph and tries to *resolve* the
neighbours — pulling fresh datasets into the store whenever a DOI
points at something we haven't indexed yet.

Algorithm:

    1. Start from a *seed set* of DOIs. Either:
        * the DOIs of a specific dataset (when ``seed_dataset_id`` is
          provided), or
        * every DOI we currently know about (when ``seed_dataset_id``
          is ``None``).
    2. BFS outward. For each DOI in the frontier, ask the
       :class:`DOIResolver` to fetch metadata. On success, route the
       canonical record through the normalize task and add a ``cites``
       edge between the seed row and the new row.
    3. Hop until ``depth`` or ``max_expansions`` is reached, whichever
       comes first.

Skip rules:
    * DOIs already in our store are not re-resolved; they're still
      added to the visited set so the BFS doesn't loop on them.
    * Self-edges are dropped on the relationship-write side
      (:class:`RelationshipRepository` already enforces this).
"""

from __future__ import annotations

import re
import uuid
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select

from datacrawlr.db.repositories.relationship import RelationshipRepository
from datacrawlr.db.session import get_sessionmaker
from datacrawlr.discovery.doi_resolver import DOIResolver
from datacrawlr.models.enums import EdgeKind
from datacrawlr.models.orm import DatasetRow
from datacrawlr.tasks.normalize import _normalize_inner
from datacrawlr.utils.logger import get_logger

log = get_logger(__name__)


_DOI_PATTERN = re.compile(r"\b(10\.\d{4,9}/[^\s\"'<>]+)", re.IGNORECASE)


@dataclass(frozen=True)
class WalkResult:
    """Counters surfaced back to the Celery task / CLI caller."""

    seeds: int = 0
    resolved: int = 0
    persisted: int = 0
    edges_written: int = 0
    skipped_already_known: int = 0
    failed: int = 0


class CitationGraph:
    """Resolve DOIs outward from a seed and persist whatever lands."""

    def __init__(
        self,
        resolver: DOIResolver | None = None,
        repo: RelationshipRepository | None = None,
        *,
        max_expansions: int = 200,
    ) -> None:
        self._resolver = resolver or DOIResolver()
        self._repo = repo or RelationshipRepository()
        self._max_expansions = max_expansions

    # ------------------------------------------------------------------
    # Public surface
    # ------------------------------------------------------------------

    async def expand(
        self,
        *,
        seed_dataset_id: uuid.UUID | None = None,
        seed_dois: Iterable[str] | None = None,
        depth: int = 1,
    ) -> WalkResult:
        """Run a bounded BFS from the seed dataset / DOI list.

        At least one of ``seed_dataset_id`` or ``seed_dois`` should be
        provided. When neither is, the walker uses *every* known DOI in
        the store as the seed — that's the form the weekly beat
        schedule invokes.
        """
        sm = get_sessionmaker()

        known_dois = await self._collect_known_dois(sm)
        result = WalkResult(seeds=0)

        # Determine the initial frontier.
        frontier: list[tuple[uuid.UUID | None, str]] = []
        async with sm() as session:
            if seed_dataset_id is not None:
                seed_row = await session.get(DatasetRow, seed_dataset_id)
                if seed_row is None:
                    return result
                for doi in self._row_references(seed_row):
                    frontier.append((seed_row.id, doi))
            if seed_dois:
                for doi in seed_dois:
                    cleaned = _normalise_doi(doi)
                    if cleaned:
                        frontier.append((None, cleaned))
            if seed_dataset_id is None and not seed_dois:
                # Global expansion: every row with at least one outbound
                # reference becomes a seed.
                stmt = select(DatasetRow).where(
                    (DatasetRow.derived_from != [])
                    | (DatasetRow.related_to != [])
                    | (DatasetRow.citation.is_not(None))
                )
                rows = list((await session.execute(stmt)).scalars().all())
                for row in rows:
                    for doi in self._row_references(row):
                        frontier.append((row.id, doi))

        result = WalkResult(seeds=len(frontier))
        visited: set[str] = set(known_dois)
        resolved_count = 0
        persisted_count = 0
        edges_written = 0
        skipped_known = 0
        failed = 0

        current_frontier = list(frontier)
        for hop in range(max(1, depth)):
            if not current_frontier:
                break
            next_frontier: list[tuple[uuid.UUID | None, str]] = []
            for source_id, doi in current_frontier:
                if resolved_count + persisted_count >= self._max_expansions:
                    log.info(
                        "citation_graph_budget_hit",
                        max_expansions=self._max_expansions,
                    )
                    return WalkResult(
                        seeds=result.seeds,
                        resolved=resolved_count,
                        persisted=persisted_count,
                        edges_written=edges_written,
                        skipped_already_known=skipped_known,
                        failed=failed,
                    )
                if doi in visited:
                    skipped_known += 1
                    continue
                visited.add(doi)
                raw = await self._resolver.resolve(doi)
                if raw is None:
                    failed += 1
                    continue
                resolved_count += 1
                new_row_id = await self._persist_and_edge(
                    sm, raw, source_id=source_id, doi=doi
                )
                if new_row_id is None:
                    continue
                persisted_count += 1
                edges_written += 1
                # Queue this new row's outbound references for the next hop.
                async with sm() as session:
                    fresh = await session.get(DatasetRow, new_row_id)
                    if fresh is not None:
                        for nested_doi in self._row_references(fresh):
                            if nested_doi not in visited:
                                next_frontier.append((new_row_id, nested_doi))
                log.info(
                    "citation_graph_resolved",
                    doi=doi,
                    new_row=str(new_row_id),
                    hop=hop,
                )
            current_frontier = next_frontier

        return WalkResult(
            seeds=result.seeds,
            resolved=resolved_count,
            persisted=persisted_count,
            edges_written=edges_written,
            skipped_already_known=skipped_known,
            failed=failed,
        )

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------

    @staticmethod
    def _row_references(row: DatasetRow) -> list[str]:
        """Pull every DOI we can spot in a row's outbound references."""
        out: list[str] = []
        seen: set[str] = set()
        for identifier in row.derived_from or []:
            doi = _normalise_doi(identifier)
            if doi and doi not in seen:
                seen.add(doi)
                out.append(doi)
        for identifier in row.related_to or []:
            doi = _normalise_doi(identifier)
            if doi and doi not in seen:
                seen.add(doi)
                out.append(doi)
        if row.citation:
            for match in _DOI_PATTERN.finditer(row.citation):
                doi = match.group(1).rstrip(".,;)")
                if doi not in seen:
                    seen.add(doi)
                    out.append(doi)
        # The row's own DOI is included so we can mark it visited.
        if row.doi:
            doi = _normalise_doi(row.doi)
            if doi and doi not in seen:
                seen.add(doi)
                # NB: not added to ``out`` — the row's own DOI isn't an
                # outbound reference.
        return out

    @staticmethod
    async def _collect_known_dois(sm: Any) -> set[str]:
        """Every DOI present on a canonical row today.

        Used as the visited set so we don't re-resolve datasets we
        already have. The query reads only the ``doi`` column to keep
        the round-trip cheap.
        """
        async with sm() as session:
            stmt = select(DatasetRow.doi).where(DatasetRow.doi.is_not(None))
            rows = (await session.execute(stmt)).all()
        out: set[str] = set()
        for row in rows:
            doi = _normalise_doi(row[0])
            if doi:
                out.add(doi)
        return out

    async def _persist_and_edge(
        self,
        sm: Any,
        raw: Any,
        *,
        source_id: uuid.UUID | None,
        doi: str,
    ) -> uuid.UUID | None:
        """Route the RawDataset through the normalize task synchronously
        (so we get the new row id back) and write the ``cites`` edge.

        We call the normalize *inner* function directly instead of
        ``.delay()``: a citation-graph walk is the caller's foreground
        concern — they want the new row visible immediately so the next
        BFS hop can fan out from it.
        """
        result = await _normalize_inner(raw.model_dump(mode="json"), raw.source_platform.value)
        if result.get("status") not in {"created", "updated"}:
            return None
        # The normalize task returns the dataset_id when successful.
        dataset_id_str = result.get("dataset_id")
        if not isinstance(dataset_id_str, str):
            return None
        new_id = uuid.UUID(dataset_id_str)
        if source_id is not None and source_id != new_id:
            async with sm() as session:
                await self._repo.upsert(
                    session,
                    source_dataset_id=source_id,
                    target_dataset_id=new_id,
                    kind=EdgeKind.CITES,
                    weight=1.0,
                    discovered_via=f"citation-graph:{doi}",
                )
                await session.commit()
        # Defensive: confirm the row exists before reporting the id.
        async with sm() as session:
            if await session.get(DatasetRow, new_id) is None:
                return None
        return new_id


# --------------------------------------------------------------------------
# Module helpers
# --------------------------------------------------------------------------


def _normalise_doi(raw: str | None) -> str | None:
    if not raw:
        return None
    text = raw.strip()
    if not text:
        return None
    for prefix in ("https://doi.org/", "http://doi.org/", "doi:", "DOI:"):
        if text.lower().startswith(prefix.lower()):
            text = text[len(prefix) :].strip()
            break
    match = _DOI_PATTERN.search(text)
    if match:
        return match.group(1).rstrip(".,;)")
    return None


__all__ = ["CitationGraph", "WalkResult"]
