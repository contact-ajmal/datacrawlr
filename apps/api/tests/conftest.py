"""Shared pytest configuration."""

from __future__ import annotations

import warnings

# The canonical Dataset schema mandates a field literally named ``schema``,
# which shadows BaseModel.schema() (a v1 alias). Suppress at import time so
# unit tests that don't go through pytest's filter (e.g. pure imports) stay
# quiet.
warnings.filterwarnings(
    "ignore",
    message=r'Field name "schema" in "Dataset" shadows an attribute',
    category=UserWarning,
)
