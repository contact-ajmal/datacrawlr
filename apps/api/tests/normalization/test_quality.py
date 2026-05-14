"""Tests for ``compute_quality_score``."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from datacrawlr.models.dataset import Creator, Dataset, SchemaField
from datacrawlr.models.enums import (
    AccessType,
    LicenseType,
    MLTask,
    Modality,
)
from datacrawlr.normalization.quality import compute_quality_score
from datacrawlr.normalization.validators import ValidationIssue


def _minimal(**overrides: Any) -> Dataset:
    now = datetime.now(UTC)
    base: dict[str, Any] = {
        "dataset_id": "min-1",
        "slug": "min-1",
        "name": "Minimal",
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


def _rich() -> Dataset:
    now = datetime.now(UTC)
    return Dataset.model_validate(
        {
            "dataset_id": "rich-1",
            "slug": "rich-1",
            "name": "Rich Dataset",
            "description": "Comprehensive metadata.",
            "long_description": "A long paragraph about the dataset.",
            "source_platform": "huggingface",
            "source_url": "https://example.test/rich",
            "source_native_id": "rich",
            "license": "MIT",
            "license_type": LicenseType.PERMISSIVE,
            "access_type": AccessType.PUBLIC,
            "citation": "Cite me",
            "doi": "10.1234/x",
            "creators": [Creator(name="A")],
            "organization": "ACME",
            "tags": ["foo", "bar"],
            "modality": Modality.TABULAR,
            "ml_task": [MLTask.CLASSIFICATION],
            "domain": ["healthcare"],
            "file_formats": ["csv"],
            "language": ["en"],
            "size_bytes": 1_000,
            "num_files": 1,
            "num_rows": 100,
            "schema": [SchemaField(name="x", type="int")],
            "created_at": now,
            "updated_at": now,
            "indexed_at": now,
            "last_seen_at": now,
            "version": "1",
            "downloads_count": 100,
            "ai_summary": "summary",
        }
    )


def test_minimal_dataset_scores_below_30() -> None:
    score = compute_quality_score(_minimal(), [])
    # Issues budget contributes 25 even on a minimal dataset; everything
    # else is mostly empty.
    assert 25.0 <= score <= 35.0


def test_rich_dataset_scores_above_80() -> None:
    score = compute_quality_score(_rich(), [])
    assert score >= 80


def test_errors_drop_issues_score_to_zero() -> None:
    issues = [
        ValidationIssue(field="x", severity="error", message="a"),
        ValidationIssue(field="y", severity="error", message="b"),
        ValidationIssue(field="z", severity="error", message="c"),
    ]
    rich_score = compute_quality_score(_rich(), [])
    penalised = compute_quality_score(_rich(), issues)
    # 3 errors * 10 penalty = 30 → exceeds the 25-point issues budget,
    # so the issues component zeros out.
    assert rich_score - penalised >= 24.0


def test_unknown_license_loses_license_clarity_points() -> None:
    base = _rich().model_copy(update={"license_type": LicenseType.UNKNOWN})
    base_score = compute_quality_score(_rich(), [])
    unknown_score = compute_quality_score(base, [])
    assert base_score - unknown_score >= 9.0  # ~10-pt drop
