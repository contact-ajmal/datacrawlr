"""Pydantic-level checks for the Model schema.

The DB-touching upsert / leaderboard tests live next to the dataset
repo tests in ``tests/db/test_model_repository.py``; these tests only
need the Pydantic class and stay offline.
"""

from __future__ import annotations

import warnings
from datetime import UTC, datetime

from datacrawlr.models.enums import (
    AccessType,
    BenchmarkName,
    BenchmarkSource,
    LicenseType,
    Modality,
    ModelAccessType,
    ModelSourcePlatform,
)
from datacrawlr.models.model_card import BenchmarkScore, Model, ModelPricing


def _sample_model() -> Model:
    """Build a Model with enough fields populated to exercise the
    JSON round-trip across enums, nested objects, and datetimes."""
    now = datetime(2026, 5, 20, 9, 0, tzinfo=UTC)
    return Model.model_validate(
        {
            "model_id": "00000000-0000-0000-0000-000000000001",
            "slug": "anthropic-claude-haiku-4-5",
            "name": "Claude Haiku 4.5",
            "description": "Fast, low-cost frontier model from Anthropic.",
            "source_platform": ModelSourcePlatform.ANTHROPIC,
            "source_url": "https://www.anthropic.com/claude/haiku",
            "source_native_id": "claude-haiku-4-5-20251001",
            "access_type": AccessType.PUBLIC,
            "model_access": ModelAccessType.COMMERCIAL_API,
            "license": "Anthropic Commercial",
            "license_type": LicenseType.PROPRIETARY,
            "organization": "Anthropic",
            "model_type": "llm",
            "model_family": "claude",
            "modalities_input": [Modality.TEXT, Modality.IMAGE],
            "modalities_output": [Modality.TEXT],
            "languages": ["en", "fr", "de"],
            "context_window": 200_000,
            "max_output_tokens": 8192,
            "pricing": ModelPricing(
                input_per_million_usd=1.0,
                output_per_million_usd=5.0,
            ),
            "benchmark_scores": [
                BenchmarkScore(
                    benchmark=BenchmarkName.MMLU_PRO,
                    score=75.4,
                    source=BenchmarkSource.VENDOR_REPORTED,
                ),
            ],
            "released_at": now,
            "indexed_at": now,
            "last_seen_at": now,
        }
    )


def test_model_round_trips_through_json() -> None:
    """Dump-then-validate must yield an equivalent instance without
    raising the Pydantic ``protected_namespaces`` warning on the
    ``model_*`` fields. We capture every warning during the round-trip
    and assert none of them mentions ``model_`` namespace conflicts."""
    model = _sample_model()

    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        payload = model.model_dump(mode="json")
        restored = Model.model_validate(payload)

    namespace_warnings = [
        w for w in caught if "protected" in str(w.message).lower()
    ]
    assert namespace_warnings == [], (
        "Pydantic complained about a protected `model_*` namespace; check "
        f"model_config.protected_namespaces. Got: {[str(w.message) for w in namespace_warnings]}"
    )

    # Round-trip equality on the fields we set explicitly. ``use_enum_values=True``
    # means the parsed instance carries the str value, not the Enum
    # member — assert against ``.value`` on both sides.
    assert restored.slug == model.slug
    assert restored.source_platform == ModelSourcePlatform.ANTHROPIC.value
    assert restored.model_access == ModelAccessType.COMMERCIAL_API.value
    assert restored.modalities_input == [Modality.TEXT.value, Modality.IMAGE.value]
    assert restored.pricing is not None
    assert restored.pricing.input_per_million_usd == 1.0
    assert len(restored.benchmark_scores) == 1
    assert restored.benchmark_scores[0].benchmark == BenchmarkName.MMLU_PRO.value


def test_model_uses_enum_values_in_dump() -> None:
    """``use_enum_values=True`` should serialize enums as their string
    values, not Enum repr — keeps OpenSearch + downstream consumers
    happy without a custom encoder."""
    model = _sample_model()
    payload = model.model_dump(mode="json")
    assert payload["source_platform"] == "anthropic"
    assert payload["model_access"] == "commercial-api"
    assert payload["modalities_input"] == ["text", "image"]
    assert payload["license_type"] == "proprietary"
