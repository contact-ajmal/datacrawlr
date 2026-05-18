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
    kaggle,
    openml,
    schema_org,
    zenodo,
)
from datacrawlr.normalization.adapters._registry import (
    AdapterFn,
    dispatch,
    list_adapters,
    register_adapter,
)

__all__ = [
    "AdapterFn",
    "dispatch",
    "list_adapters",
    "register_adapter",
]
