"""Tests for the QualityScorer enricher."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from datacrawlr.enrichment.quality import QualityScorer
from datacrawlr.models.dataset import Creator, LicenseIntelligence, SchemaField
from datacrawlr.models.enums import LicenseType, MLTask, Modality

from .conftest import make_dataset


async def test_high_quality_dataset_gets_high_score() -> None:
    """A complete dataset with license + citation + schema scores high."""
    ds = make_dataset(
        long_description="Detailed description.",
        license="MIT",
        license_type=LicenseType.PERMISSIVE,
        citation="@article{example, author=Smith, year=2024}",
        doi="10.1234/example",
        organization="Stanford",
        tags=["nlp"],
        modality=Modality.TEXT,
        ml_task=[MLTask.CLASSIFICATION],
        domain=["healthcare"],
        file_formats=["json"],
        language=["en"],
        size_bytes=10_000_000,
        num_files=100,
        num_rows=1_000_000,
        schema=[SchemaField(name="x", type="float"), SchemaField(name="y", type="int")],
        version="1.0",
        downloads_count=50_000,
        creators=[Creator(name="Jane"), Creator(name="John")],
    )
    enriched = await QualityScorer().enrich(ds)
    assert enriched.metadata_quality_score >= 80


async def test_minimal_dataset_low_quality() -> None:
    """Almost no optional fields → low score."""
    enriched = await QualityScorer().enrich(make_dataset())
    assert enriched.metadata_quality_score < 40


async def test_popularity_scales_with_downloads() -> None:
    low = await QualityScorer().enrich(make_dataset(downloads_count=10))
    high = await QualityScorer().enrich(make_dataset(downloads_count=1_000_000))
    assert high.popularity_score > low.popularity_score


async def test_popularity_with_citations() -> None:
    ds = make_dataset(downloads_count=0, citations_count=10)
    enriched = await QualityScorer().enrich(ds)
    assert enriched.popularity_score > 0


async def test_freshness_recent_is_high() -> None:
    ds = make_dataset(updated_at=datetime.now(UTC) - timedelta(days=1))
    enriched = await QualityScorer().enrich(ds)
    assert enriched.freshness_score > 95


async def test_freshness_old_is_low() -> None:
    ds = make_dataset(updated_at=datetime.now(UTC) - timedelta(days=365 * 4))
    enriched = await QualityScorer().enrich(ds)
    assert enriched.freshness_score < 30


async def test_freshness_ancient_is_zero() -> None:
    ds = make_dataset(updated_at=datetime.now(UTC) - timedelta(days=365 * 10))
    enriched = await QualityScorer().enrich(ds)
    assert enriched.freshness_score == 0.0


async def test_freshness_missing_updated_is_zero() -> None:
    ds = make_dataset(updated_at=None)
    enriched = await QualityScorer().enrich(ds)
    assert enriched.freshness_score == 0.0


async def test_license_intelligence_does_not_short_circuit_scoring() -> None:
    """QualityScorer runs after LicenseAnalyzer in production; verify it
    still produces sensible scores when license_intelligence is present."""
    ds = make_dataset(
        license="MIT",
        license_type=LicenseType.PERMISSIVE,
        license_intelligence=LicenseIntelligence(
            commercial_use=True,
            attribution_required=True,
            redistribution_allowed=True,
            modification_allowed=True,
            risk_level="low",
            notes="ok",
        ),
    )
    enriched = await QualityScorer().enrich(ds)
    assert enriched.metadata_quality_score > 0
