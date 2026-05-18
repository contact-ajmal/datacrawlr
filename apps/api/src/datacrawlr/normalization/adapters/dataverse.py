"""Dataverse → canonical Dataset adapter.

The search-row payload (which is what we adapt in the hot path) carries:

    name, description, global_id (``doi:...``), url, published_at,
    publisher, subjects[], keywords[], producers[], fileCount,
    name_of_dataverse, createdAt, updatedAt

It does *not* include author lists, license blocks, or file metadata —
the per-dataset endpoint has those, and we fold its output into the
same shape via ``DataverseConnector._normalise_detail`` so this adapter
only needs to handle one input dialect.
"""

from __future__ import annotations

import math
import re
from datetime import UTC, datetime
from typing import Any

from datacrawlr.connectors.base import RawDataset
from datacrawlr.connectors.dataverse import INSTANCE_NAME_KEY
from datacrawlr.models.dataset import Creator, Dataset
from datacrawlr.models.enums import AccessType, Modality, SourcePlatform
from datacrawlr.normalization.adapters.base import BaseAdapter
from datacrawlr.normalization.license_map import normalize_license
from datacrawlr.normalization.validators import (
    MAX_DESCRIPTION_LENGTH,
    MAX_LONG_DESCRIPTION_LENGTH,
    MAX_NAME_LENGTH,
)
from datacrawlr.utils.logger import get_logger

log = get_logger(__name__)


_HTML_TAG_RE = re.compile(r"<[^>]+>")
_WHITESPACE_RE = re.compile(r"\s+")


class DataverseAdapter(BaseAdapter):
    source_platform = SourcePlatform.DATAVERSE

    def adapt(self, raw: RawDataset) -> Dataset:
        payload = raw.payload
        instance = (
            (payload.get(INSTANCE_NAME_KEY) or "dataverse")
            .strip()
            .lower()
            or "dataverse"
        )
        global_id = str(payload.get("global_id") or raw.source_native_id).strip()
        local_id = _doi_to_slug(global_id)
        slug = f"dataverse-{instance}-{local_id}".lower()

        title = (str(payload.get("name") or local_id)).strip() or local_id
        long_description = _strip_html(payload.get("description"))
        description_one_line = _first_line(long_description) or title

        creators = _parse_producers(payload.get("producers"))

        tags = _coerce_strs(payload.get("keywords"))
        domain = _coerce_strs(payload.get("subjects"))

        organization = _coerce_str(
            payload.get("publisher") or payload.get("name_of_dataverse")
        )

        # The search endpoint exposes ``fileCount`` but no per-file
        # metadata, so we report a count and leave the rest blank. The
        # ``files`` array shows up on the detail-normalised payload only
        # when something deliberately fetches it.
        file_count = _coerce_int(payload.get("fileCount"))

        indexed_at = datetime.now(UTC)
        published = _parse_iso(payload.get("published_at") or payload.get("publishedAt"))
        created_at = _parse_iso(payload.get("createdAt")) or published
        updated_at = _parse_iso(payload.get("updatedAt")) or published

        canonical_license, license_type = normalize_license(payload.get("license"))

        version_value = payload.get("majorVersion")
        minor_value = payload.get("minorVersion")
        version_str: str | None
        if version_value is not None:
            version_str = (
                f"{version_value}.{minor_value}" if minor_value is not None else str(version_value)
            )
        else:
            version_str = None

        access_type = AccessType.PUBLIC

        data: dict[str, Any] = {
            "dataset_id": slug,
            "slug": slug,
            "name": _cap(title, MAX_NAME_LENGTH) or title,
            "description": _cap(description_one_line, MAX_DESCRIPTION_LENGTH)
            or description_one_line,
            "long_description": _cap(long_description, MAX_LONG_DESCRIPTION_LENGTH) or None,
            "source_platform": SourcePlatform.DATAVERSE.value,
            "source_url": str(raw.source_url),
            "source_native_id": global_id,
            "license": canonical_license,
            "license_type": license_type,
            "access_type": access_type,
            "citation": _coerce_str(payload.get("citation")),
            "doi": _extract_doi(global_id),
            "creators": creators,
            "organization": organization,
            "tags": tags,
            "domain": domain,
            # No file metadata in the search row; default to OTHER and
            # leave file_formats empty. A later sweep can re-fetch the
            # detail and upgrade modality.
            "modality": Modality.OTHER,
            "num_files": file_count,
            "created_at": created_at,
            "updated_at": updated_at,
            "indexed_at": indexed_at,
            "last_seen_at": indexed_at,
            "version": version_str,
            "api_available": True,
            "benchmark_available": False,
            "popularity_score": _compute_popularity(payload),
            "freshness_score": _compute_freshness(updated_at, indexed_at),
            # metadata_quality_score is overwritten by the pipeline.
            "metadata_quality_score": 0.0,
        }
        return Dataset.model_validate(data)


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------


def _strip_html(value: object) -> str:
    if not isinstance(value, str) or not value:
        return ""
    text = _HTML_TAG_RE.sub(" ", value)
    return _WHITESPACE_RE.sub(" ", text).strip()


def _first_line(text: str) -> str:
    if not text:
        return ""
    line = text.splitlines()[0].strip()
    return _WHITESPACE_RE.sub(" ", line)


def _cap(value: str | None, limit: int) -> str | None:
    if value is None:
        return None
    return value if len(value) <= limit else value[: limit - 1] + "…"


def _coerce_str(value: object) -> str | None:
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


def _coerce_int(value: object) -> int | None:
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, int | float):
        return int(value)
    if isinstance(value, str) and value.strip():
        try:
            return int(value)
        except ValueError:
            return None
    return None


def _coerce_strs(value: object) -> list[str]:
    if not isinstance(value, list):
        return []
    out: list[str] = []
    seen: set[str] = set()
    for item in value:
        if not isinstance(item, str):
            continue
        cleaned = item.strip()
        if cleaned and cleaned not in seen:
            seen.add(cleaned)
            out.append(cleaned)
    return out


def _parse_producers(value: Any) -> list[Creator]:
    """Producers + (when present) authors fold into the canonical creators."""
    if not isinstance(value, list):
        return []
    out: list[Creator] = []
    seen: set[str] = set()
    for entry in value:
        name: str | None = None
        if isinstance(entry, str):
            name = entry.strip()
        elif isinstance(entry, dict):
            name = (
                entry.get("name")
                or entry.get("producerName", {}).get("value")
                or ""
            ).strip() or None
        if name and name not in seen:
            seen.add(name)
            out.append(Creator(name=name))
    return out


_DOI_PREFIX = "doi:"


def _extract_doi(global_id: str) -> str | None:
    """``global_id`` is the persistent identifier, usually ``doi:10.../...``."""
    if not isinstance(global_id, str):
        return None
    cleaned = global_id.strip()
    if not cleaned:
        return None
    lowered = cleaned.lower()
    if lowered.startswith(_DOI_PREFIX):
        return cleaned[len(_DOI_PREFIX) :].strip()
    return None


def _doi_to_slug(global_id: str) -> str:
    """Slug-safe form of the persistent id (lowercased, ``/`` → ``-``)."""
    cleaned = global_id.replace("doi:", "").replace("DOI:", "")
    cleaned = cleaned.replace("/", "-").replace(".", "-").replace(":", "-").lower()
    return re.sub(r"-{2,}", "-", cleaned).strip("-") or "unknown"


def _parse_iso(value: object) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed


def _compute_popularity(payload: dict[str, Any]) -> float:
    """No download counts in the public API — fall back to structural
    signals (DOI present, files present, organization present)."""
    file_count = _coerce_int(payload.get("fileCount")) or 0
    has_doi = isinstance(payload.get("global_id"), str) and payload["global_id"].lower().startswith(
        "doi:"
    )
    has_org = bool(_coerce_str(payload.get("publisher")))
    score = file_count * 2 + (15 if has_doi else 0) + (10 if has_org else 0)
    if score <= 0:
        return 0.0
    return min(100.0, math.log10(score + 1) * 28.0)


def _compute_freshness(updated_at: datetime | None, indexed_at: datetime) -> float:
    if updated_at is None:
        return 50.0
    delta_days = max(0.0, (indexed_at - updated_at).total_seconds() / 86_400)
    return round(max(0.0, 100.0 * (1 - min(delta_days, 365.0) / 365.0)), 2)


# Back-compat: tests + the registry import this name.
adapt = DataverseAdapter().adapt


__all__ = ["DataverseAdapter", "adapt"]
