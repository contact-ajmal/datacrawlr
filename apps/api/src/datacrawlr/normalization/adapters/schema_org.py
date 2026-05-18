"""Schema.org Dataset → canonical Dataset adapter.

The JSON-LD Dataset vocabulary is well-defined but every publisher
serialises it slightly differently. Common shape variations we handle:

    * ``creator`` may be one Person, an array of Persons, or a string
    * ``license`` is sometimes a URL, sometimes a CC name, sometimes an
      object with ``url`` + ``name``
    * ``keywords`` is sometimes a comma-separated string, sometimes a
      list of strings, sometimes a list of objects with ``name``
    * ``distribution`` may be present, missing, or a single dict
    * ``identifier`` is a DOI when prefixed with ``doi:`` or
      ``10.``; otherwise we ignore it for our DOI field
"""

from __future__ import annotations

import hashlib
import math
import re
from datetime import UTC, datetime
from typing import Any

from datacrawlr.connectors.base import RawDataset
from datacrawlr.connectors.schema_org import PORTAL_NAME_KEY, SOURCE_URL_KEY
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


_DOI_PATTERN = re.compile(r"\b(10\.\d{4,9}/[^\s\"'<>]+)", re.IGNORECASE)
_WHITESPACE_RE = re.compile(r"\s+")


# Distribution format → modality. Schema.org uses MIME types and bare
# extensions interchangeably; we strip the MIME prefix when present.
_FORMAT_MODALITIES: dict[str, Modality] = {
    "csv": Modality.TABULAR,
    "tsv": Modality.TABULAR,
    "xlsx": Modality.TABULAR,
    "xls": Modality.TABULAR,
    "parquet": Modality.TABULAR,
    "json": Modality.TEXT,
    "jsonl": Modality.TEXT,
    "txt": Modality.TEXT,
    "pdf": Modality.TEXT,
    "xml": Modality.TEXT,
    "jpg": Modality.IMAGE,
    "jpeg": Modality.IMAGE,
    "png": Modality.IMAGE,
    "tif": Modality.IMAGE,
    "tiff": Modality.IMAGE,
    "wav": Modality.AUDIO,
    "mp3": Modality.AUDIO,
    "flac": Modality.AUDIO,
    "mp4": Modality.VIDEO,
    "geojson": Modality.GRAPH,
}


class SchemaOrgAdapter(BaseAdapter):
    source_platform = SourcePlatform.SCHEMA_ORG

    def adapt(self, raw: RawDataset) -> Dataset:
        payload = raw.payload
        portal_name = (payload.get(PORTAL_NAME_KEY) or "schemaorg").strip() or "schemaorg"
        page_url = str(payload.get(SOURCE_URL_KEY) or raw.source_url)

        title = _coerce_str(payload.get("name")) or "untitled-dataset"
        long_description = _coerce_str(payload.get("description")) or ""
        description_one_line = _first_line(long_description) or title

        canonical_license, license_type = normalize_license(
            _coerce_license(payload.get("license"))
        )
        creators = _parse_creators(payload.get("creator") or payload.get("author"))
        tags = _parse_keywords(payload.get("keywords"))
        domain = _parse_about(payload.get("about"))
        organization = _parse_organization(payload.get("includedInDataCatalog"))

        distributions = _coerce_list(payload.get("distribution"))
        file_formats, num_files, download_url, size_bytes = _summarize_distributions(
            distributions
        )
        modality = _pick_modality(file_formats)

        doi = _extract_doi(payload.get("identifier")) or _extract_doi(payload.get("@id"))

        # Source_url is the landing page; produce a stable slug from a
        # hash of it so re-crawls of the same page upsert.
        slug_digest = hashlib.sha1(
            page_url.encode("utf-8"), usedforsecurity=False
        ).hexdigest()[:16]
        slug = f"schemaorg-{portal_name}-{slug_digest}".lower()

        indexed_at = datetime.now(UTC)
        created_at = _parse_iso(payload.get("datePublished"))
        updated_at = _parse_iso(payload.get("dateModified")) or created_at

        # Schema variable hints: ``variableMeasured`` is the closest
        # thing to a schema description we get; we surface it as
        # free-form tags rather than try to coerce into typed schema
        # fields, which would lose more than it adds.
        variables = _parse_variables(payload.get("variableMeasured"))
        tags = _merge_unique(tags, variables)

        data: dict[str, Any] = {
            "dataset_id": slug,
            "slug": slug,
            "name": _cap(title, MAX_NAME_LENGTH) or title,
            "description": _cap(description_one_line, MAX_DESCRIPTION_LENGTH)
            or description_one_line,
            "long_description": _cap(long_description, MAX_LONG_DESCRIPTION_LENGTH) or None,
            "source_platform": SourcePlatform.SCHEMA_ORG.value,
            "source_url": page_url,
            "source_native_id": page_url,
            "download_url": download_url,
            "license": canonical_license,
            "license_type": license_type,
            "access_type": AccessType.PUBLIC,
            "doi": doi,
            "creators": creators,
            "organization": organization,
            "tags": tags,
            "domain": domain,
            "modality": modality,
            "file_formats": file_formats,
            "num_files": num_files,
            "size_bytes": size_bytes,
            "created_at": created_at,
            "updated_at": updated_at,
            "indexed_at": indexed_at,
            "last_seen_at": indexed_at,
            "api_available": False,
            "benchmark_available": False,
            "popularity_score": _compute_popularity(payload),
            "freshness_score": _compute_freshness(updated_at, indexed_at),
            # Schema.org discoveries are best-effort; the pipeline's
            # quality scorer reassesses, but we seed conservatively so
            # API-sourced records win cross-source dedup tiebreakers.
            "metadata_quality_score": 0.0,
        }
        return Dataset.model_validate(data)


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------


def _cap(value: str | None, limit: int) -> str | None:
    if value is None:
        return None
    return value if len(value) <= limit else value[: limit - 1] + "…"


def _coerce_str(value: object) -> str | None:
    if isinstance(value, str):
        cleaned = value.strip()
        return cleaned or None
    if isinstance(value, list) and value:
        first = value[0]
        if isinstance(first, str) and first.strip():
            return first.strip()
        if isinstance(first, dict):
            for key in ("@value", "name", "text"):
                v = first.get(key)
                if isinstance(v, str) and v.strip():
                    return v.strip()
    if isinstance(value, dict):
        for key in ("@value", "name", "text"):
            v = value.get(key)
            if isinstance(v, str) and v.strip():
                return v.strip()
    return None


def _coerce_list(value: object) -> list[dict[str, Any]]:
    if value is None:
        return []
    if isinstance(value, dict):
        return [value]
    if isinstance(value, list):
        return [v for v in value if isinstance(v, dict)]
    return []


def _first_line(text: str) -> str:
    if not text:
        return ""
    line = text.splitlines()[0].strip()
    return _WHITESPACE_RE.sub(" ", line)


def _coerce_license(value: object) -> str | None:
    """License may be a URL, a CC name, or a dict with ``url`` + ``name``."""
    if isinstance(value, list) and value:
        value = value[0]
    if isinstance(value, dict):
        for key in ("name", "url", "@id"):
            v = value.get(key)
            if isinstance(v, str) and v.strip():
                return v.strip()
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


def _parse_creators(value: object) -> list[Creator]:
    """Schema.org ``creator`` / ``author`` shapes:
        * Person object: ``{name, identifier}``
        * Array of Persons
        * Array of strings
        * Bare string
    """
    out: list[Creator] = []
    seen: set[str] = set()

    def _emit(entity: Any) -> None:
        if isinstance(entity, str):
            name = entity.strip()
        elif isinstance(entity, dict):
            n = entity.get("name")
            name = n.strip() if isinstance(n, str) else ""
        else:
            return
        if not name or name in seen:
            return
        seen.add(name)
        orcid = None
        if isinstance(entity, dict):
            identifier = entity.get("identifier") or entity.get("@id")
            if isinstance(identifier, str) and "orcid.org" in identifier:
                orcid = identifier.strip().split("orcid.org/")[-1] or None
        out.append(Creator(name=name, orcid=orcid))

    if isinstance(value, list):
        for entity in value:
            _emit(entity)
    elif value is not None:
        _emit(value)
    return out


def _parse_keywords(value: object) -> list[str]:
    """Keywords come as comma-string, list of strings, or list of objects."""
    if value is None:
        return []
    items: list[str] = []
    if isinstance(value, str):
        items = [k.strip() for k in value.split(",")]
    elif isinstance(value, list):
        for item in value:
            if isinstance(item, str):
                items.append(item.strip())
            elif isinstance(item, dict):
                name = item.get("name") or item.get("@value")
                if isinstance(name, str):
                    items.append(name.strip())
    out: list[str] = []
    seen: set[str] = set()
    for item in items:
        if item and item not in seen:
            seen.add(item)
            out.append(item)
    return out


def _parse_about(value: object) -> list[str]:
    """``about`` is the closest to a topic / domain. Sometimes ``Thing``
    objects, sometimes bare strings."""
    if value is None:
        return []
    raw: list[Any] = value if isinstance(value, list) else [value]
    out: list[str] = []
    seen: set[str] = set()
    for item in raw:
        if isinstance(item, str):
            text = item.strip()
        elif isinstance(item, dict):
            n = item.get("name")
            text = n.strip() if isinstance(n, str) else ""
        else:
            continue
        if text and text not in seen:
            seen.add(text)
            out.append(text)
    return out


def _parse_organization(value: object) -> str | None:
    if isinstance(value, list) and value:
        value = value[0]
    if isinstance(value, dict):
        for key in ("name", "title"):
            v = value.get(key)
            if isinstance(v, str) and v.strip():
                return v.strip()
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


def _parse_variables(value: object) -> list[str]:
    if value is None:
        return []
    items: list[str] = []
    raw: list[Any] = value if isinstance(value, list) else [value]
    for item in raw:
        if isinstance(item, str) and item.strip():
            items.append(item.strip())
        elif isinstance(item, dict):
            name = item.get("name") or item.get("@id")
            if isinstance(name, str) and name.strip():
                items.append(name.strip())
    return items


def _summarize_distributions(
    distributions: list[dict[str, Any]],
) -> tuple[list[str], int | None, str | None, int | None]:
    formats: list[str] = []
    seen_fmt: set[str] = set()
    download_url: str | None = None
    total_size: int | None = None
    for distribution in distributions:
        ext = _normalize_format(
            distribution.get("encodingFormat") or distribution.get("fileFormat")
        )
        if ext and ext not in seen_fmt:
            seen_fmt.add(ext)
            formats.append(ext)
        if download_url is None:
            for key in ("contentUrl", "url", "@id"):
                v = distribution.get(key)
                if isinstance(v, str) and v.strip().startswith("http"):
                    download_url = v.strip()
                    break
        size = distribution.get("contentSize")
        size_int = _coerce_int_loose(size)
        if size_int is not None:
            total_size = (total_size or 0) + size_int
    return formats, (len(distributions) or None), download_url, total_size


def _normalize_format(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    cleaned = value.strip().lower()
    if not cleaned:
        return None
    if "/" in cleaned:  # MIME like text/csv
        cleaned = cleaned.split("/", 1)[-1]
    cleaned = cleaned.split(";", 1)[0].strip().lstrip(".")
    return cleaned or None


def _pick_modality(formats: list[str]) -> Modality:
    candidates = [_FORMAT_MODALITIES[f] for f in formats if f in _FORMAT_MODALITIES]
    if not candidates:
        return Modality.OTHER
    unique = list(dict.fromkeys(candidates))
    if len(unique) > 1:
        return Modality.MULTIMODAL
    return unique[0]


def _extract_doi(value: object) -> str | None:
    if isinstance(value, list):
        for item in value:
            doi = _extract_doi(item)
            if doi:
                return doi
        return None
    if isinstance(value, dict):
        for key in ("value", "name", "@id"):
            v = value.get(key)
            doi = _extract_doi(v)
            if doi:
                return doi
        return None
    if isinstance(value, str):
        candidate = value.strip()
        if not candidate:
            return None
        # Strip common DOI prefixes
        for prefix in ("doi:", "https://doi.org/", "http://doi.org/"):
            if candidate.lower().startswith(prefix):
                candidate = candidate[len(prefix) :]
                break
        if candidate.startswith("10."):
            return candidate
        match = _DOI_PATTERN.search(candidate)
        return match.group(1) if match else None
    return None


def _coerce_int_loose(value: object) -> int | None:
    """Handles strings like ``"1234 bytes"`` or ``"1.2 MB"`` best-effort.

    Anything that doesn't parse to a positive integer becomes None.
    """
    if isinstance(value, bool):
        return None
    if isinstance(value, int | float) and value > 0:
        return int(value)
    if isinstance(value, str):
        digits = "".join(ch for ch in value if ch.isdigit())
        if digits:
            try:
                n = int(digits)
                return n if n > 0 else None
            except ValueError:
                return None
    return None


def _merge_unique(*lists: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for items in lists:
        for item in items:
            if item not in seen:
                seen.add(item)
                out.append(item)
    return out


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
    """Schema.org doesn't carry download counts. Structural signals only:
    DOI present, license declared, distribution declared."""
    score = 0
    if _extract_doi(payload.get("identifier")):
        score += 15
    if payload.get("license"):
        score += 10
    if payload.get("distribution"):
        score += 5
    if score == 0:
        return 0.0
    return min(100.0, math.log10(score + 1) * 30.0)


def _compute_freshness(updated_at: datetime | None, indexed_at: datetime) -> float:
    if updated_at is None:
        return 50.0
    delta_days = max(0.0, (indexed_at - updated_at).total_seconds() / 86_400)
    return round(max(0.0, 100.0 * (1 - min(delta_days, 365.0) / 365.0)), 2)


adapt = SchemaOrgAdapter().adapt


__all__ = ["SchemaOrgAdapter", "adapt"]
