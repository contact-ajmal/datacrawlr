"""Tests for the central license alias resolver."""

from __future__ import annotations

import pytest

from datacrawlr.models.enums import LicenseType
from datacrawlr.normalization.license_map import normalize_license


@pytest.mark.parametrize(
    ("raw", "canonical", "license_type"),
    [
        ("mit", "MIT", LicenseType.PERMISSIVE),
        ("MIT", "MIT", LicenseType.PERMISSIVE),
        ("MIT License", "MIT", LicenseType.PERMISSIVE),
        ("apache-2.0", "Apache-2.0", LicenseType.PERMISSIVE),
        ("Apache 2.0", "Apache-2.0", LicenseType.PERMISSIVE),
        ("cc-by-4.0", "CC-BY-4.0", LicenseType.PERMISSIVE),
        ("Creative Commons Attribution", "CC-BY-4.0", LicenseType.PERMISSIVE),
        ("cc-by-sa-4.0", "CC-BY-SA-4.0", LicenseType.COPYLEFT),
        ("cc-by-nc-4.0", "CC-BY-NC-4.0", LicenseType.NON_COMMERCIAL),
        ("cc0-1.0", "CC0-1.0", LicenseType.PUBLIC_DOMAIN),
        ("CC0", "CC0-1.0", LicenseType.PUBLIC_DOMAIN),
        ("gpl-3.0", "GPL-3.0", LicenseType.COPYLEFT),
        ("agpl-3.0", "AGPL-3.0", LicenseType.COPYLEFT),
        ("openrail", "OpenRAIL", LicenseType.RESTRICTIVE),
        ("proprietary", "Proprietary", LicenseType.PROPRIETARY),
        ("unknown", "Unknown", LicenseType.UNKNOWN),
        ("other", "Unknown", LicenseType.UNKNOWN),
    ],
)
def test_alias_resolves(raw: str, canonical: str, license_type: LicenseType) -> None:
    got_canonical, got_type = normalize_license(raw)
    assert got_canonical == canonical
    assert got_type == license_type


def test_unknown_string_passes_through_with_unknown_bucket() -> None:
    canonical, lt = normalize_license("Some weird custom license")
    assert canonical == "Some weird custom license"
    assert lt == LicenseType.UNKNOWN


def test_none_and_empty_yield_unknown() -> None:
    assert normalize_license(None) == (None, LicenseType.UNKNOWN)
    assert normalize_license("") == (None, LicenseType.UNKNOWN)
    assert normalize_license("   ") == (None, LicenseType.UNKNOWN)
