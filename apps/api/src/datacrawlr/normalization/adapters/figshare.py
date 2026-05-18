"""Figshare → canonical Dataset adapter.

The detail payload is rich: authors with ORCIDs, a typed license block,
tag + keyword lists, hierarchical categories, full file listings with
sizes and mimetypes, DOIs. Most fields map 1:1 onto the canonical
shape; the only judgement call is modality, which we infer from
resource mimetypes.
"""

from __future__ import annotations

import math
import re
from datetime import UTC, datetime
from typing import Any

from datacrawlr.connectors.base import RawDataset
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

# Mimetype-driven modality detection. Figshare normalises mime to the
# common "type/subtype" form; ``undefined`` shows up frequently and is
# treated as a no-signal.
_MIME_MODALITIES: dict[str, Modality] = {
    "image": Modality.IMAGE,
    "audio": Modality.AUDIO,
    "video": Modality.VIDEO,
}

_EXT_MODALITIES: dict[str, Modality] = {
    "csv": Modality.TABULAR,
    "tsv": Modality.TABULAR,
    "xlsx": Modality.TABULAR,
    "xls": Modality.TABULAR,
    "parquet": Modality.TABULAR,
    "jpg": Modality.IMAGE,
    "jpeg": Modality.IMAGE,
    "png": Modality.IMAGE,
    "tif": Modality.IMAGE,
    "tiff": Modality.IMAGE,
    "gif": Modality.IMAGE,
    "wav": Modality.AUDIO,
    "mp3": Modality.AUDIO,
    "flac": Modality.AUDIO,
    "ogg": Modality.AUDIO,
    "mp4": Modality.VIDEO,
    "mov": Modality.VIDEO,
    "avi": Modality.VIDEO,
    "mkv": Modality.VIDEO,
    "txt": Modality.TEXT,
    "json": Modality.TEXT,
    "md": Modality.TEXT,
    "pdf": Modality.TEXT,
}


class FigshareAdapter(BaseAdapter):
    source_platform = SourcePlatform.FIGSHARE

    def adapt(self, raw: RawDataset) -> Dataset:
        payload = raw.payload
        article_id = str(payload.get("id") or raw.source_native_id)
        slug = f"figshare-{article_id}"

        title = (str(payload.get("title") or article_id)).strip() or article_id
        long_description = _strip_html(payload.get("description"))
        description_one_line = _first_line(long_description) or title

        license_name = (
            (payload.get("license") or {}).get("name")
            if isinstance(payload.get("license"), dict)
            else None
        )
        canonical_license, license_type = normalize_license(license_name)

        creators = _parse_authors(payload.get("authors"))
        tags = _merge_unique(
            _coerce_strs(payload.get("tags")),
            _coerce_strs(payload.get("keywords")),
        )
        domain = _parse_categories(payload.get("categories"))
        files = payload.get("files") or []
        file_formats, num_files, download_url, total_size = _summarize_files(files)
        modality = _pick_modality(files, file_formats)

        indexed_at = datetime.now(UTC)
        created_at = _parse_iso(payload.get("created_date"))
        published = _parse_iso(payload.get("published_date"))
        updated_at = _parse_iso(payload.get("modified_date")) or published or created_at

        # Embargo flips access to RESTRICTED; everything else surface-level
        # public on Figshare unless ``is_confidential`` is set.
        if payload.get("is_confidential") or payload.get("is_embargoed"):
            access_type = AccessType.RESTRICTED
        else:
            access_type = AccessType.PUBLIC

        version_value = payload.get("version")
        version_str = (
            str(version_value)
            if isinstance(version_value, int | float | str) and str(version_value)
            else None
        )

        data: dict[str, Any] = {
            "dataset_id": slug,
            "slug": slug,
            "name": _cap(title, MAX_NAME_LENGTH) or title,
            "description": _cap(description_one_line, MAX_DESCRIPTION_LENGTH)
            or description_one_line,
            "long_description": _cap(long_description, MAX_LONG_DESCRIPTION_LENGTH) or None,
            "source_platform": SourcePlatform.FIGSHARE.value,
            "source_url": str(raw.source_url),
            "source_native_id": article_id,
            "download_url": download_url,
            "license": canonical_license,
            "license_type": license_type,
            "access_type": access_type,
            "citation": _coerce_str(payload.get("citation")),
            "doi": _coerce_str(payload.get("doi")),
            "creators": creators,
            "tags": tags,
            "domain": domain,
            "modality": modality,
            "file_formats": file_formats,
            "num_files": num_files,
            "size_bytes": total_size or _coerce_int(payload.get("size")),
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
    return [s.strip() for s in value if isinstance(s, str) and s.strip()]


def _merge_unique(*lists: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for items in lists:
        for item in items:
            if item not in seen:
                seen.add(item)
                out.append(item)
    return out


def _parse_authors(value: Any) -> list[Creator]:
    if not isinstance(value, list):
        return []
    out: list[Creator] = []
    seen: set[str] = set()
    for entry in value:
        if not isinstance(entry, dict):
            continue
        name = (entry.get("full_name") or entry.get("name") or "").strip()
        if not name or name in seen:
            continue
        seen.add(name)
        orcid = (entry.get("orcid_id") or "").strip() or None
        out.append(Creator(name=name, orcid=orcid))
    return out


def _parse_categories(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    out: list[str] = []
    seen: set[str] = set()
    for entry in value:
        if not isinstance(entry, dict):
            continue
        title = (entry.get("title") or "").strip()
        if title and title not in seen:
            seen.add(title)
            out.append(title)
    return out


def _summarize_files(
    files: Any,
) -> tuple[list[str], int | None, str | None, int | None]:
    if not isinstance(files, list) or not files:
        return [], None, None, None
    formats: list[str] = []
    seen_fmt: set[str] = set()
    download_url: str | None = None
    total_size: int | None = None
    for entry in files:
        if not isinstance(entry, dict):
            continue
        # Resource format: prefer mimetype subtype, fall back to file
        # extension. ``undefined`` is Figshare's placeholder.
        mimetype = (entry.get("mimetype") or "").strip().lower()
        ext: str | None = None
        if mimetype and mimetype != "undefined":
            _, _, subtype = mimetype.partition("/")
            ext = (subtype or mimetype).split(";", 1)[0].strip()
        if not ext:
            name = entry.get("name")
            if isinstance(name, str) and "." in name:
                ext = name.rsplit(".", 1)[-1].lower()
        if ext and ext not in seen_fmt:
            seen_fmt.add(ext)
            formats.append(ext)
        if download_url is None:
            url = entry.get("download_url")
            if isinstance(url, str) and url.strip():
                download_url = url.strip()
        size = entry.get("size")
        if isinstance(size, int | float) and size > 0:
            total_size = (total_size or 0) + int(size)
    return formats, len(files), download_url, total_size


def _pick_modality(files: Any, formats: list[str]) -> Modality:
    candidates: list[Modality] = []
    if isinstance(files, list):
        for entry in files:
            if not isinstance(entry, dict):
                continue
            mimetype = (entry.get("mimetype") or "").strip().lower()
            if mimetype and mimetype != "undefined":
                top = mimetype.split("/", 1)[0]
                mapped = _MIME_MODALITIES.get(top)
                if mapped is not None:
                    candidates.append(mapped)
    for fmt in formats:
        mapped = _EXT_MODALITIES.get(fmt)
        if mapped is not None:
            candidates.append(mapped)
    if not candidates:
        return Modality.OTHER
    unique = list(dict.fromkeys(candidates))
    if len(unique) > 1:
        return Modality.MULTIMODAL
    return unique[0]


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
    """Figshare doesn't expose downloads / views via the public API.
    Lean on structural signals — file count, presence of DOI, license
    being non-restrictive — so popular-ish records still surface."""
    files = payload.get("files")
    file_count = len(files) if isinstance(files, list) else 0
    has_doi = bool(_coerce_str(payload.get("doi")))
    has_license = bool(
        isinstance(payload.get("license"), dict) and payload["license"].get("name")
    )
    score = file_count * 2 + (15 if has_doi else 0) + (10 if has_license else 0)
    if score <= 0:
        return 0.0
    return min(100.0, math.log10(score + 1) * 30.0)


def _compute_freshness(updated_at: datetime | None, indexed_at: datetime) -> float:
    if updated_at is None:
        return 50.0
    delta_days = max(0.0, (indexed_at - updated_at).total_seconds() / 86_400)
    return round(max(0.0, 100.0 * (1 - min(delta_days, 365.0) / 365.0)), 2)


# Back-compat: tests + the registry import this name.
adapt = FigshareAdapter().adapt


__all__ = ["FigshareAdapter", "adapt"]
