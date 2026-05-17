"""Kaggle → canonical Dataset adapter.

Kaggle's list payload is reasonably flat — title, subtitle, ownerName,
licenseName, tags, totalBytes, currentVersionNumber, lastUpdated, plus
the popularity triple (voteCount, downloadCount, viewCount). The
``view`` payload adds ``description`` (full markdown) and a richer
``files`` array; if either is missing we fall back to the list-side
fields so the adapter degrades gracefully.

Slug shape: ``kaggle-{owner}-{slug}``, lowercased and ``/`` →``-`` so
the URL-safe form survives intact.
"""

from __future__ import annotations

import math
from datetime import UTC, datetime
from typing import Any

from datacrawlr.connectors.base import RawDataset
from datacrawlr.models.dataset import Creator, Dataset
from datacrawlr.models.enums import (
    AccessType,
    Modality,
    SourcePlatform,
)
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
# Constants
# --------------------------------------------------------------------------

# Kaggle exposes a "categories" list rather than typed modalities. We
# detect modality from the most reliable signal first (declared category
# strings), then back-fill from file format hints in the ``files`` array.

_CATEGORY_MODALITIES: dict[str, Modality] = {
    "computer vision": Modality.IMAGE,
    "image": Modality.IMAGE,
    "nlp": Modality.TEXT,
    "natural language processing": Modality.TEXT,
    "text data": Modality.TEXT,
    "audio": Modality.AUDIO,
    "speech": Modality.AUDIO,
    "music": Modality.AUDIO,
    "video": Modality.VIDEO,
    "tabular": Modality.TABULAR,
    "time series": Modality.TIME_SERIES,
    "time-series": Modality.TIME_SERIES,
    "finance": Modality.TABULAR,
    "economics": Modality.TABULAR,
    "healthcare": Modality.TABULAR,
}

_FILE_FORMAT_MODALITIES: dict[str, Modality] = {
    "csv": Modality.TABULAR,
    "tsv": Modality.TABULAR,
    "xlsx": Modality.TABULAR,
    "xls": Modality.TABULAR,
    "parquet": Modality.TABULAR,
    "feather": Modality.TABULAR,
    "arff": Modality.TABULAR,
    "jpg": Modality.IMAGE,
    "jpeg": Modality.IMAGE,
    "png": Modality.IMAGE,
    "gif": Modality.IMAGE,
    "tif": Modality.IMAGE,
    "tiff": Modality.IMAGE,
    "webp": Modality.IMAGE,
    "bmp": Modality.IMAGE,
    "wav": Modality.AUDIO,
    "mp3": Modality.AUDIO,
    "flac": Modality.AUDIO,
    "ogg": Modality.AUDIO,
    "mp4": Modality.VIDEO,
    "mov": Modality.VIDEO,
    "avi": Modality.VIDEO,
    "mkv": Modality.VIDEO,
    "webm": Modality.VIDEO,
    "txt": Modality.TEXT,
    "json": Modality.TEXT,
    "jsonl": Modality.TEXT,
    "md": Modality.TEXT,
}


# --------------------------------------------------------------------------
# Adapter
# --------------------------------------------------------------------------


class KaggleAdapter(BaseAdapter):
    """Map Kaggle dataset payloads onto the canonical Dataset."""

    source_platform = SourcePlatform.KAGGLE

    def adapt(self, raw: RawDataset) -> Dataset:
        payload = raw.payload
        ref = self._ref(payload, raw.source_native_id)
        owner, slug = self._split_ref(ref)
        slug_normalized = _slugify(f"kaggle-{owner}-{slug}")

        title = (payload.get("title") or slug or ref).strip() or ref
        subtitle = (payload.get("subtitle") or "").strip()
        long_description_raw = (payload.get("description") or subtitle or title).strip()

        canonical_license, license_type = normalize_license(
            (payload.get("licenseName") or "").strip() or None
        )

        creators: list[Creator] = []
        owner_name = (payload.get("ownerName") or payload.get("ownerRef") or owner).strip()
        if owner_name:
            creators.append(Creator(name=owner_name))

        tags = _coerce_tags(payload.get("tags"))
        categories = _coerce_tags(payload.get("categories"))
        modality = _pick_modality(categories, payload.get("files"))

        indexed_at = datetime.now(UTC)
        last_updated = _parse_iso(payload.get("lastUpdated"))
        created_at = _parse_iso(payload.get("creationDate")) or last_updated

        size_bytes = _coerce_int(payload.get("totalBytes"))
        votes = _coerce_int(payload.get("voteCount")) or 0
        downloads = _coerce_int(payload.get("downloadCount")) or 0
        views = _coerce_int(payload.get("viewCount")) or 0

        access_type = (
            AccessType.REQUIRES_AUTH
            if bool(payload.get("requiresAuthToView"))
            else AccessType.PUBLIC
        )

        version_value = payload.get("currentVersionNumber")
        version_str = (
            str(version_value)
            if isinstance(version_value, int | float | str) and str(version_value)
            else None
        )

        data: dict[str, Any] = {
            "dataset_id": slug_normalized,
            "slug": slug_normalized,
            "name": _cap(title, MAX_NAME_LENGTH) or title,
            "description": _cap(subtitle or title, MAX_DESCRIPTION_LENGTH) or title,
            "long_description": _cap(long_description_raw, MAX_LONG_DESCRIPTION_LENGTH),
            "source_platform": SourcePlatform.KAGGLE.value,
            "source_url": str(raw.source_url),
            "source_native_id": ref,
            "license": canonical_license,
            "license_type": license_type,
            "access_type": access_type,
            "creators": creators,
            "tags": tags + [c for c in categories if c not in tags],
            "domain": categories,
            "modality": modality,
            "size_bytes": size_bytes,
            "created_at": created_at,
            "updated_at": last_updated,
            "indexed_at": indexed_at,
            "last_seen_at": indexed_at,
            "version": version_str,
            "api_available": True,
            "benchmark_available": False,
            "downloads_count": downloads or None,
            "popularity_score": _compute_popularity(
                votes=votes, downloads=downloads, views=views
            ),
            "freshness_score": _compute_freshness(last_updated, indexed_at),
            # metadata_quality_score is overwritten by the pipeline post-validate.
            "metadata_quality_score": 0.0,
        }
        return Dataset.model_validate(data)

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------

    @staticmethod
    def _ref(payload: dict[str, Any], fallback: str) -> str:
        for key in ("ref", "datasetSlug", "datasetSlugNullable"):
            candidate = payload.get(key)
            if isinstance(candidate, str) and candidate.strip():
                return candidate.strip()
        return fallback

    @staticmethod
    def _split_ref(ref: str) -> tuple[str, str]:
        owner, _, slug = ref.partition("/")
        if not slug:
            return "anon", owner or ref
        return owner, slug


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------


def _slugify(value: str) -> str:
    return value.replace("/", "-").replace(" ", "-").lower()


def _cap(value: str | None, limit: int) -> str | None:
    if value is None:
        return None
    return value if len(value) <= limit else value[: limit - 1] + "…"


def _coerce_int(value: Any) -> int | None:
    if value in (None, ""):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _coerce_tags(value: Any) -> list[str]:
    """Kaggle tags arrive as either ``["nlp", ...]`` or ``[{"name": "nlp"}, ...]``."""
    if not isinstance(value, list):
        return []
    out: list[str] = []
    seen: set[str] = set()
    for item in value:
        text: str | None = None
        if isinstance(item, str):
            text = item.strip()
        elif isinstance(item, dict):
            text = (
                item.get("name")
                or item.get("title")
                or item.get("ref")
                or ""
            ).strip() or None
        if text and text not in seen:
            seen.add(text)
            out.append(text)
    return out


def _pick_modality(categories: list[str], files: Any) -> Modality:
    """Best-effort modality: categories first, then file extensions."""
    candidates: list[Modality] = []
    for category in categories:
        mapped = _CATEGORY_MODALITIES.get(category.lower())
        if mapped is not None:
            candidates.append(mapped)
    if isinstance(files, list):
        for file_entry in files:
            ext = ""
            if isinstance(file_entry, dict):
                ext = str(file_entry.get("fileType") or file_entry.get("type") or "").lower()
                if not ext and isinstance(file_entry.get("name"), str):
                    name = file_entry["name"]
                    ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
            mapped = _FILE_FORMAT_MODALITIES.get(ext)
            if mapped is not None:
                candidates.append(mapped)
    if not candidates:
        return Modality.TABULAR  # most Kaggle datasets are tabular
    unique = list(dict.fromkeys(candidates))
    if len(unique) > 1:
        return Modality.MULTIMODAL
    return unique[0]


def _compute_popularity(*, votes: int, downloads: int, views: int) -> float:
    """Logarithmic popularity blend.

    Votes weigh heaviest because they're hardest to game; downloads
    indicate active use; views are noise at the bottom.
    """
    score = votes * 10 + downloads * 2 + views
    if score <= 0:
        return 0.0
    return min(100.0, math.log10(score + 1) * 18.0)


def _compute_freshness(last_updated: datetime | None, indexed_at: datetime) -> float:
    if last_updated is None:
        return 50.0
    delta_days = max(0.0, (indexed_at - last_updated).total_seconds() / 86_400)
    return round(max(0.0, 100.0 * (1 - min(delta_days, 365.0) / 365.0)), 2)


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


# Back-compat: existing tests + the registry import this name.
adapt = KaggleAdapter().adapt
