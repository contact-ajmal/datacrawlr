"""Shared fixtures for enrichment tests."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pytest

from datacrawlr.models.dataset import Creator, Dataset, SchemaField
from datacrawlr.models.enums import (
    AccessType,
    LicenseType,
    MLTask,
    Modality,
    SourcePlatform,
)


@pytest.fixture(autouse=True)
def _permissive_rate_budget(monkeypatch: pytest.MonkeyPatch) -> None:
    """Stub the LLMBudget default singleton so tests don't depend on
    a clean Redis state.

    The real :class:`LLMBudget` calls Redis on every ``try_acquire``;
    a polluted dev Redis (from earlier dev runs or load tests) will
    cause the gate to deny every call and these tests then look like
    they regressed even though the LLM path itself is fine. Replace
    the default singleton with a stub that always allows the call —
    tests that *want* to exercise the budget gate inject their own.
    """
    from datacrawlr.enrichment import ai_summary as _mod

    class _AlwaysAllow:
        async def try_acquire(self) -> bool:
            return True

    monkeypatch.setattr(_mod, "_default_rate_budget", lambda: _AlwaysAllow())


def make_dataset(**overrides: Any) -> Dataset:
    """Build a Dataset instance with minimal-yet-valid defaults.

    Test files in this package pass per-test overrides for the fields
    they care about; everything else stays out of the way.
    """
    now = datetime.now(UTC)
    base: dict[str, Any] = {
        "dataset_id": "test-1",
        "slug": "test-1",
        "name": "Test Dataset",
        "description": "A test dataset.",
        "source_platform": SourcePlatform.HUGGINGFACE.value,
        "source_url": "https://example.test/x",
        "source_native_id": "x",
        "access_type": AccessType.PUBLIC,
        "modality": Modality.OTHER,
        "creators": [Creator(name="Alice")],
        "indexed_at": now,
        "last_seen_at": now,
    }
    base.update(overrides)
    return Dataset.model_validate(base)


__all__ = [
    "Creator",
    "Dataset",
    "LicenseType",
    "MLTask",
    "Modality",
    "SchemaField",
    "make_dataset",
]
