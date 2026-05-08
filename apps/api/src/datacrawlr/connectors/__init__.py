"""Connector framework for Datacrawlr sources."""

from datacrawlr.connectors.base import (
    BaseConnector,
    ConnectorContext,
    ConnectorResult,
    RawDataset,
)
from datacrawlr.connectors.registry import (
    ConnectorRegistrationError,
    get_connector,
    list_connectors,
    register,
    unregister,
)

__all__ = [
    "BaseConnector",
    "ConnectorContext",
    "ConnectorRegistrationError",
    "ConnectorResult",
    "RawDataset",
    "get_connector",
    "list_connectors",
    "register",
    "unregister",
]
