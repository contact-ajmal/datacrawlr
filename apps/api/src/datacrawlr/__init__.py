"""Datacrawlr backend package."""

from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("datacrawlr-api")
except PackageNotFoundError:  # editable install in dev without metadata
    __version__ = "0.0.0+local"

__all__ = ["__version__"]
