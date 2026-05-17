"""Wire shapes for the /collections endpoints.

Mirrors ``apps/web/lib/types.ts::{Curator, Collection}``. The dataset
list inside each collection is rendered as the same shallow
:class:`DatasetResponse` the frontend uses everywhere else, so result
cards can reuse the existing component.
"""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict
from pydantic.alias_generators import to_camel

from datacrawlr.api.schemas.dataset import DatasetResponse


def _camel_config() -> ConfigDict:
    return ConfigDict(
        alias_generator=to_camel,
        populate_by_name=True,
        from_attributes=True,
    )


class CuratorResponse(BaseModel):
    model_config = _camel_config()

    id: str
    slug: str
    name: str
    bio: str = ""
    avatar: str | None = None


class CollectionResponse(BaseModel):
    """One collection. ``datasetSlugs`` is kept as a flat list for
    backwards compatibility with the existing frontend type; ``datasets``
    is the hydrated view consumers should prefer."""

    model_config = _camel_config()

    id: str
    slug: str
    title: str
    description: str
    tag: str = ""
    note: str = ""
    curator: CuratorResponse
    dataset_slugs: list[str] = []
    datasets: list[DatasetResponse] = []
    created_at: datetime
    updated_at: datetime


__all__ = ["CollectionResponse", "CuratorResponse"]
