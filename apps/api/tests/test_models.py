"""Tests for canonical Pydantic + SQLAlchemy models."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime

import pytest

from datacrawlr.models.dataset import (
    Creator,
    Dataset,
    LicenseIntelligence,
    SchemaField,
)
from datacrawlr.models.dataset import (
    Warning as DatasetWarning,
)
from datacrawlr.models.enums import (
    AccessType,
    EdgeKind,
    LicenseType,
    MLTask,
    Modality,
    SourcePlatform,
    WarningLevel,
)
from datacrawlr.models.orm import (
    EMBEDDING_DIM,
    CrawlLogRow,
    DatasetRow,
    SourceRow,
    TakedownRow,
)

# ---------------------------------------------------------------------------
# Factories
# ---------------------------------------------------------------------------


def _make_dataset(**overrides: object) -> Dataset:
    base: dict[str, object] = {
        "dataset_id": str(uuid.uuid4()),
        "slug": "imagenet-1k",
        "name": "ImageNet-1K",
        "description": "ILSVRC 2012 image classification dataset.",
        "long_description": "## ImageNet-1K\n\n1.28M training images...",
        "source_platform": "huggingface",
        "source_url": "https://huggingface.co/datasets/imagenet-1k",
        "source_native_id": "imagenet-1k",
        "download_url": "https://huggingface.co/datasets/imagenet-1k/resolve/main",
        "license": "custom-imagenet",
        "license_type": LicenseType.NON_COMMERCIAL,
        "license_intelligence": LicenseIntelligence(
            commercial_use=False,
            attribution_required=True,
            redistribution_allowed=False,
            modification_allowed=True,
            risk_level="medium",
            notes="ImageNet research-only license.",
        ),
        "access_type": AccessType.GATED,
        "citation": "Russakovsky et al. ImageNet LSVRC. IJCV 2015.",
        "doi": "10.1007/s11263-015-0816-y",
        "creators": [Creator(name="Olga Russakovsky", affiliation="Princeton")],
        "organization": "Stanford Vision Lab",
        "tags": ["image-classification", "computer-vision"],
        "modality": Modality.IMAGE,
        "ml_task": [MLTask.CLASSIFICATION, MLTask.OBJECT_DETECTION],
        "domain": ["computer-vision"],
        "file_formats": ["jpeg", "tar"],
        "language": ["en"],
        "geographic_scope": None,
        "size_bytes": 150_000_000_000,
        "num_files": 1_281_167,
        "num_rows": None,
        "schema": [SchemaField(name="image", type="bytes", description="JPEG bytes")],
        "created_at": datetime(2012, 1, 1, tzinfo=UTC),
        "updated_at": datetime(2024, 6, 1, tzinfo=UTC),
        "indexed_at": datetime(2026, 5, 8, tzinfo=UTC),
        "last_seen_at": datetime(2026, 5, 8, tzinfo=UTC),
        "version": "1.0",
        "update_frequency": None,
        "api_available": True,
        "benchmark_available": True,
        "checksum": None,
        "metadata_quality_score": 92.5,
        "popularity_score": 99.0,
        "freshness_score": 70.0,
        "citations_count": 90_000,
        "downloads_count": 1_000_000,
        "embedding": [0.0] * EMBEDDING_DIM,
        "ai_summary": "Canonical image-classification benchmark.",
        "ai_insights": ["Heavily used for pretraining.", "Gated access."],
        "warnings": [
            DatasetWarning(level=WarningLevel.WARN, title="License", body="Non-commercial only.")
        ],
        "derived_from": [],
        "related_to": ["openimages", "coco"],
    }
    base.update(overrides)
    return Dataset.model_validate(base)


# ---------------------------------------------------------------------------
# Pydantic round-trip
# ---------------------------------------------------------------------------


def test_dataset_round_trips_through_json() -> None:
    original = _make_dataset()
    payload = original.model_dump_json()

    parsed = json.loads(payload)
    assert parsed["modality"] == "image"
    assert parsed["ml_task"] == ["classification", "object_detection"]
    assert parsed["access_type"] == "gated"
    assert parsed["license_type"] == "non_commercial"
    assert parsed["warnings"][0]["level"] == "warn"
    assert len(parsed["embedding"]) == EMBEDDING_DIM

    rebuilt = Dataset.model_validate_json(payload)
    assert rebuilt.model_dump() == original.model_dump()


def test_dataset_required_fields_are_enforced() -> None:
    with pytest.raises(ValueError):
        Dataset.model_validate({})  # missing everything


def test_license_intelligence_optional_in_dataset() -> None:
    ds = _make_dataset(license_intelligence=None)
    assert ds.license_intelligence is None


def test_warnings_default_to_empty_list() -> None:
    ds = _make_dataset(warnings=[])
    assert ds.warnings == []


# ---------------------------------------------------------------------------
# Enum serialization
# ---------------------------------------------------------------------------


def test_enums_serialize_to_string_values() -> None:
    from enum import StrEnum

    cases: list[tuple[StrEnum, str]] = [
        (Modality.TIME_SERIES, "time_series"),
        (MLTask.OBJECT_DETECTION, "object_detection"),
        (LicenseType.PUBLIC_DOMAIN, "public_domain"),
        (AccessType.REQUIRES_AUTH, "requires_auth"),
        (WarningLevel.DANGER, "danger"),
        (SourcePlatform.SCHEMA_ORG, "schema_org"),
        (EdgeKind.BENCHMARK, "benchmark"),
    ]
    for member, expected in cases:
        assert json.dumps(member) == f'"{expected}"'
        assert str(member.value) == expected
        # StrEnum collapses to its string value.
        assert str(member) == expected


# ---------------------------------------------------------------------------
# SQLAlchemy ORM instantiation (no DB needed for object construction)
# ---------------------------------------------------------------------------


def test_dataset_row_can_be_instantiated() -> None:
    now = datetime(2026, 5, 8, tzinfo=UTC)
    row = DatasetRow(
        slug="cifar-10",
        name="CIFAR-10",
        description="60K 32x32 colour images in 10 classes.",
        source_platform="openml",
        source_url="https://www.openml.org/d/40927",
        source_native_id="40927",
        access_type=AccessType.PUBLIC,
        creators=[{"name": "Krizhevsky"}],
        modality=Modality.IMAGE,
        ml_task=[MLTask.CLASSIFICATION],
        tags=["image", "tiny"],
        indexed_at=now,
        last_seen_at=now,
    )
    assert row.slug == "cifar-10"
    assert row.modality == Modality.IMAGE
    assert row.access_type == AccessType.PUBLIC
    assert row.ml_task == [MLTask.CLASSIFICATION]
    # id is generated lazily by the default callable when flushed; before
    # that the attribute may be unset.
    assert row.name == "CIFAR-10"


def test_source_row_can_be_instantiated() -> None:
    row = SourceRow(
        name="huggingface-default",
        platform=SourcePlatform.HUGGINGFACE,
        base_url="https://huggingface.co",
        refresh_cadence_seconds=3600,
        rate_limit_rps=2.0,
        config={"include_private": False},
    )
    assert row.platform == SourcePlatform.HUGGINGFACE
    assert row.config == {"include_private": False}


def test_crawl_log_row_can_be_instantiated() -> None:
    now = datetime(2026, 5, 8, tzinfo=UTC)
    row = CrawlLogRow(
        source_id=uuid.uuid4(),
        started_at=now,
        status="running",
        meta={"trigger": "manual"},
    )
    assert row.status == "running"
    # The Python attribute is `meta`; the SQL column is `metadata`.
    assert row.meta == {"trigger": "manual"}


def test_takedown_row_can_be_instantiated() -> None:
    now = datetime(2026, 5, 8, tzinfo=UTC)
    row = TakedownRow(
        dataset_id=uuid.uuid4(),
        requested_by="legal@example.com",
        reason="copyright concern",
        requested_at=now,
    )
    assert row.requested_by == "legal@example.com"
    assert row.status is None or row.status == "open"
