"""Wire shapes for the explore-graph endpoint.

Mirrors ``apps/web/lib/types.ts::{GraphNode, GraphEdge}`` exactly, with
camelCase aliases applied by the shared :func:`_camel_config`. ``id`` is
the canonical dataset UUID rendered as a string (matches what the
frontend's force layout uses as a node key).
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict
from pydantic.alias_generators import to_camel

from datacrawlr.models.enums import EdgeKind, Modality


def _camel_config() -> ConfigDict:
    return ConfigDict(
        alias_generator=to_camel,
        populate_by_name=True,
        from_attributes=True,
    )


class GraphNode(BaseModel):
    """A single node on the explore graph.

    ``size`` is a display-sized scalar (0-30 by convention; the
    frontend's d3-force layout reads it directly), derived from
    ``popularity_score`` so visually-prominent nodes correspond to
    interesting datasets.
    """

    model_config = _camel_config()

    id: str
    slug: str
    label: str
    modality: Modality
    size: int = 6


class GraphEdge(BaseModel):
    """One directed relationship between two nodes."""

    model_config = _camel_config()

    source: str
    target: str
    kind: EdgeKind
    weight: float = 1.0


class GraphResponse(BaseModel):
    model_config = _camel_config()

    nodes: list[GraphNode]
    edges: list[GraphEdge]


__all__ = ["GraphEdge", "GraphNode", "GraphResponse"]
