"""Parametrized contract tests every registered connector must pass.

The point isn't to re-exercise each connector's batch logic (the
dedicated test modules do that with realistic fixtures) — it's a
*structural* check that every entry in
``connectors.registry.list_connectors()`` is consistent with the
rest of the stack:

    1. The class instantiates without error given a stub HTTP +
       rate-limiter pair and the minimum ``source_config`` the
       connector requires.
    2. An adapter is registered for the same ``SourcePlatform`` enum.
    3. The class declares the abstract methods the BaseConnector
       contract requires (``fetch_batch``, ``fetch_one``).

Connectors that need extra config (CKAN, Dataverse, schema.org) get a
small per-platform recipe so the contract test stays one-shot
parametrize without growing complex.
"""

from __future__ import annotations

import inspect
from typing import Any

import httpx
import pytest

from datacrawlr.compliance.rate_limit import RateLimiter
from datacrawlr.connectors import (
    list_connectors,
)
from datacrawlr.connectors.base import BaseConnector
from datacrawlr.models.enums import SourcePlatform
from datacrawlr.normalization.adapters import list_adapters
from datacrawlr.utils.http import HttpClient

# Per-connector source_config recipes. Anything missing here uses ``{}``,
# which is correct for every "single-instance" connector (HF, Kaggle,
# Zenodo, OpenML, Figshare). The parametrized ones need the discriminator
# fields their constructors validate.
_CONFIG_RECIPES: dict[SourcePlatform, dict[str, Any]] = {
    SourcePlatform.CKAN: {
        "base_url": "https://catalog.example.test",
        "portal_name": "example",
    },
    SourcePlatform.DATAVERSE: {
        "base_url": "https://dataverse.example.test",
        "instance_name": "example",
    },
    SourcePlatform.SCHEMA_ORG: {
        "seed_sitemaps": ["https://example.test/sitemap.xml"],
        "portal_name": "example",
    },
}


def _connector_cases() -> list[tuple[SourcePlatform, type[BaseConnector]]]:
    """Materialize the registry so pytest can show one row per platform."""
    return sorted(list_connectors().items(), key=lambda kv: kv[0].value)


@pytest.mark.parametrize(
    "platform,connector_cls",
    _connector_cases(),
    ids=lambda value: value.value if isinstance(value, SourcePlatform) else "",
)
async def test_connector_instantiates(
    platform: SourcePlatform,
    connector_cls: type[BaseConnector],
) -> None:
    """Every registered connector instantiates with a stub HTTP client +
    rate limiter pair, using the minimum config its ``__init__`` needs."""
    transport = httpx.MockTransport(lambda _: httpx.Response(200, json={}))
    async with HttpClient(
        base_url="https://example.test", transport=transport
    ) as http:
        config = _CONFIG_RECIPES.get(platform, {})
        connector = connector_cls(http, RateLimiter(rps=1000), source_config=config)
    assert isinstance(connector, BaseConnector)
    # Class-level metadata matches the registry key.
    assert connector.source_platform == platform


@pytest.mark.parametrize(
    "platform,connector_cls",
    _connector_cases(),
    ids=lambda value: value.value if isinstance(value, SourcePlatform) else "",
)
def test_connector_implements_required_methods(
    platform: SourcePlatform,
    connector_cls: type[BaseConnector],
) -> None:
    """``fetch_batch`` and ``fetch_one`` are abstract on the base class
    and must be concrete on every registered subclass."""
    del platform  # used only for the parametrize id
    for method_name in ("fetch_batch", "fetch_one"):
        bound = getattr(connector_cls, method_name, None)
        assert bound is not None, f"missing {method_name}"
        assert not getattr(bound, "__isabstractmethod__", False), (
            f"{connector_cls.__name__} still treats {method_name} as abstract"
        )
        assert inspect.iscoroutinefunction(bound), (
            f"{connector_cls.__name__}.{method_name} must be async"
        )


@pytest.mark.parametrize(
    "platform,connector_cls",
    _connector_cases(),
    ids=lambda value: value.value if isinstance(value, SourcePlatform) else "",
)
def test_connector_has_matching_adapter(
    platform: SourcePlatform,
    connector_cls: type[BaseConnector],
) -> None:
    """The adapter registry must carry an entry for this platform —
    otherwise normalize will route every payload to a no-adapter
    skip."""
    del connector_cls  # used only for the parametrize id
    adapters = list_adapters()
    assert platform in adapters, (
        f"no adapter registered for {platform.value!r}; check "
        f"datacrawlr.normalization.adapters.__init__"
    )
