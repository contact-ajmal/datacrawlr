"""License intelligence + license-pattern warnings for models.

Two enrichers:

    :class:`ModelLicenseAnalyzer` — fills :attr:`Model.license_intelligence`
        by reusing the same ``LICENSE_PROFILES`` table the dataset
        analyzer leans on. The intelligence shape is identical
        (commercial_use / attribution_required / redistribution /
        modification / risk_level / notes) so the frontend renders
        license-aware UI without caring whether the entity is a
        dataset or a model.

    :class:`ModelLicenseWarner` — pattern-matches the license text
        and appends user-visible warnings to :attr:`Model.warnings`
        for the cases where deploying naively would bite. Llama and
        Gemma get loud calls-out because their MAU / use-case
        restrictions are real but easy to miss.
"""

from __future__ import annotations

import re
from typing import ClassVar

from datacrawlr.enrichment.license_analyzer import (
    _TYPE_FALLBACKS,
    _UNKNOWN_PROFILE,
    LICENSE_PROFILES,
)
from datacrawlr.enrichment.model_pipeline import ModelEnricher
from datacrawlr.models.dataset import LicenseIntelligence, Warning
from datacrawlr.models.enums import LicenseType, WarningLevel
from datacrawlr.models.model_card import Model
from datacrawlr.utils.logger import get_logger

log = get_logger(__name__)


class ModelLicenseAnalyzer(ModelEnricher):
    """Fill ``license_intelligence`` from the model's license fields.

    Reuses the dataset-side ``LICENSE_PROFILES`` table verbatim — same
    shape, same risk levels — so license-aware UI built for datasets
    works for models without extra mapping at the frontend.
    """

    name: ClassVar[str] = "model_license_analyzer"
    priority: ClassVar[int] = 30

    async def enrich(self, model: Model) -> Model:
        if model.license_intelligence is not None:
            return model

        profile = self._resolve(model)
        intelligence = LicenseIntelligence(
            commercial_use=profile.commercial_use,
            attribution_required=profile.attribution_required,
            redistribution_allowed=profile.redistribution_allowed,
            modification_allowed=profile.modification_allowed,
            risk_level=profile.risk_level,
            notes=profile.notes,
        )
        log.info(
            "model_license_analyzed",
            slug=model.slug,
            license=model.license,
            license_type=model.license_type,
            risk=profile.risk_level,
        )
        return model.model_copy(update={"license_intelligence": intelligence})

    @staticmethod
    def _resolve(model: Model):
        if model.license:
            profile = LICENSE_PROFILES.get(model.license)
            if profile is not None:
                return profile
        if model.license_type:
            try:
                lt = LicenseType(model.license_type)
            except ValueError:
                lt = LicenseType.UNKNOWN
            return _TYPE_FALLBACKS.get(lt, _UNKNOWN_PROFILE)
        return _UNKNOWN_PROFILE


# --------------------------------------------------------------------------
# Pattern-driven warnings
# --------------------------------------------------------------------------


# Each entry: (regex on license text or license_type, WarningLevel, title, body).
# Patterns intentionally broad — "llama" matches "Llama Community License",
# "llama2", "llama3 license", etc. Order matters: first match wins so the
# more-specific Llama / Gemma rules run before the generic non-commercial /
# proprietary fallbacks.
_LICENSE_WARNINGS: list[tuple[str, WarningLevel, str, str]] = [
    (
        r"llama",
        WarningLevel.WARN,
        "Llama license restrictions apply",
        "The Llama Community License restricts commercial use above "
        "700M monthly active users and prohibits use to improve other "
        "LLMs. Review the upstream license before commercial deployment.",
    ),
    (
        r"gemma",
        WarningLevel.WARN,
        "Gemma terms include use restrictions",
        "Gemma's Terms of Use include prohibited-use clauses and "
        "restrictions on derivative works. Review before commercial "
        "deployment.",
    ),
    (
        r"cc[-_ ]?by[-_ ]?nc|non[-_ ]?commercial|noncommercial",
        WarningLevel.DANGER,
        "Non-commercial license",
        "The license forbids commercial use. Production deployment "
        "behind a paid product is not permitted under these terms.",
    ),
    (
        r"openrail|bigcode|bigscience",
        WarningLevel.INFO,
        "OpenRAIL use-based restriction",
        "OpenRAIL / RAIL-family licenses ban specific harmful use "
        "cases (surveillance, weapons, etc). Verify your application "
        "does not fall in the restricted set.",
    ),
    (
        r"proprietary|custom|commercial[-_ ]terms|api[-_ ]terms",
        WarningLevel.INFO,
        "Custom license — review the source page",
        "The license is custom / proprietary. Review the vendor's "
        "specific terms on the source page before integrating.",
    ),
]


class ModelLicenseWarner(ModelEnricher):
    """Append user-visible warnings based on license patterns."""

    name: ClassVar[str] = "model_license_warner"
    priority: ClassVar[int] = 35

    async def enrich(self, model: Model) -> Model:
        haystack = " ".join(
            str(piece)
            for piece in (model.license, model.license_type)
            if piece
        ).lower()
        if not haystack:
            return model

        new_warnings: list[Warning] = []
        existing_titles = {w.title for w in (model.warnings or [])}
        for pattern, level, title, body in _LICENSE_WARNINGS:
            if title in existing_titles:
                continue
            if re.search(pattern, haystack):
                new_warnings.append(
                    Warning(level=level, title=title, body=body)
                )
                # Only emit the highest-priority single warning per
                # model to keep the UI strip from going wall-to-wall.
                break

        if not new_warnings:
            return model

        log.info(
            "model_license_warned",
            slug=model.slug,
            warnings=[w.title for w in new_warnings],
        )
        merged = list(model.warnings or []) + new_warnings
        return model.model_copy(update={"warnings": merged})


__all__ = ["ModelLicenseAnalyzer", "ModelLicenseWarner"]
