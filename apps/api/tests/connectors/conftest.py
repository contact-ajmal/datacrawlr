"""Connector-test fixtures.

The connector registry is process-global, so the ``isolated_registry``
fixture snapshots and restores it around every test that touches it.
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest

from datacrawlr.connectors import registry


@pytest.fixture
def isolated_registry() -> Iterator[None]:
    """Snapshot + restore the connector registry around a test."""
    snapshot = dict(registry._CONNECTORS)
    try:
        yield
    finally:
        registry._CONNECTORS.clear()
        registry._CONNECTORS.update(snapshot)
