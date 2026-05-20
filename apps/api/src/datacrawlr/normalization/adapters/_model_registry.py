"""Model-side adapter registry.

Parallel to ``_registry`` for the dataset lane — separate so the
``"huggingface"`` value on both ``SourcePlatform`` and
``ModelSourcePlatform`` enums doesn't collide.
"""

from __future__ import annotations

from collections.abc import Callable

from datacrawlr.connectors.base import RawModel
from datacrawlr.models.enums import ModelSourcePlatform
from datacrawlr.models.model_card import Model

ModelAdapterFn = Callable[[RawModel], Model | None]

_ADAPTERS: dict[ModelSourcePlatform, ModelAdapterFn] = {}


def register_model_adapter(
    platform: ModelSourcePlatform, fn: ModelAdapterFn
) -> None:
    """Register ``fn`` as the model adapter for ``platform``. Last writer wins."""
    _ADAPTERS[platform] = fn


def dispatch_model(raw: RawModel) -> Model | None:
    """Run the adapter registered for ``raw.source_platform`` (if any)."""
    fn = _ADAPTERS.get(ModelSourcePlatform(raw.source_platform))
    if fn is None:
        return None
    return fn(raw)


def list_model_adapters() -> dict[ModelSourcePlatform, ModelAdapterFn]:
    return dict(_ADAPTERS)


def _clear_model_registry() -> None:
    """Test helper — clear the model adapter registry."""
    _ADAPTERS.clear()


__all__ = [
    "ModelAdapterFn",
    "_clear_model_registry",
    "dispatch_model",
    "list_model_adapters",
    "register_model_adapter",
]
