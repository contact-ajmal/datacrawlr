"""Metadata-quality scoring for canonical datasets.

Weights (sum to 100):

    completeness  50  — how many optional fields are populated
    issues        25  — penalty for validation errors / warnings
    license       10  — known LicenseType vs UNKNOWN
    citation      10  — citation or DOI present
    schema         5  — structured schema columns described

The score is informational and updated on every normalize pass; it's
*not* a hard gate.
"""

from __future__ import annotations

from collections.abc import Sequence

from datacrawlr.models.dataset import Dataset
from datacrawlr.models.enums import LicenseType
from datacrawlr.normalization.validators import ValidationIssue

# --------------------------------------------------------------------------
# Constants
# --------------------------------------------------------------------------

# Penalty per issue, applied within the 25-point issues budget.
_ERROR_PENALTY = 10.0
_WARNING_PENALTY = 2.0

# Fields counted toward the completeness score. Required fields are always
# present (otherwise we wouldn't have a Dataset to score), so only
# optionals appear here.
_COMPLETENESS_FIELDS: tuple[str, ...] = (
    "long_description",
    "license",
    "license_type",
    "citation",
    "doi",
    "creators",
    "organization",
    "tags",
    "modality",
    "ml_task",
    "domain",
    "file_formats",
    "language",
    "size_bytes",
    "num_files",
    "num_rows",
    "schema",
    "created_at",
    "updated_at",
    "version",
    "downloads_count",
    "ai_summary",
)


def compute_quality_score(dataset: Dataset, issues: Sequence[ValidationIssue]) -> float:
    """Compute the 0-100 ``metadata_quality_score`` for a Dataset."""
    return round(
        _completeness(dataset)
        + _issues_score(issues)
        + _license_clarity(dataset)
        + _citation_presence(dataset)
        + _schema_presence(dataset),
        2,
    )


# --------------------------------------------------------------------------
# Component functions (testable individually)
# --------------------------------------------------------------------------


def _completeness(dataset: Dataset) -> float:
    present = 0
    for field in _COMPLETENESS_FIELDS:
        value = getattr(dataset, field, None)
        if value in (None, "", 0, [], {}):
            continue
        present += 1
    return 50.0 * present / len(_COMPLETENESS_FIELDS)


def _issues_score(issues: Sequence[ValidationIssue]) -> float:
    errors = sum(1 for i in issues if i.severity == "error")
    warnings = sum(1 for i in issues if i.severity == "warning")
    penalty = errors * _ERROR_PENALTY + warnings * _WARNING_PENALTY
    return max(0.0, 25.0 - penalty)


def _license_clarity(dataset: Dataset) -> float:
    lt = dataset.license_type
    if lt is None or lt == LicenseType.UNKNOWN.value or lt == LicenseType.UNKNOWN:
        return 0.0
    return 10.0


def _citation_presence(dataset: Dataset) -> float:
    if dataset.doi or dataset.citation:
        return 10.0
    return 0.0


def _schema_presence(dataset: Dataset) -> float:
    if dataset.schema:
        return 5.0
    return 0.0


__all__ = ["compute_quality_score"]
