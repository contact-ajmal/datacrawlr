"""Post-adapter validators.

Run after the adapter has produced a ``Dataset``. Validators return
``ValidationIssue`` lists rather than raising — the pipeline keeps even
partially-invalid records (with their issues logged + scored down)
because a thinner record is usually more useful than no record.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Literal
from urllib.parse import urlparse

from pydantic import BaseModel, ConfigDict

from datacrawlr.models.dataset import Dataset

# --------------------------------------------------------------------------
# Field length ceilings — match the ORM column widths where applicable.
# --------------------------------------------------------------------------

MAX_NAME_LENGTH = 500
MAX_DESCRIPTION_LENGTH = 1000
MAX_LONG_DESCRIPTION_LENGTH = 50_000

# Required fields that must be present for a record to be considered
# canonical at all. ``description`` is excluded — many sources omit it.
REQUIRED_FIELDS = ("name", "source_platform", "source_url", "source_native_id", "slug")


class ValidationIssue(BaseModel):
    """One concern raised by a validator."""

    model_config = ConfigDict(extra="forbid")

    field: str
    severity: Literal["error", "warning", "info"]
    message: str


def validate(dataset: Dataset) -> list[ValidationIssue]:
    """Run every validator and return the merged issue list."""
    issues: list[ValidationIssue] = []
    issues.extend(_validate_required(dataset))
    issues.extend(_validate_urls(dataset))
    issues.extend(_validate_lengths(dataset))
    issues.extend(_validate_consistency(dataset))
    issues.extend(_validate_dates(dataset))
    return issues


# --------------------------------------------------------------------------
# Individual validators
# --------------------------------------------------------------------------


def _validate_required(dataset: Dataset) -> list[ValidationIssue]:
    issues: list[ValidationIssue] = []
    for field in REQUIRED_FIELDS:
        value = getattr(dataset, field, None)
        if value is None or (isinstance(value, str) and not value.strip()):
            issues.append(
                ValidationIssue(field=field, severity="error", message=f"{field} is required")
            )
    return issues


def _validate_urls(dataset: Dataset) -> list[ValidationIssue]:
    issues: list[ValidationIssue] = []
    # source_url is HttpUrl in Pydantic, so by the time we get here it's
    # already syntactically valid. download_url is also HttpUrl|None, but
    # we still validate the scheme is http/https — sources occasionally
    # surface ftp:// or other schemes we don't want to surface as
    # downloadable.
    for field in ("source_url", "download_url"):
        value = getattr(dataset, field, None)
        if value is None:
            continue
        parsed = urlparse(str(value))
        if parsed.scheme not in ("http", "https"):
            issues.append(
                ValidationIssue(
                    field=field,
                    severity="warning",
                    message=f"non-http(s) scheme: {parsed.scheme!r}",
                )
            )
    return issues


def _validate_lengths(dataset: Dataset) -> list[ValidationIssue]:
    issues: list[ValidationIssue] = []
    if len(dataset.name) > MAX_NAME_LENGTH:
        issues.append(
            ValidationIssue(
                field="name",
                severity="warning",
                message=f"name exceeds {MAX_NAME_LENGTH} chars",
            )
        )
    if len(dataset.description) > MAX_DESCRIPTION_LENGTH:
        issues.append(
            ValidationIssue(
                field="description",
                severity="warning",
                message=f"description exceeds {MAX_DESCRIPTION_LENGTH} chars",
            )
        )
    if dataset.long_description and len(dataset.long_description) > MAX_LONG_DESCRIPTION_LENGTH:
        issues.append(
            ValidationIssue(
                field="long_description",
                severity="warning",
                message=f"long_description exceeds {MAX_LONG_DESCRIPTION_LENGTH} chars",
            )
        )
    return issues


def _validate_consistency(dataset: Dataset) -> list[ValidationIssue]:
    """Cross-field sanity checks."""
    issues: list[ValidationIssue] = []
    # Quality scores should land in 0..100 (the canonical contract). The
    # Pydantic model doesn't enforce bounds — flag here so an adapter
    # mistake surfaces in the run log.
    for field in ("metadata_quality_score", "popularity_score", "freshness_score"):
        value = getattr(dataset, field)
        if value < 0 or value > 100:
            issues.append(
                ValidationIssue(
                    field=field,
                    severity="warning",
                    message=f"{field}={value} out of 0..100 range",
                )
            )
    # Size + file count sanity: if num_files is 0 but size_bytes > 0,
    # something's off.
    if dataset.num_files is not None and dataset.num_files == 0 and (dataset.size_bytes or 0) > 0:
        issues.append(
            ValidationIssue(
                field="num_files",
                severity="warning",
                message="num_files is 0 but size_bytes > 0",
            )
        )
    return issues


def _validate_dates(dataset: Dataset) -> list[ValidationIssue]:
    issues: list[ValidationIssue] = []
    now = datetime.now(UTC)

    if dataset.created_at and dataset.updated_at and dataset.created_at > dataset.updated_at:
        issues.append(
            ValidationIssue(
                field="updated_at",
                severity="warning",
                message="updated_at is before created_at",
            )
        )
    # Allow a small clock-skew window (5 min) for "now" comparisons.
    skew_limit = now.replace(microsecond=0).timestamp() + 300
    for field in ("created_at", "updated_at"):
        value: datetime | None = getattr(dataset, field)
        if value is None:
            continue
        if value.timestamp() > skew_limit:
            issues.append(
                ValidationIssue(
                    field=field,
                    severity="warning",
                    message=f"{field} is in the future",
                )
            )
    return issues


__all__ = [
    "MAX_DESCRIPTION_LENGTH",
    "MAX_LONG_DESCRIPTION_LENGTH",
    "MAX_NAME_LENGTH",
    "REQUIRED_FIELDS",
    "ValidationIssue",
    "validate",
]
