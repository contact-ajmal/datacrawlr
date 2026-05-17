"""Explore-graph endpoint.

Two modes, selected by whether ``focus`` is set:

    * **Focus mode** — BFS outwards from the focus slug to ``depth``,
      capped at ``max_nodes``. Backed by a recursive CTE in the
      :class:`RelationshipRepository`, so the walk happens in one
      round-trip.
    * **Rail mode** — no focus: surface the top-N nodes globally
      (by popularity_score) plus whatever edges exist between them.
      That's the home-page network view.

Both modes return the same :class:`GraphResponse` shape so the frontend
renders identically.
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from datacrawlr.api.schemas.graph import GraphEdge, GraphNode, GraphResponse
from datacrawlr.db.repositories.dataset import DatasetRepository
from datacrawlr.db.repositories.relationship import RelationshipRepository
from datacrawlr.db.session import get_session
from datacrawlr.models.enums import Modality
from datacrawlr.models.orm import DatasetRelationshipRow, DatasetRow

router = APIRouter(prefix="/graph", tags=["graph"])


# Display-size band so a single hot dataset doesn't dwarf its neighbours
# in the force layout. Maps popularity_score (0-100) to a [_MIN, _MAX]
# integer.
_SIZE_MIN = 4
_SIZE_MAX = 28


@router.get(
    "/",
    response_model=GraphResponse,
    response_model_by_alias=True,
)
async def get_graph(
    focus: str | None = Query(None, description="Slug to center the graph on."),
    depth: int = Query(2, ge=1, le=3),
    max_nodes: int = Query(150, ge=10, le=500, alias="maxNodes"),
    session: AsyncSession = Depends(get_session),
) -> GraphResponse:
    """Return ``{nodes, edges}`` for the explore page."""
    if focus:
        return await _focused_graph(session, focus=focus, depth=depth, max_nodes=max_nodes)
    return await _global_graph(session, max_nodes=max_nodes)


# --------------------------------------------------------------------------
# Focus mode
# --------------------------------------------------------------------------


async def _focused_graph(
    session: AsyncSession,
    *,
    focus: str,
    depth: int,
    max_nodes: int,
) -> GraphResponse:
    anchor = await DatasetRepository().get_by_slug(session, focus)
    if anchor is None:
        raise HTTPException(status_code=404, detail="Dataset not found")

    node_ids, edges = await RelationshipRepository().bfs(
        session,
        anchor.id,
        depth=depth,
        max_nodes=max_nodes,
    )
    rows = await _hydrate_rows(session, node_ids)
    return GraphResponse(
        nodes=[_to_node(row) for row in rows],
        edges=[_to_edge(edge) for edge in edges],
    )


# --------------------------------------------------------------------------
# Rail mode (no focus)
# --------------------------------------------------------------------------


async def _global_graph(
    session: AsyncSession,
    *,
    max_nodes: int,
) -> GraphResponse:
    stmt = (
        select(DatasetRow)
        .order_by(DatasetRow.popularity_score.desc())
        .limit(max_nodes)
    )
    rows = list((await session.execute(stmt)).scalars().all())
    if not rows:
        return GraphResponse(nodes=[], edges=[])
    ids = [row.id for row in rows]
    edges = await RelationshipRepository().edges_between(session, ids)
    return GraphResponse(
        nodes=[_to_node(row) for row in rows],
        edges=[_to_edge(edge) for edge in edges],
    )


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------


async def _hydrate_rows(
    session: AsyncSession,
    ids: set[uuid.UUID],
) -> list[DatasetRow]:
    if not ids:
        return []
    stmt = select(DatasetRow).where(DatasetRow.id.in_(list(ids)))
    rows = list((await session.execute(stmt)).scalars().all())
    # Preserve a deterministic order so repeated requests look identical
    # in the layout — newest first is arbitrary but stable.
    return sorted(rows, key=lambda r: (r.popularity_score or 0.0), reverse=True)


def _to_node(row: DatasetRow) -> GraphNode:
    return GraphNode(
        id=str(row.id),
        slug=row.slug,
        label=row.name,
        modality=_coerce_modality(row.modality),
        size=_popularity_to_size(row.popularity_score or 0.0),
    )


def _coerce_modality(value: object) -> Modality:
    if isinstance(value, Modality):
        return value
    try:
        return Modality(str(value))
    except ValueError:
        return Modality.OTHER


def _popularity_to_size(popularity: float) -> int:
    """Map a 0-100 popularity into a display size in ``[_SIZE_MIN, _SIZE_MAX]``."""
    clamped = max(0.0, min(100.0, popularity)) / 100.0
    return round(_SIZE_MIN + clamped * (_SIZE_MAX - _SIZE_MIN))


def _to_edge(edge: DatasetRelationshipRow) -> GraphEdge:
    return GraphEdge(
        source=str(edge.source_dataset_id),
        target=str(edge.target_dataset_id),
        kind=edge.kind,
        weight=float(edge.weight or 1.0),
    )


__all__ = ["router"]
