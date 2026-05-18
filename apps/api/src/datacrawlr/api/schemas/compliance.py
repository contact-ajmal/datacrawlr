"""Public + admin schemas for the compliance surface (Phase 11.1)."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, HttpUrl
from pydantic.alias_generators import to_camel


def _camel_config() -> ConfigDict:
    return ConfigDict(
        alias_generator=to_camel,
        populate_by_name=True,
        from_attributes=True,
    )


# --------------------------------------------------------------------------
# Enums
# --------------------------------------------------------------------------


class TakedownReason(StrEnum):
    """Closed set the public form drops down to. ``other`` is the
    catch-all when the submitter's grievance doesn't fit the buckets."""

    COPYRIGHT = "copyright"
    LICENSE_VIOLATION = "license_violation"
    INCORRECT_METADATA = "incorrect_metadata"
    OTHER = "other"


class TakedownStatus(StrEnum):
    """Operator-facing status. ``open`` (legacy) is preserved for rows
    created by the Phase 7.3 admin form; new submissions start at
    ``pending``."""

    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    OPEN = "open"  # legacy
    AUTO_FLAGGED = "auto_flagged"


# --------------------------------------------------------------------------
# Public takedown submission
# --------------------------------------------------------------------------


class PublicTakedownRequest(BaseModel):
    """Inbound POST /v1/takedowns body.

    Either ``dataset_id`` or ``slug`` must be supplied — we resolve the
    canonical row from whichever lands. The model validates email
    syntax via :class:`EmailStr` (which transitively requires the
    ``email-validator`` package, already pulled in by FastAPI's
    standard extra).
    """

    model_config = _camel_config()

    dataset_id: str | None = None
    slug: str | None = None
    requester_email: EmailStr
    requester_name: str = Field(min_length=1, max_length=255)
    reason: TakedownReason
    details: str = Field(min_length=1, max_length=5_000)
    evidence_url: HttpUrl | None = None


class PublicTakedownResponse(BaseModel):
    """Returned on success. We surface the ``id`` so the submitter can
    reference it in subsequent correspondence; the rest is a thin
    receipt — no operator notes, no PII echo beyond what they sent."""

    model_config = _camel_config()

    id: str
    status: Literal["pending"] = "pending"
    received_at: datetime
    message: str = (
        "Your takedown request has been received. "
        "An operator will review and respond within 7 business days."
    )


# --------------------------------------------------------------------------
# Admin
# --------------------------------------------------------------------------


class TakedownDetailResponse(BaseModel):
    """Full takedown row, admin-only."""

    model_config = _camel_config()

    id: str
    dataset_id: str | None
    slug: str | None = None
    requester_email: str | None
    requester_name: str | None
    requested_by: str
    reason: str
    reason_code: str | None
    details: str | None
    evidence_url: str | None
    status: str
    requested_at: datetime
    resolved_at: datetime | None = None
    resolved_by: str | None = None
    notes: str | None = None


class TakedownDecisionRequest(BaseModel):
    """Body for approve/reject. ``resolved_by`` identifies the operator
    (free-form — your admin shell user, an OIDC subject, etc.)."""

    model_config = _camel_config()

    resolved_by: str = Field(min_length=1, max_length=255)
    notes: str | None = None


class LicenseFlagResponse(BaseModel):
    """Admin row in GET /v1/admin/license-flags."""

    model_config = _camel_config()

    id: str
    dataset_id: str
    slug: str
    name: str
    risk_level: str
    license: str | None
    flagged_at: datetime
    status: str


# --------------------------------------------------------------------------
# Public transparency
# --------------------------------------------------------------------------


class TransparencyResponse(BaseModel):
    """Public, aggregate-only stats. No PII; no per-dataset identifiers."""

    model_config = _camel_config()

    total_takedowns_received: int = 0
    total_takedowns_approved: int = 0
    total_takedowns_rejected: int = 0
    total_takedowns_pending: int = 0
    total_datasets_removed: int = 0
    top_reasons: dict[str, int] = Field(default_factory=dict)
    last_updated_at: datetime | None = None


__all__ = [
    "LicenseFlagResponse",
    "PublicTakedownRequest",
    "PublicTakedownResponse",
    "TakedownDecisionRequest",
    "TakedownDetailResponse",
    "TakedownReason",
    "TakedownStatus",
    "TransparencyResponse",
]
