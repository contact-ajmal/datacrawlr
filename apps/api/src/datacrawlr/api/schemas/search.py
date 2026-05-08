"""Search request/response schemas shared by the API and storage layer."""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, model_validator

from datacrawlr.models.enums import LicenseType, Modality


class UpdatedWithin(StrEnum):
    """Discrete buckets the frontend exposes for the "recently updated" filter."""

    LAST_DAY = "1d"
    LAST_WEEK = "7d"
    LAST_MONTH = "30d"
    LAST_QUARTER = "90d"
    LAST_YEAR = "365d"
    ALL = "all"


# Map each bucket to a day-count, or ``None`` for "no time filter".
UPDATED_WITHIN_DAYS: dict[UpdatedWithin, int | None] = {
    UpdatedWithin.LAST_DAY: 1,
    UpdatedWithin.LAST_WEEK: 7,
    UpdatedWithin.LAST_MONTH: 30,
    UpdatedWithin.LAST_QUARTER: 90,
    UpdatedWithin.LAST_YEAR: 365,
    UpdatedWithin.ALL: None,
}


class SearchFilters(BaseModel):
    """Filters the frontend can layer onto a free-text search.

    Multi-value fields apply as ``IN`` semantics; size/quality bounds are
    inclusive. ``updated_within`` is a coarse bucket sized for UI controls.
    """

    model_config = ConfigDict(extra="forbid")

    modality: list[Modality] | None = Field(
        default=None,
        description="Restrict results to these modalities (any-of).",
    )
    license_type: list[LicenseType] | None = Field(
        default=None,
        description="Restrict to these normalized license categories (any-of).",
    )
    source_platform: list[str] | None = Field(
        default=None,
        description="Restrict to these source platforms by string id (any-of).",
    )
    min_size_bytes: int | None = Field(default=None, ge=0)
    max_size_bytes: int | None = Field(default=None, ge=0)
    min_quality_score: float | None = Field(default=None, ge=0.0, le=100.0)
    updated_within: UpdatedWithin = Field(
        default=UpdatedWithin.ALL,
        description="Restrict to datasets updated within this window.",
    )

    @model_validator(mode="after")
    def _validate_size_bounds(self) -> SearchFilters:
        if (
            self.min_size_bytes is not None
            and self.max_size_bytes is not None
            and self.min_size_bytes > self.max_size_bytes
        ):
            raise ValueError("min_size_bytes must be ≤ max_size_bytes")
        return self

    @property
    def updated_within_days(self) -> int | None:
        """The cutoff in days, or ``None`` for "no time filter"."""
        return UPDATED_WITHIN_DAYS[self.updated_within]
