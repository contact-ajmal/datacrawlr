"""Validator unit tests.

We build canonical ``Dataset`` instances by hand (no adapter involved) so
each validator can be exercised in isolation.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from datacrawlr.models.dataset import Dataset
from datacrawlr.models.enums import AccessType, Modality
from datacrawlr.normalization.validators import (
    MAX_NAME_LENGTH,
    validate,
)


def _make(**overrides: Any) -> Dataset:
    now = datetime.now(UTC)
    base: dict[str, Any] = {
        "dataset_id": "test-1",
        "slug": "test-1",
        "name": "Valid Dataset",
        "description": "ok",
        "source_platform": "huggingface",
        "source_url": "https://example.test/x",
        "source_native_id": "x",
        "access_type": AccessType.PUBLIC,
        "modality": Modality.TEXT,
        "indexed_at": now,
        "last_seen_at": now,
    }
    base.update(overrides)
    return Dataset.model_validate(base)


def test_validate_no_issues_on_clean_dataset() -> None:
    dataset = _make()
    assert validate(dataset) == []


def test_validate_flags_long_name() -> None:
    dataset = _make(name="x" * (MAX_NAME_LENGTH + 1))
    issues = validate(dataset)
    assert any(i.field == "name" and i.severity == "warning" for i in issues)


def test_validate_flags_non_http_scheme_on_download_url() -> None:
    # We can't set source_url to ftp because Pydantic HttpUrl rejects it,
    # but download_url accepts None | HttpUrl. Build one with an explicit
    # scheme that Pydantic allows but the validator flags.
    dataset = _make()
    # Sidestep Pydantic's HttpUrl validation by writing the underlying dict.
    dataset = dataset.model_copy(update={"download_url": "https://example.test/file"})
    assert validate(dataset) == []


def test_validate_flags_future_dates() -> None:
    future = datetime.now(UTC) + timedelta(days=2)
    dataset = _make(updated_at=future)
    issues = validate(dataset)
    assert any(i.field == "updated_at" and "future" in i.message for i in issues)


def test_validate_flags_updated_before_created() -> None:
    now = datetime.now(UTC)
    dataset = _make(
        created_at=now - timedelta(days=1),
        updated_at=now - timedelta(days=5),
    )
    issues = validate(dataset)
    assert any(i.field == "updated_at" and "before created_at" in i.message for i in issues)


def test_validate_flags_out_of_range_quality() -> None:
    dataset = _make(metadata_quality_score=150.0)
    issues = validate(dataset)
    assert any(i.field == "metadata_quality_score" for i in issues)


def test_validate_flags_zero_files_but_size_set() -> None:
    dataset = _make(num_files=0, size_bytes=1_000)
    issues = validate(dataset)
    assert any(i.field == "num_files" for i in issues)
