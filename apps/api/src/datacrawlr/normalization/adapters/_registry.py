"""Adapter registry: dispatch ``RawDataset`` → canonical ``Dataset`` by platform.

Lives in a separate module from ``__init__.py`` so individual adapter
modules can import the registry without circular imports.
"""

from __future__ import annotations

from collections.abc import Callable

from datacrawlr.connectors.base import RawDataset
from datacrawlr.models.dataset import Dataset
from datacrawlr.models.enums import SourcePlatform

AdapterFn = Callable[[RawDataset], Dataset | None]

_ADAPTERS: dict[SourcePlatform, AdapterFn] = {}


def register_adapter(platform: SourcePlatform, fn: AdapterFn) -> None:
    """Register ``fn`` as the adapter for ``platform``. Last writer wins."""
    _ADAPTERS[platform] = fn


def dispatch(raw: RawDataset) -> Dataset | None:
    """Run the adapter registered for ``raw.source_platform`` (if any)."""
    fn = _ADAPTERS.get(SourcePlatform(raw.source_platform))
    if fn is None:
        return None
    return fn(raw)


def list_adapters() -> dict[SourcePlatform, AdapterFn]:
    return dict(_ADAPTERS)


def _clear_registry() -> None:
    """Test helper — clear the adapter registry."""
    _ADAPTERS.clear()
