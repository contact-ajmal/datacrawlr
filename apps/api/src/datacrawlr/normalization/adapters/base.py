"""Abstract base class for source-specific adapters.

Subclasses declare ``source_platform`` and implement ``adapt``. They are
auto-registered on import via ``__init_subclass__`` — define the class,
import the module, and the pipeline can dispatch to it.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any, ClassVar

from datacrawlr.connectors.base import RawDataset
from datacrawlr.models.dataset import Dataset
from datacrawlr.models.enums import SourcePlatform


class BaseAdapter(ABC):
    """Maps a connector's ``RawDataset`` to the canonical ``Dataset``.

    Implementations should be stateless — one shared instance per class is
    constructed in ``__init_subclass__`` and re-used for every call.
    """

    source_platform: ClassVar[SourcePlatform]

    @abstractmethod
    def adapt(self, raw: RawDataset) -> Dataset:
        """Convert a raw connector payload into the canonical Dataset."""

    # ------------------------------------------------------------------
    # Auto-registration
    # ------------------------------------------------------------------

    def __init_subclass__(cls, **kwargs: Any) -> None:
        super().__init_subclass__(**kwargs)
        # Mirror the BaseConnector trick: ``__abstractmethods__`` isn't
        # populated yet at __init_subclass__ time, so walk the resolved
        # attributes for ``__isabstractmethod__`` markers.
        has_unimplemented = any(
            getattr(getattr(cls, name, None), "__isabstractmethod__", False) for name in dir(cls)
        )
        if has_unimplemented:
            return
        if not hasattr(cls, "source_platform"):
            return

        # Lazy import to dodge the registry → base circular dep.
        from datacrawlr.normalization.adapters._registry import register_adapter

        register_adapter(cls.source_platform, cls().adapt)


__all__ = ["BaseAdapter"]
