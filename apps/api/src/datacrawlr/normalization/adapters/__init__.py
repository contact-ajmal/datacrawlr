"""Per-source adapters that translate ``RawDataset`` → canonical ``Dataset``.

Importing this package imports each concrete adapter module so that
``register_adapter`` runs at startup and ``dispatch`` can find it. New
adapters need to be added to the import list below.
"""

# Register concrete adapters by importing them. Order doesn't matter — each
# module calls ``register_adapter`` at import time.
from datacrawlr.normalization.adapters import (  # noqa: F401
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
from datacrawlr.normalization.adapters._model_registry import (
    ModelAdapterFn,
    dispatch_model,
    list_model_adapters,
    register_model_adapter,
)
from datacrawlr.normalization.adapters._registry import (
    AdapterFn,
    dispatch,
    list_adapters,
    register_adapter,
)

__all__ = [
    "AdapterFn",
    "ModelAdapterFn",
    "dispatch",
    "dispatch_model",
    "list_adapters",
    "list_model_adapters",
    "register_adapter",
    "register_model_adapter",
]
