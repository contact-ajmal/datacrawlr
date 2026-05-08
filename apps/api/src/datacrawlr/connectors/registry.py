"""Registry of concrete connector classes, keyed by ``SourcePlatform``.

Subclasses of :class:`~datacrawlr.connectors.base.BaseConnector` register
themselves automatically once they've supplied implementations for every
abstract method (see ``BaseConnector.__init_subclass__``). Tests that
define throwaway connectors should call :func:`unregister` (or the
``isolated_registry`` fixture in ``tests/connectors/conftest.py``) on
teardown to keep the global state clean.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from datacrawlr.models.enums import SourcePlatform
from datacrawlr.utils.logger import get_logger

if TYPE_CHECKING:  # pragma: no cover
    from datacrawlr.connectors.base import BaseConnector

log = get_logger(__name__)

_CONNECTORS: dict[SourcePlatform, type[BaseConnector]] = {}


class ConnectorRegistrationError(LookupError):
    """Raised when no connector is registered for a requested platform."""


def register(connector_cls: type[BaseConnector]) -> None:
    """Register ``connector_cls`` for its declared ``source_platform``."""
    platform: SourcePlatform | None = getattr(connector_cls, "source_platform", None)
    if platform is None:
        raise ValueError(
            f"{connector_cls.__qualname__} must declare a class-level "
            "``source_platform: SourcePlatform`` to be registered."
        )

    existing = _CONNECTORS.get(platform)
    if existing is not None and existing is not connector_cls:
        # Last-writer-wins keeps tests pleasant; surface a debug log so we
        # don't accidentally shadow a real connector with a fixture.
        log.debug(
            "connector_registry_replaced",
            platform=platform.value,
            previous=existing.__qualname__,
            current=connector_cls.__qualname__,
        )
    _CONNECTORS[platform] = connector_cls


def unregister(platform: SourcePlatform) -> None:
    _CONNECTORS.pop(platform, None)


def get_connector(platform: SourcePlatform) -> type[BaseConnector]:
    try:
        return _CONNECTORS[platform]
    except KeyError as exc:
        raise ConnectorRegistrationError(
            f"no connector registered for platform {platform.value!r}"
        ) from exc


def list_connectors() -> dict[SourcePlatform, type[BaseConnector]]:
    return dict(_CONNECTORS)


def _clear_registry() -> None:
    """Test helper — empty the registry."""
    _CONNECTORS.clear()
