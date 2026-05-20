"""Abstract base class for source-specific model adapters.

Parallel to :class:`~datacrawlr.normalization.adapters.base.BaseAdapter`
on the dataset lane. Subclasses declare ``source_platform`` and
implement ``adapt``; they auto-register on import.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any, ClassVar

from datacrawlr.connectors.base import RawModel
from datacrawlr.models.enums import ModelSourcePlatform
from datacrawlr.models.model_card import Model


class BaseModelAdapter(ABC):
    """Maps a connector's ``RawModel`` to the canonical ``Model``.

    Implementations should be stateless — one shared instance per class
    is constructed in ``__init_subclass__`` and reused for every call.
    """

    source_platform: ClassVar[ModelSourcePlatform]

    @abstractmethod
    def adapt(self, raw: RawModel) -> Model:
        """Convert a raw connector payload into the canonical Model."""

    # ------------------------------------------------------------------
    # Auto-registration
    # ------------------------------------------------------------------

    def __init_subclass__(cls, **kwargs: Any) -> None:
        super().__init_subclass__(**kwargs)
        # Mirror the BaseAdapter trick: walk for unimplemented abstract
        # methods because ``__abstractmethods__`` isn't populated yet.
        has_unimplemented = any(
            getattr(getattr(cls, name, None), "__isabstractmethod__", False)
            for name in dir(cls)
        )
        if has_unimplemented:
            return
        if not hasattr(cls, "source_platform"):
            return

        # Lazy import to dodge the registry → base circular dep.
        from datacrawlr.normalization.adapters._model_registry import (
            register_model_adapter,
        )

        register_model_adapter(cls.source_platform, cls().adapt)


__all__ = ["BaseModelAdapter"]
