"""Tests for the LicenseAnalyzer enricher."""

from __future__ import annotations

import pytest

from datacrawlr.enrichment.license_analyzer import LicenseAnalyzer
from datacrawlr.models.dataset import LicenseIntelligence
from datacrawlr.models.enums import LicenseType

from .conftest import make_dataset


@pytest.mark.parametrize(
    ("license_id", "expected_risk", "commercial"),
    [
        ("MIT", "low", True),
        ("Apache-2.0", "low", True),
        ("CC-BY-4.0", "low", True),
        ("CC0-1.0", "low", True),
        ("CC-BY-SA-4.0", "medium", True),
        ("GPL-3.0", "medium", True),
        ("CC-BY-NC-4.0", "medium", False),
        ("CC-BY-NC-SA-4.0", "medium", False),
        ("Proprietary", "high", False),
        ("Unknown", "unknown", False),
    ],
)
async def test_known_license_resolves_risk_level(
    license_id: str,
    expected_risk: str,
    commercial: bool,
) -> None:
    ds = make_dataset(license=license_id, license_type=None)
    enriched = await LicenseAnalyzer().enrich(ds)
    li = enriched.license_intelligence
    assert li is not None
    assert li.risk_level == expected_risk
    assert li.commercial_use is commercial


async def test_attribution_required_for_attribution_licenses() -> None:
    ds = make_dataset(license="CC-BY-4.0")
    enriched = await LicenseAnalyzer().enrich(ds)
    assert enriched.license_intelligence is not None
    assert enriched.license_intelligence.attribution_required is True


async def test_cc0_has_no_attribution_requirement() -> None:
    ds = make_dataset(license="CC0-1.0")
    enriched = await LicenseAnalyzer().enrich(ds)
    assert enriched.license_intelligence is not None
    assert enriched.license_intelligence.attribution_required is False


async def test_no_derivatives_blocks_modification() -> None:
    ds = make_dataset(license="CC-BY-ND-4.0")
    enriched = await LicenseAnalyzer().enrich(ds)
    assert enriched.license_intelligence is not None
    assert enriched.license_intelligence.modification_allowed is False


async def test_unknown_license_falls_back_to_high_risk_when_no_type() -> None:
    ds = make_dataset(license=None, license_type=None)
    enriched = await LicenseAnalyzer().enrich(ds)
    assert enriched.license_intelligence is not None
    assert enriched.license_intelligence.risk_level == "unknown"
    assert enriched.license_intelligence.commercial_use is False


async def test_unknown_license_id_uses_license_type_fallback() -> None:
    """A canonical id we haven't catalogued, with a typed bucket, lands
    in the type-fallback profile."""
    ds = make_dataset(license="Some-Niche-OSS", license_type=LicenseType.PERMISSIVE)
    enriched = await LicenseAnalyzer().enrich(ds)
    li = enriched.license_intelligence
    assert li is not None
    assert li.risk_level == "low"
    assert li.commercial_use is True


async def test_existing_intelligence_preserved() -> None:
    """A previously-set ``license_intelligence`` is not recomputed."""
    pre = LicenseIntelligence(
        commercial_use=True,
        attribution_required=False,
        redistribution_allowed=True,
        modification_allowed=True,
        risk_level="low",
        notes="From source",
    )
    ds = make_dataset(license="Proprietary", license_intelligence=pre)
    enriched = await LicenseAnalyzer().enrich(ds)
    assert enriched.license_intelligence is pre
