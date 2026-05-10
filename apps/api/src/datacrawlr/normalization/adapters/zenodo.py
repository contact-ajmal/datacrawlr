"""Zenodo → canonical Dataset adapter.

Zenodo metadata is rich and reasonably consistent, but a few transforms
are needed:

    - ``description`` is HTML; we strip tags + decode entities so the
      stored ``long_description`` is plain text suitable for OpenSearch
      tokenization. Loss-of-formatting is fine for indexing.
    - ``related_identifiers`` get partitioned: ``isDerivedFrom`` /
      ``isVersionOf`` go into ``derived_from``; everything else goes into
      ``related_to``.
    - Modality is heuristic from the file extensions of attached files
      (Zenodo doesn't surface a modality concept). Mixed buckets →
      ``MULTIMODAL``; nothing recognized → ``OTHER``.
"""

from __future__ import annotations

import html
import os
import re
from datetime import UTC, datetime
from typing import Any

from datacrawlr.connectors.base import RawDataset
from datacrawlr.models.dataset import Creator, Dataset
from datacrawlr.models.enums import (
    AccessType,
    LicenseType,
    Modality,
    SourcePlatform,
)
from datacrawlr.normalization.adapters._registry import register_adapter

# --------------------------------------------------------------------------
# Constants
# --------------------------------------------------------------------------

_HTML_TAG_RE = re.compile(r"<[^>]+>")
_WHITESPACE_RE = re.compile(r"\s+")

_IMAGE_EXTS = frozenset({"jpg", "jpeg", "png", "tif", "tiff", "gif", "webp", "bmp", "svg"})
_AUDIO_EXTS = frozenset({"wav", "mp3", "flac", "ogg", "aac", "m4a", "opus"})
_VIDEO_EXTS = frozenset({"mp4", "avi", "mov", "mkv", "webm", "wmv"})
_TABULAR_EXTS = frozenset({"csv", "tsv", "xlsx", "xls", "parquet", "arff", "feather"})
_TEXT_EXTS = frozenset({"txt", "json", "jsonl", "ndjson", "md", "rst", "xml", "html", "rtf"})
_DOCUMENT_EXTS = frozenset({"pdf", "doc", "docx"})

_ACCESS_RIGHTS: dict[str, AccessType] = {
    "open": AccessType.PUBLIC,
    "embargoed": AccessType.RESTRICTED,
    "restricted": AccessType.RESTRICTED,
    "closed": AccessType.RESTRICTED,
}

_LICENSE_TYPE: dict[str, LicenseType] = {
    "cc-zero": LicenseType.PUBLIC_DOMAIN,
    "cc0-1.0": LicenseType.PUBLIC_DOMAIN,
    "cc-by-4.0": LicenseType.PERMISSIVE,
    "cc-by": LicenseType.PERMISSIVE,
    "cc-by-3.0": LicenseType.PERMISSIVE,
    "cc-by-sa-4.0": LicenseType.COPYLEFT,
    "cc-by-sa": LicenseType.COPYLEFT,
    "cc-by-nc-4.0": LicenseType.NON_COMMERCIAL,
    "cc-by-nc-sa-4.0": LicenseType.NON_COMMERCIAL,
    "cc-by-nd-4.0": LicenseType.RESTRICTIVE,
    "mit": LicenseType.PERMISSIVE,
    "apache-2.0": LicenseType.PERMISSIVE,
    "bsd-3-clause": LicenseType.PERMISSIVE,
    "gpl-3.0": LicenseType.COPYLEFT,
    "agpl-3.0": LicenseType.COPYLEFT,
    "other-open": LicenseType.PERMISSIVE,
    "other-closed": LicenseType.PROPRIETARY,
}

_DERIVED_RELATIONS = frozenset({"isderivedfrom", "isversionof"})


# --------------------------------------------------------------------------
# Adapter
# --------------------------------------------------------------------------


def adapt(raw: RawDataset) -> Dataset:
    payload = raw.payload
    record_id = str(payload.get("id") or raw.source_native_id)
    metadata = payload.get("metadata") or {}
    files = payload.get("files") or []
    links = payload.get("links") or {}

    name = (metadata.get("title") or "").strip() or f"zenodo-{record_id}"
    long_description = _strip_html(metadata.get("description"))
    description_one_line = long_description.splitlines()[0][:280] if long_description else name

    creators = _parse_creators(metadata.get("creators"))
    keywords = [str(k).strip() for k in (metadata.get("keywords") or []) if str(k).strip()]
    communities = _coerce_community_ids(metadata.get("communities"))
    tags = _dedup(keywords + communities)

    licence_id = _coerce_str(_extract_license(metadata))

    access_type = _ACCESS_RIGHTS.get(
        str(metadata.get("access_right") or "").lower(),
        AccessType.PUBLIC,
    )
    doi = _coerce_str(payload.get("doi") or metadata.get("doi"))
    citation = _coerce_str(metadata.get("citation"))

    derived_from, related_to = _split_related(metadata.get("related_identifiers"))

    file_formats, num_files, size_bytes = _summarize_files(files)
    modality = _modality_from_files(files)

    indexed_at = datetime.now(UTC)
    created_at = _parse_iso(metadata.get("publication_date") or payload.get("created"))
    updated_at = _parse_iso(payload.get("updated") or metadata.get("modified")) or created_at

    source_url = (
        links.get("html") or links.get("self_html") or f"https://zenodo.org/records/{record_id}"
    )

    data: dict[str, Any] = {
        "dataset_id": f"zenodo-{record_id}",
        "slug": f"zenodo-{record_id}",
        "name": name,
        "description": description_one_line,
        "long_description": long_description,
        "source_platform": SourcePlatform.ZENODO.value,
        "source_url": source_url,
        "source_native_id": record_id,
        "license": licence_id,
        "license_type": _LICENSE_TYPE.get((licence_id or "").lower()),
        "access_type": access_type,
        "citation": citation,
        "doi": doi,
        "creators": creators,
        "tags": tags,
        "modality": modality,
        "domain": communities,
        "file_formats": file_formats,
        "language": _coerce_languages(metadata.get("language")),
        "size_bytes": size_bytes,
        "num_files": num_files,
        "created_at": created_at,
        "updated_at": updated_at,
        "indexed_at": indexed_at,
        "last_seen_at": indexed_at,
        "api_available": True,
        "benchmark_available": False,
        "derived_from": derived_from,
        "related_to": related_to,
        "metadata_quality_score": _compute_quality(metadata, files, doi),
        "freshness_score": _compute_freshness(updated_at, indexed_at),
        "popularity_score": _compute_popularity(payload.get("stats")),
    }
    return Dataset.model_validate(data)


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------


def _strip_html(value: object) -> str | None:
    if not isinstance(value, str) or not value:
        return None
    no_tags = _HTML_TAG_RE.sub(" ", value)
    decoded = html.unescape(no_tags)
    cleaned = _WHITESPACE_RE.sub(" ", decoded).strip()
    return cleaned or None


def _parse_creators(value: object) -> list[Creator]:
    if not isinstance(value, list):
        return []
    out: list[Creator] = []
    for entry in value:
        if not isinstance(entry, dict):
            continue
        name = entry.get("name")
        if not name:
            continue
        out.append(
            Creator(
                name=str(name).strip(),
                affiliation=_coerce_str(entry.get("affiliation")),
                orcid=_coerce_str(entry.get("orcid")),
            )
        )
    return out


def _coerce_community_ids(value: object) -> list[str]:
    if not isinstance(value, list):
        return []
    out: list[str] = []
    for entry in value:
        if isinstance(entry, dict):
            ident = entry.get("id") or entry.get("identifier")
            if ident:
                out.append(str(ident))
        elif isinstance(entry, str):
            out.append(entry)
    return _dedup(out)


def _coerce_languages(value: object) -> list[str]:
    if value is None:
        return []
    if isinstance(value, list):
        return _dedup([str(v) for v in value if v])
    return [str(value)]


def _coerce_str(value: object) -> str | None:
    if value is None:
        return None
    if isinstance(value, dict):
        # Some records express license as {"id": "cc-by-4.0"} or similar.
        ident = value.get("id") or value.get("identifier")
        return str(ident).strip() if ident else None
    s = str(value).strip()
    return s or None


def _extract_license(metadata: dict[str, Any]) -> str | None:
    licence = metadata.get("license")
    if isinstance(licence, dict):
        return licence.get("id") or licence.get("identifier") or licence.get("title")
    if isinstance(licence, str):
        return licence
    return None


def _split_related(values: object) -> tuple[list[str], list[str]]:
    """Partition Zenodo's related_identifiers into derived_from / related_to."""
    if not isinstance(values, list):
        return [], []
    derived: list[str] = []
    related: list[str] = []
    for entry in values:
        if not isinstance(entry, dict):
            continue
        ident = entry.get("identifier")
        if not ident:
            continue
        relation = str(entry.get("relation") or "").lower()
        target = str(ident).strip()
        if not target:
            continue
        if relation in _DERIVED_RELATIONS:
            derived.append(target)
        else:
            related.append(target)
    return _dedup(derived), _dedup(related)


def _summarize_files(files: list[dict[str, Any]]) -> tuple[list[str], int | None, int | None]:
    if not files:
        return [], None, None
    extensions: set[str] = set()
    total_size = 0
    saw_size = False
    for f in files:
        if not isinstance(f, dict):
            continue
        size = f.get("size") or f.get("filesize")
        if isinstance(size, int) and size >= 0:
            total_size += size
            saw_size = True
        ext = _extension_for(f)
        if ext:
            extensions.add(ext)
    return (
        sorted(extensions),
        len(files) or None,
        total_size if saw_size else None,
    )


def _extension_for(f: dict[str, Any]) -> str | None:
    type_field = f.get("type")
    if isinstance(type_field, str) and type_field:
        return type_field.lstrip(".").lower()
    key = f.get("key") or f.get("filename") or ""
    if not isinstance(key, str):
        return None
    _, ext = os.path.splitext(key)
    return ext.lstrip(".").lower() or None


def _modality_from_files(files: list[dict[str, Any]]) -> Modality:
    extensions = {ext for f in files if (ext := _extension_for(f))}
    if not extensions:
        return Modality.OTHER

    matches: list[Modality] = []
    if extensions & _IMAGE_EXTS:
        matches.append(Modality.IMAGE)
    if extensions & _AUDIO_EXTS:
        matches.append(Modality.AUDIO)
    if extensions & _VIDEO_EXTS:
        matches.append(Modality.VIDEO)
    if extensions & _TABULAR_EXTS:
        matches.append(Modality.TABULAR)
    if extensions & (_TEXT_EXTS | _DOCUMENT_EXTS):
        matches.append(Modality.TEXT)

    if len(matches) > 1:
        return Modality.MULTIMODAL
    if len(matches) == 1:
        return matches[0]
    return Modality.OTHER


def _compute_quality(
    metadata: dict[str, Any], files: list[dict[str, Any]], doi: str | None
) -> float:
    signals = [
        bool(metadata.get("description")),
        bool(metadata.get("creators")),
        bool(metadata.get("license")),
        bool(metadata.get("keywords")),
        bool(metadata.get("publication_date")),
        bool(doi),
        bool(files),
    ]
    return round(100.0 * sum(signals) / len(signals), 2)


def _compute_freshness(updated_at: datetime | None, indexed_at: datetime) -> float:
    if updated_at is None:
        return 50.0
    delta_days = max(0.0, (indexed_at - updated_at).total_seconds() / 86_400)
    return round(max(0.0, 100.0 * (1 - min(delta_days, 365.0) / 365.0)), 2)


def _compute_popularity(stats: object) -> float:
    if not isinstance(stats, dict):
        return 50.0
    downloads = int(stats.get("downloads") or stats.get("unique_downloads") or 0)
    views = int(stats.get("views") or stats.get("unique_views") or 0)
    score = downloads * 5 + views
    if score <= 0:
        return 50.0
    import math

    return min(100.0, round(math.log10(score + 1) * 18.0, 2))


def _parse_iso(value: object) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        # Zenodo publication_date is often "YYYY-MM-DD"; bare dates parse fine.
        try:
            parsed = datetime.fromisoformat(f"{value}T00:00:00+00:00")
        except ValueError:
            return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed


def _dedup(items: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for item in items:
        if item and item not in seen:
            seen.add(item)
            out.append(item)
    return out


# --------------------------------------------------------------------------
# Registration
# --------------------------------------------------------------------------

register_adapter(SourcePlatform.ZENODO, adapt)
