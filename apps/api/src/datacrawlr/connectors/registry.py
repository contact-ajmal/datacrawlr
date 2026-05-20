"""Registries of concrete connector classes.

Two parallel registries:

    * ``_CONNECTORS``       — dataset connectors, keyed by SourcePlatform.
    * ``_MODEL_CONNECTORS`` — model connectors, keyed by ModelSourcePlatform.

Both share the same registration semantics: subclasses of
:class:`~datacrawlr.connectors.base.BaseConnector` self-register from
``__init_subclass__`` based on their ``kind`` discriminator. Tests that
define throwaway connectors should call :func:`unregister` /
:func:`unregister_model_connector` (or the ``isolated_registry``
fixture in ``tests/connectors/conftest.py``) on teardown.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from datacrawlr.models.enums import ModelSourcePlatform, SourcePlatform
from datacrawlr.utils.logger import get_logger

if TYPE_CHECKING:  # pragma: no cover
    from datacrawlr.connectors.base import BaseConnector

log = get_logger(__name__)

_CONNECTORS: dict[SourcePlatform, type[BaseConnector]] = {}
_MODEL_CONNECTORS: dict[ModelSourcePlatform, type[BaseConnector]] = {}
# Benchmark connectors are keyed by ``source_name`` because the
# ``source_platform`` value is shared with the model registry (the HF
# Models connector and the Open LLM Leaderboard connector both live on
# ``ModelSourcePlatform.HUGGINGFACE``).
_BENCHMARK_CONNECTORS: dict[str, type[BaseConnector]] = {}


class ConnectorRegistrationError(LookupError):
    """Raised when no connector is registered for a requested platform."""


# --------------------------------------------------------------------------
# Dataset lane
# --------------------------------------------------------------------------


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


# --------------------------------------------------------------------------
# Model lane (parallel to the dataset registry above)
# --------------------------------------------------------------------------


def register_model_connector(connector_cls: type[BaseConnector]) -> None:
    """Register ``connector_cls`` in the model registry."""
    platform: ModelSourcePlatform | None = getattr(
        connector_cls, "source_platform", None
    )
    if platform is None:
        raise ValueError(
            f"{connector_cls.__qualname__} must declare a class-level "
            "``source_platform: ModelSourcePlatform`` to be registered."
        )
    existing = _MODEL_CONNECTORS.get(platform)
    if existing is not None and existing is not connector_cls:
        log.debug(
            "model_connector_registry_replaced",
            platform=platform.value,
            previous=existing.__qualname__,
            current=connector_cls.__qualname__,
        )
    _MODEL_CONNECTORS[platform] = connector_cls


def unregister_model_connector(platform: ModelSourcePlatform) -> None:
    _MODEL_CONNECTORS.pop(platform, None)


def get_model_connector(platform: ModelSourcePlatform) -> type[BaseConnector]:
    try:
        return _MODEL_CONNECTORS[platform]
    except KeyError as exc:
        raise ConnectorRegistrationError(
            f"no model connector registered for platform {platform.value!r}"
        ) from exc


def list_model_connectors() -> dict[ModelSourcePlatform, type[BaseConnector]]:
    return dict(_MODEL_CONNECTORS)


# --------------------------------------------------------------------------
# Benchmark lane
# --------------------------------------------------------------------------


def register_benchmark_connector(connector_cls: type[BaseConnector]) -> None:
    """Register ``connector_cls`` in the benchmark registry.

    Benchmark connectors are keyed by ``source_name`` because the
    platform string alone collides with the model registry.
    """
    name: str | None = getattr(connector_cls, "source_name", None)
    if not name:
        raise ValueError(
            f"{connector_cls.__qualname__} must declare a class-level "
            "``source_name`` to be registered as a benchmark connector."
        )
    existing = _BENCHMARK_CONNECTORS.get(name)
    if existing is not None and existing is not connector_cls:
        log.debug(
            "benchmark_connector_registry_replaced",
            source_name=name,
            previous=existing.__qualname__,
            current=connector_cls.__qualname__,
        )
    _BENCHMARK_CONNECTORS[name] = connector_cls


def unregister_benchmark_connector(name: str) -> None:
    _BENCHMARK_CONNECTORS.pop(name, None)


def get_benchmark_connector(name: str) -> type[BaseConnector]:
    try:
        return _BENCHMARK_CONNECTORS[name]
    except KeyError as exc:
        raise ConnectorRegistrationError(
            f"no benchmark connector registered for source_name {name!r}"
        ) from exc


def list_benchmark_connectors() -> dict[str, type[BaseConnector]]:
    return dict(_BENCHMARK_CONNECTORS)


def _clear_registry() -> None:
    """Test helper — empty every registry."""
    _CONNECTORS.clear()
    _MODEL_CONNECTORS.clear()
    _BENCHMARK_CONNECTORS.clear()
