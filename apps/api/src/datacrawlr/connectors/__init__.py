"""Connector framework for Datacrawlr sources.

Importing this package eagerly imports each concrete connector module so
that ``BaseConnector.__init_subclass__`` runs and registers them. Add
new connectors to the import block below alongside their module file.
"""

# Eager imports register concrete connectors via __init_subclass__.
from datacrawlr.connectors import (  # noqa: F401
    ckan,
    dataverse,
    figshare,
    github,
    huggingface,
    huggingface_models,
    kaggle,
    openml,
    openrouter_models,
    schema_org,
    zenodo,
)
from datacrawlr.connectors.base import (
    BaseConnector,
    ConnectorContext,
    ConnectorResult,
    RawDataset,
    RawModel,
)
from datacrawlr.connectors.registry import (
    ConnectorRegistrationError,
    get_connector,
    get_model_connector,
    list_connectors,
    list_model_connectors,
    register,
    register_model_connector,
    unregister,
    unregister_model_connector,
)

__all__ = [
    "BaseConnector",
    "ConnectorContext",
    "ConnectorRegistrationError",
    "ConnectorResult",
    "RawDataset",
    "RawModel",
    "get_connector",
    "get_model_connector",
    "list_connectors",
    "list_model_connectors",
    "register",
    "register_model_connector",
    "unregister",
    "unregister_model_connector",
]
