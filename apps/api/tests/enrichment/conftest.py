"""Shared fixtures for enrichment tests."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from datacrawlr.models.dataset import Creator, Dataset, SchemaField
from datacrawlr.models.enums import (
    AccessType,
    LicenseType,
    MLTask,
    Modality,
    SourcePlatform,
)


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
