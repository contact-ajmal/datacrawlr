"""CKAN package → canonical Dataset adapter.

One adapter serves every CKAN-flavoured portal. Slug namespacing comes
from the ``__portal_name__`` key the connector threads through the
payload — without it, two different portals could collide on the same
package ``name`` (very common for boilerplate slugs like
``traffic-stats``).

Modality inference is best-effort from ``resources[].format``: CKAN
portals overwhelmingly host tabular CSVs, but image/audio/video archives
do show up and we surface them where the format string is unambiguous.
"""

from __future__ import annotations

import math
import re
from datetime import UTC, datetime
from typing import Any

from datacrawlr.connectors.base import RawDataset
from datacrawlr.connectors.ckan import PORTAL_NAME_KEY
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


# --------------------------------------------------------------------------
# Modality from resource formats
#
# CKAN's ``format`` strings are free-form — every portal writes them
# differently ("CSV" vs "text/csv" vs "csv"). We lowercase + look up.
# --------------------------------------------------------------------------

_TABULAR_FORMATS = frozenset(
    {"csv", "tsv", "xls", "xlsx", "ods", "parquet", "feather", "json", "geojson"}
)
_IMAGE_FORMATS = frozenset({"jpg", "jpeg", "png", "tif", "tiff", "gif", "bmp", "webp"})
_AUDIO_FORMATS = frozenset({"wav", "mp3", "flac", "ogg", "m4a"})
_VIDEO_FORMATS = frozenset({"mp4", "mov", "avi", "mkv", "webm"})
_TEXT_FORMATS = frozenset({"txt", "html", "xml", "rdf", "rtf", "md"})
_DOCUMENT_FORMATS = frozenset({"pdf", "doc", "docx"})


# MIME-style values get normalised to their bare extension before lookup.
_MIME_SUFFIX_RE = re.compile(r"^[a-z]+/(.+)$")


_WHITESPACE_RE = re.compile(r"\s+")


# --------------------------------------------------------------------------
# Adapter
# --------------------------------------------------------------------------


class CKANAdapter(BaseAdapter):
    """Map a CKAN ``package`` payload onto the canonical Dataset."""

    source_platform = SourcePlatform.CKAN

    def adapt(self, raw: RawDataset) -> Dataset:
        payload = raw.payload
        portal_name = (payload.get(PORTAL_NAME_KEY) or "ckan").strip() or "ckan"
        package_id = (
            str(payload.get("name") or payload.get("id") or raw.source_native_id)
            .strip()
            .lower()
        )
        slug = _slugify(f"ckan-{portal_name}-{package_id}")

        title = (
            str(payload.get("title") or payload.get("name") or package_id).strip()
            or package_id
        )
        notes = str(payload.get("notes") or "").strip()
        description_one_line = _first_line(notes) or title

        canonical_license, license_type = normalize_license(
            _coerce_license(payload)
        )
        creators = _parse_creators(payload)
        tags = _parse_tags(payload.get("tags"))
        domain = _parse_groups(payload.get("groups"))
        resources = _coerce_resources(payload.get("resources"))
        file_formats, num_files, download_url, total_bytes = _summarize_resources(resources)
        modality = _pick_modality(file_formats)
        organization = _coerce_organization(payload.get("organization"))

        indexed_at = datetime.now(UTC)
        created_at = _parse_iso(payload.get("metadata_created"))
        updated_at = _parse_iso(payload.get("metadata_modified")) or created_at

        # CKAN packages are public by default; ``private`` is the only
        # widespread flag, and it only ever appears for ETL drafts that
        # the connector typically wouldn't surface in package_search.
        access_type = (
            AccessType.RESTRICTED if bool(payload.get("private")) else AccessType.PUBLIC
        )

        version_raw = payload.get("version")
        version_str = (
            str(version_raw).strip()
            if isinstance(version_raw, str | int | float) and str(version_raw).strip()
            else None
        )

        extras = _parse_extras(payload.get("extras"))
        geographic_scope = extras.get("geographic_scope") or _coerce_geo(
            extras.get("spatial_text") or extras.get("spatial")
        )
        update_frequency = extras.get("update_frequency") or extras.get("frequency")

        data: dict[str, Any] = {
            "dataset_id": slug,
            "slug": slug,
            "name": _cap(title, MAX_NAME_LENGTH) or title,
            "description": _cap(description_one_line, MAX_DESCRIPTION_LENGTH)
            or description_one_line,
            "long_description": _cap(notes, MAX_LONG_DESCRIPTION_LENGTH) or None,
            "source_platform": SourcePlatform.CKAN.value,
            "source_url": str(raw.source_url),
            "source_native_id": package_id,
            "download_url": download_url,
            "license": canonical_license,
            "license_type": license_type,
            "access_type": access_type,
            "creators": creators,
            "organization": organization,
            "tags": tags,
            "domain": domain,
            "modality": modality,
            "file_formats": file_formats,
            "num_files": num_files,
            "size_bytes": total_bytes,
            "geographic_scope": geographic_scope,
            "created_at": created_at,
            "updated_at": updated_at,
            "indexed_at": indexed_at,
            "last_seen_at": indexed_at,
            "version": version_str,
            "update_frequency": update_frequency,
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


def _slugify(value: str) -> str:
    cleaned = value.replace("/", "-").replace(" ", "-").lower()
    return re.sub(r"-{2,}", "-", cleaned)


def _cap(value: str | None, limit: int) -> str | None:
    if value is None:
        return None
    return value if len(value) <= limit else value[: limit - 1] + "…"


def _first_line(text: str) -> str:
    if not text:
        return ""
    line = text.splitlines()[0].strip()
    return _WHITESPACE_RE.sub(" ", line)


def _coerce_license(payload: dict[str, Any]) -> str | None:
    for key in ("license_id", "license_title", "license"):
        value = payload.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


def _parse_creators(payload: dict[str, Any]) -> list[Creator]:
    """Best-effort author + maintainer extraction.

    CKAN packages expose ``author``, ``maintainer``, and optional emails.
    Some portals stash creators in ``extras`` under ad-hoc keys; we don't
    chase those — the upstream-derived fields cover the common case.
    """
    out: list[Creator] = []
    seen: set[str] = set()
    for key in ("author", "maintainer"):
        name = payload.get(key)
        if isinstance(name, str) and (cleaned := name.strip()):
            if cleaned in seen:
                continue
            seen.add(cleaned)
            out.append(Creator(name=cleaned))
    return out


def _coerce_organization(value: Any) -> str | None:
    if isinstance(value, dict):
        for key in ("title", "name"):
            field = value.get(key)
            if isinstance(field, str) and field.strip():
                return field.strip()
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


def _parse_tags(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    out: list[str] = []
    seen: set[str] = set()
    for tag in value:
        name: str | None = None
        if isinstance(tag, dict):
            name = (tag.get("display_name") or tag.get("name") or "").strip() or None
        elif isinstance(tag, str):
            name = tag.strip()
        if name and name not in seen:
            seen.add(name)
            out.append(name)
    return out


def _parse_groups(value: Any) -> list[str]:
    """Groups become domains — the CKAN concept that's closest to a topic."""
    if not isinstance(value, list):
        return []
    out: list[str] = []
    seen: set[str] = set()
    for group in value:
        if not isinstance(group, dict):
            continue
        name = (group.get("title") or group.get("display_name") or group.get("name") or "").strip()
        if name and name not in seen:
            seen.add(name)
            out.append(name)
    return out


def _coerce_resources(value: Any) -> list[dict[str, Any]]:
    if not isinstance(value, list):
        return []
    return [r for r in value if isinstance(r, dict)]


def _summarize_resources(
    resources: list[dict[str, Any]],
) -> tuple[list[str], int | None, str | None, int | None]:
    """Reduce a package's ``resources`` to (formats, count, download_url, size).

    Returns:
        formats: deduped list of lowercased format extensions
        count: ``len(resources)`` or ``None`` if empty
        download_url: the first non-empty ``url`` from the array
        size_bytes: summed ``size`` across resources, or ``None`` if all blank
    """
    formats: list[str] = []
    seen_fmt: set[str] = set()
    download_url: str | None = None
    total_size: int | None = None
    for resource in resources:
        ext = _normalize_format(resource.get("format"))
        if ext and ext not in seen_fmt:
            seen_fmt.add(ext)
            formats.append(ext)
        if download_url is None:
            url = resource.get("url")
            if isinstance(url, str) and url.strip():
                download_url = url.strip()
        size = resource.get("size")
        if isinstance(size, int | float) and size > 0:
            total_size = (total_size or 0) + int(size)
    return formats, (len(resources) if resources else None), download_url, total_size


def _normalize_format(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    cleaned = value.strip().lower()
    if not cleaned:
        return None
    match = _MIME_SUFFIX_RE.match(cleaned)
    if match:
        cleaned = match.group(1)
    cleaned = cleaned.split(";", 1)[0].strip()
    cleaned = cleaned.lstrip(".")
    return cleaned or None


def _pick_modality(formats: list[str]) -> Modality:
    candidates: list[Modality] = []
    for fmt in formats:
        if fmt in _TABULAR_FORMATS:
            candidates.append(Modality.TABULAR)
        elif fmt in _IMAGE_FORMATS:
            candidates.append(Modality.IMAGE)
        elif fmt in _AUDIO_FORMATS:
            candidates.append(Modality.AUDIO)
        elif fmt in _VIDEO_FORMATS:
            candidates.append(Modality.VIDEO)
        elif fmt in _TEXT_FORMATS or fmt in _DOCUMENT_FORMATS:
            candidates.append(Modality.TEXT)
    if not candidates:
        # Default for CKAN portals is overwhelmingly tabular open data.
        return Modality.TABULAR
    unique = list(dict.fromkeys(candidates))
    if len(unique) > 1:
        return Modality.MULTIMODAL
    return unique[0]


def _parse_extras(value: Any) -> dict[str, str]:
    """CKAN packages carry free-form ``extras`` as ``[{key, value}, ...]``."""
    out: dict[str, str] = {}
    if not isinstance(value, list):
        return out
    for entry in value:
        if not isinstance(entry, dict):
            continue
        key = entry.get("key")
        val = entry.get("value")
        if isinstance(key, str) and isinstance(val, str) and val.strip():
            out[key.strip().lower()] = val.strip()
    return out


def _coerce_geo(value: Any) -> list[str] | None:
    """``spatial_text`` is occasionally an ISO 3166 code, sometimes prose.

    We accept short uppercase tokens only — anything longer becomes
    noise on the frontend filter.
    """
    if not isinstance(value, str):
        return None
    token = value.strip()
    if not token:
        return None
    if 2 <= len(token) <= 3 and token.isalpha():
        return [token.upper()]
    return None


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
    """CKAN doesn't expose downloads or stars in core. Fall back to a
    coarse "has resources" signal: more resources + an organization →
    likely more useful → slightly higher score."""
    resources = payload.get("resources")
    resource_count = len(resources) if isinstance(resources, list) else 0
    has_org = bool(_coerce_organization(payload.get("organization")))
    score = resource_count * 3 + (10 if has_org else 0)
    if score <= 0:
        return 0.0
    return min(100.0, math.log10(score + 1) * 30.0)


def _compute_freshness(updated_at: datetime | None, indexed_at: datetime) -> float:
    if updated_at is None:
        return 50.0
    delta_days = max(0.0, (indexed_at - updated_at).total_seconds() / 86_400)
    return round(max(0.0, 100.0 * (1 - min(delta_days, 365.0) / 365.0)), 2)


# Back-compat: tests + the registry import this name.
adapt = CKANAdapter().adapt


__all__ = ["CKANAdapter", "adapt"]
