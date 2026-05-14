"""License intelligence enricher.

Reads ``Dataset.license`` (canonical identifier from
``normalization.license_map``) and ``Dataset.license_type`` and emits a
:class:`~datacrawlr.models.dataset.LicenseIntelligence` describing what
a user can do with the data:

    commercial_use         legal to train/use a commercial product?
    attribution_required   credit clause?
    redistribution_allowed can the dataset be re-hosted?
    modification_allowed   can a derived dataset be released?
    risk_level             low / medium / high / unknown — a hand-rolled
                           verdict for the UI badge

The knowledge base lives in :data:`LICENSE_PROFILES` and is the source of
truth for these computed fields. New canonical license identifiers must
be added there (or they'll fall back to a conservative "high risk"
default).
"""

from __future__ import annotations

from typing import ClassVar

from pydantic import BaseModel

from datacrawlr.enrichment.pipeline import Enricher
from datacrawlr.models.dataset import Dataset, LicenseIntelligence
from datacrawlr.models.enums import LicenseType
from datacrawlr.utils.logger import get_logger

log = get_logger(__name__)


class _Profile(BaseModel):
    """Per-license profile fed into :class:`LicenseIntelligence`."""

    commercial_use: bool
    attribution_required: bool
    redistribution_allowed: bool
    modification_allowed: bool
    risk_level: str  # 'low' | 'medium' | 'high'
    notes: str


# --------------------------------------------------------------------------
# Knowledge base. Keys match the canonical license identifiers produced by
# ``normalization.license_map.normalize_license``.
# --------------------------------------------------------------------------

LICENSE_PROFILES: dict[str, _Profile] = {
    # Permissive — low risk, commercial-safe with attribution
    "MIT": _Profile(
        commercial_use=True,
        attribution_required=True,
        redistribution_allowed=True,
        modification_allowed=True,
        risk_level="low",
        notes="Permissive; commercial use allowed with attribution.",
    ),
    "Apache-2.0": _Profile(
        commercial_use=True,
        attribution_required=True,
        redistribution_allowed=True,
        modification_allowed=True,
        risk_level="low",
        notes="Permissive with an explicit patent grant; commercial-safe.",
    ),
    "BSD-2-Clause": _Profile(
        commercial_use=True,
        attribution_required=True,
        redistribution_allowed=True,
        modification_allowed=True,
        risk_level="low",
        notes="Permissive; minimal restrictions.",
    ),
    "BSD-3-Clause": _Profile(
        commercial_use=True,
        attribution_required=True,
        redistribution_allowed=True,
        modification_allowed=True,
        risk_level="low",
        notes="Permissive with non-endorsement clause.",
    ),
    "ISC": _Profile(
        commercial_use=True,
        attribution_required=True,
        redistribution_allowed=True,
        modification_allowed=True,
        risk_level="low",
        notes="Functionally equivalent to MIT.",
    ),
    "CC-BY-4.0": _Profile(
        commercial_use=True,
        attribution_required=True,
        redistribution_allowed=True,
        modification_allowed=True,
        risk_level="low",
        notes="Commercial-safe with attribution.",
    ),
    "CC-BY-3.0": _Profile(
        commercial_use=True,
        attribution_required=True,
        redistribution_allowed=True,
        modification_allowed=True,
        risk_level="low",
        notes="Older revision of CC-BY; same protections.",
    ),
    "ODC-By-1.0": _Profile(
        commercial_use=True,
        attribution_required=True,
        redistribution_allowed=True,
        modification_allowed=True,
        risk_level="low",
        notes="Open data license; attribution required.",
    ),
    # Public domain — lowest possible friction
    "CC0-1.0": _Profile(
        commercial_use=True,
        attribution_required=False,
        redistribution_allowed=True,
        modification_allowed=True,
        risk_level="low",
        notes="Public domain dedication; no obligations.",
    ),
    "PDDL-1.0": _Profile(
        commercial_use=True,
        attribution_required=False,
        redistribution_allowed=True,
        modification_allowed=True,
        risk_level="low",
        notes="Public-domain-like for data; attribution not required.",
    ),
    "Public-Domain": _Profile(
        commercial_use=True,
        attribution_required=False,
        redistribution_allowed=True,
        modification_allowed=True,
        risk_level="low",
        notes="Public domain.",
    ),
    # Copyleft — medium risk, attribution + share-alike pulls derivatives in
    "CC-BY-SA-4.0": _Profile(
        commercial_use=True,
        attribution_required=True,
        redistribution_allowed=True,
        modification_allowed=True,
        risk_level="medium",
        notes="Share-alike: derivatives must use the same license.",
    ),
    "CC-BY-SA-3.0": _Profile(
        commercial_use=True,
        attribution_required=True,
        redistribution_allowed=True,
        modification_allowed=True,
        risk_level="medium",
        notes="Share-alike on older CC revision.",
    ),
    "ODbL-1.0": _Profile(
        commercial_use=True,
        attribution_required=True,
        redistribution_allowed=True,
        modification_allowed=True,
        risk_level="medium",
        notes="Open Database License; share-alike for the database itself.",
    ),
    "GPL-2.0": _Profile(
        commercial_use=True,
        attribution_required=True,
        redistribution_allowed=True,
        modification_allowed=True,
        risk_level="medium",
        notes="Strong copyleft for the dataset and any derived works.",
    ),
    "GPL-3.0": _Profile(
        commercial_use=True,
        attribution_required=True,
        redistribution_allowed=True,
        modification_allowed=True,
        risk_level="medium",
        notes="Strong copyleft; modern revision of GPL.",
    ),
    "AGPL-3.0": _Profile(
        commercial_use=True,
        attribution_required=True,
        redistribution_allowed=True,
        modification_allowed=True,
        risk_level="medium",
        notes="Network copyleft — service use triggers source-disclosure.",
    ),
    "LGPL-2.1": _Profile(
        commercial_use=True,
        attribution_required=True,
        redistribution_allowed=True,
        modification_allowed=True,
        risk_level="medium",
        notes="Lesser copyleft; modifications to the dataset itself fall under LGPL.",
    ),
    "LGPL-3.0": _Profile(
        commercial_use=True,
        attribution_required=True,
        redistribution_allowed=True,
        modification_allowed=True,
        risk_level="medium",
        notes="Lesser copyleft on modern revision.",
    ),
    "MPL-2.0": _Profile(
        commercial_use=True,
        attribution_required=True,
        redistribution_allowed=True,
        modification_allowed=True,
        risk_level="medium",
        notes="File-level copyleft; weaker than GPL.",
    ),
    # Non-commercial — medium-to-high risk, blocks most product use
    "CC-BY-NC-4.0": _Profile(
        commercial_use=False,
        attribution_required=True,
        redistribution_allowed=True,
        modification_allowed=True,
        risk_level="medium",
        notes="Non-commercial only; commercial training/use prohibited.",
    ),
    "CC-BY-NC-SA-4.0": _Profile(
        commercial_use=False,
        attribution_required=True,
        redistribution_allowed=True,
        modification_allowed=True,
        risk_level="medium",
        notes="Non-commercial + share-alike.",
    ),
    "CC-BY-NC-ND-4.0": _Profile(
        commercial_use=False,
        attribution_required=True,
        redistribution_allowed=True,
        modification_allowed=False,
        risk_level="medium",
        notes="Non-commercial + no derivatives.",
    ),
    # No-derivatives — medium risk for any pipeline that modifies the data
    "CC-BY-ND-4.0": _Profile(
        commercial_use=True,
        attribution_required=True,
        redistribution_allowed=True,
        modification_allowed=False,
        risk_level="medium",
        notes="No-derivatives — modifications not permitted.",
    ),
    # OpenRAIL family — restrictive use clauses
    "OpenRAIL": _Profile(
        commercial_use=True,
        attribution_required=True,
        redistribution_allowed=True,
        modification_allowed=True,
        risk_level="medium",
        notes="Use-based restrictions (RAIL); review the use-clause list.",
    ),
    "OpenRAIL++": _Profile(
        commercial_use=True,
        attribution_required=True,
        redistribution_allowed=True,
        modification_allowed=True,
        risk_level="medium",
        notes="OpenRAIL with extended responsible-AI restrictions.",
    ),
    "CreativeML-OpenRAIL-M": _Profile(
        commercial_use=True,
        attribution_required=True,
        redistribution_allowed=True,
        modification_allowed=True,
        risk_level="medium",
        notes="Stable Diffusion-style RAIL; downstream use-clause review required.",
    ),
    # Proprietary / unclear — high risk by default
    "Proprietary": _Profile(
        commercial_use=False,
        attribution_required=True,
        redistribution_allowed=False,
        modification_allowed=False,
        risk_level="high",
        notes="Proprietary; no usage permitted without a separate agreement.",
    ),
    "Other-Open": _Profile(
        commercial_use=True,
        attribution_required=True,
        redistribution_allowed=True,
        modification_allowed=True,
        risk_level="medium",
        notes="Open but non-standard; verify clauses before commercial use.",
    ),
    "Unknown": _Profile(
        commercial_use=False,
        attribution_required=True,
        redistribution_allowed=False,
        modification_allowed=False,
        risk_level="unknown",
        notes="License not provided; treat as fully restricted until verified.",
    ),
}


# Per-LicenseType fallback profiles, used when a canonical identifier
# lacks a profile entry but the type bucket is known.
_TYPE_FALLBACKS: dict[LicenseType, _Profile] = {
    LicenseType.PERMISSIVE: _Profile(
        commercial_use=True,
        attribution_required=True,
        redistribution_allowed=True,
        modification_allowed=True,
        risk_level="low",
        notes="Permissive license (type fallback).",
    ),
    LicenseType.COPYLEFT: _Profile(
        commercial_use=True,
        attribution_required=True,
        redistribution_allowed=True,
        modification_allowed=True,
        risk_level="medium",
        notes="Copyleft license (type fallback).",
    ),
    LicenseType.NON_COMMERCIAL: _Profile(
        commercial_use=False,
        attribution_required=True,
        redistribution_allowed=True,
        modification_allowed=True,
        risk_level="medium",
        notes="Non-commercial license (type fallback).",
    ),
    LicenseType.RESTRICTIVE: _Profile(
        commercial_use=True,
        attribution_required=True,
        redistribution_allowed=True,
        modification_allowed=True,
        risk_level="medium",
        notes="Restrictive license (type fallback).",
    ),
    LicenseType.PROPRIETARY: _Profile(
        commercial_use=False,
        attribution_required=True,
        redistribution_allowed=False,
        modification_allowed=False,
        risk_level="high",
        notes="Proprietary license (type fallback).",
    ),
    LicenseType.PUBLIC_DOMAIN: _Profile(
        commercial_use=True,
        attribution_required=False,
        redistribution_allowed=True,
        modification_allowed=True,
        risk_level="low",
        notes="Public-domain license (type fallback).",
    ),
}


_UNKNOWN_PROFILE = LICENSE_PROFILES["Unknown"]


# --------------------------------------------------------------------------


class LicenseAnalyzer(Enricher):
    """Compute :class:`LicenseIntelligence` from the license fields."""

    name: ClassVar[str] = "license_analyzer"
    priority: ClassVar[int] = 30

    async def enrich(self, dataset: Dataset) -> Dataset:
        # Don't redo work the source already populated.
        if dataset.license_intelligence is not None:
            return dataset

        profile = self._resolve(dataset)
        intelligence = LicenseIntelligence(
            commercial_use=profile.commercial_use,
            attribution_required=profile.attribution_required,
            redistribution_allowed=profile.redistribution_allowed,
            modification_allowed=profile.modification_allowed,
            risk_level=profile.risk_level,
            notes=profile.notes,
        )

        log.info(
            "license_analyzed",
            slug=dataset.slug,
            license=dataset.license,
            license_type=dataset.license_type,
            risk=profile.risk_level,
        )
        return dataset.model_copy(update={"license_intelligence": intelligence})

    @staticmethod
    def _resolve(dataset: Dataset) -> _Profile:
        if dataset.license:
            profile = LICENSE_PROFILES.get(dataset.license)
            if profile is not None:
                return profile
        if dataset.license_type:
            try:
                lt = LicenseType(dataset.license_type)
            except ValueError:
                lt = LicenseType.UNKNOWN
            return _TYPE_FALLBACKS.get(lt, _UNKNOWN_PROFILE)
        return _UNKNOWN_PROFILE


__all__ = ["LICENSE_PROFILES", "LicenseAnalyzer"]
