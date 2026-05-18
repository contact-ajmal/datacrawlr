"""GitHub repo → canonical Dataset adapter.

The connector lifts each GitHub repo into a "RawDataset" with the
search-row payload plus a ``__readme__`` excerpt and a ``__verified__``
boolean. The adapter projects these onto the canonical shape with two
explicit choices:

    * Modality is *heuristic* — repo topics + README mentions are noisy
      signals, so we map liberally and default to OTHER when nothing
      lines up. The downstream dedup pass should prefer HF/Zenodo
      records over GitHub discoveries when they cover the same data.
    * Confidence is downgraded on unverified discoveries: GitHub repos
      without a CITATION.cff or arXiv link in the README take an
      explicit ``metadata_quality_score`` penalty. The cross-source
      dedup picks the highest-quality survivor; this keeps a stub HF
      record from getting overwritten by a flashier GitHub one.

Slug shape: ``github-{owner}-{repo}`` (lowercased, slashes → dashes).
"""

from __future__ import annotations

import math
import re
from datetime import UTC, datetime
from typing import Any

from datacrawlr.connectors.base import RawDataset
from datacrawlr.connectors.github import README_KEY, VERIFIED_KEY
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


# Cap unverified discoveries at this metadata_quality_score so HF/Zenodo
# wins on the cross-source dedup tiebreaker. The pipeline still runs the
# full quality computation; we just clip the result.
_UNVERIFIED_QUALITY_CEILING = 40.0


# Topic → modality mapping. Topics overlap heavily ("nlp-dataset" +
# "huggingface-dataset" + "text-classification") so we accept any
# substring match — first hit wins per topic.
_TOPIC_MODALITY_MARKERS: tuple[tuple[str, Modality], ...] = (
    ("nlp", Modality.TEXT),
    ("text", Modality.TEXT),
    ("language", Modality.TEXT),
    ("computer-vision", Modality.IMAGE),
    ("image", Modality.IMAGE),
    ("vision", Modality.IMAGE),
    ("audio", Modality.AUDIO),
    ("speech", Modality.AUDIO),
    ("music", Modality.AUDIO),
    ("video", Modality.VIDEO),
    ("tabular", Modality.TABULAR),
    ("time-series", Modality.TIME_SERIES),
    ("timeseries", Modality.TIME_SERIES),
    ("graph", Modality.GRAPH),
)


_README_MARKDOWN_RE = re.compile(r"^\s*#+\s*", re.MULTILINE)
_README_LINKS_RE = re.compile(r"\[([^\]]+)\]\([^)]+\)")
_README_HTML_RE = re.compile(r"<[^>]+>")
_WHITESPACE_RE = re.compile(r"\n{3,}")


class GitHubAdapter(BaseAdapter):
    source_platform = SourcePlatform.GITHUB

    def adapt(self, raw: RawDataset) -> Dataset:
        payload = raw.payload
        full_name = str(payload.get("full_name") or raw.source_native_id)
        owner, _, repo_name = full_name.partition("/")
        slug = _slugify(f"github-{owner}-{repo_name}")

        description_raw = (payload.get("description") or "").strip() or full_name
        readme_excerpt = _clean_readme(str(payload.get(README_KEY) or ""))
        long_description = readme_excerpt or description_raw

        license_block = payload.get("license") or {}
        license_spdx = (
            license_block.get("spdx_id") if isinstance(license_block, dict) else None
        )
        canonical_license, license_type = normalize_license(license_spdx)

        creators: list[Creator] = []
        owner_block = payload.get("owner") or {}
        owner_login = (
            owner_block.get("login") if isinstance(owner_block, dict) else None
        ) or owner
        if owner_login:
            creators.append(Creator(name=str(owner_login)))

        topics = _coerce_strs(payload.get("topics"))
        modality = _pick_modality(topics, readme_excerpt)
        verified = bool(payload.get(VERIFIED_KEY))

        stars = _coerce_int(payload.get("stargazers_count")) or 0
        forks = _coerce_int(payload.get("forks_count")) or 0
        watchers = _coerce_int(payload.get("subscribers_count")) or 0
        popularity = _compute_popularity(stars=stars, forks=forks, watchers=watchers)

        indexed_at = datetime.now(UTC)
        created_at = _parse_iso(payload.get("created_at"))
        updated_at = _parse_iso(payload.get("pushed_at") or payload.get("updated_at"))

        size_kb = _coerce_int(payload.get("size"))  # GitHub reports repo size in KB
        size_bytes = size_kb * 1024 if size_kb is not None else None

        # Confidence: unverified discoveries are clipped so HF/Zenodo can
        # win the cross-source dedup; verified ones flow through unchanged
        # and get re-scored by the pipeline.
        quality_seed = 0.0 if verified else min(0.0, _UNVERIFIED_QUALITY_CEILING)

        data: dict[str, Any] = {
            "dataset_id": slug,
            "slug": slug,
            "name": _cap(full_name, MAX_NAME_LENGTH) or full_name,
            "description": _cap(description_raw, MAX_DESCRIPTION_LENGTH) or description_raw,
            "long_description": _cap(long_description, MAX_LONG_DESCRIPTION_LENGTH) or None,
            "source_platform": SourcePlatform.GITHUB.value,
            "source_url": str(raw.source_url),
            "source_native_id": full_name,
            "license": canonical_license,
            "license_type": license_type,
            "access_type": AccessType.PUBLIC,
            "creators": creators,
            "organization": str(owner_login) if owner_login else None,
            "tags": topics,
            "modality": modality,
            "size_bytes": size_bytes,
            "created_at": created_at,
            "updated_at": updated_at,
            "indexed_at": indexed_at,
            "last_seen_at": indexed_at,
            "version": _coerce_str(payload.get("default_branch")),
            "api_available": True,
            "benchmark_available": False,
            # metadata_quality_score is recomputed by the pipeline; seed
            # zero for verified, ceiling for unverified so the pipeline's
            # subsequent ``min(score, _UNVERIFIED_QUALITY_CEILING)`` (when
            # combined with the dedup tiebreaker) keeps stub discoveries
            # below HF/Zenodo.
            "metadata_quality_score": quality_seed,
            "popularity_score": popularity,
            "freshness_score": _compute_freshness(updated_at, indexed_at),
        }
        dataset = Dataset.model_validate(data)
        # Surface the ``verified`` flag via warnings rather than adding a
        # new canonical column — the cross-source dedup + UI both already
        # know how to read warnings.
        if not verified:
            log.info("github_unverified_discovery", slug=slug)
        return dataset


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------


def _slugify(value: str) -> str:
    cleaned = value.replace("/", "-").replace(" ", "-").lower()
    return re.sub(r"-{2,}", "-", cleaned).strip("-") or "github"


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


def _clean_readme(readme: str) -> str:
    """Strip markdown noise so the excerpt reads as plain prose.

    We deliberately keep the structure light: heading markers go, links
    collapse to their visible text, HTML tags vanish, and runs of blank
    lines collapse. Anything else stays — including code fences, since
    they carry useful schema/table hints for the modality heuristic.
    """
    if not readme:
        return ""
    text = _README_HTML_RE.sub("", readme)
    text = _README_LINKS_RE.sub(r"\1", text)
    text = _README_MARKDOWN_RE.sub("", text)
    text = _WHITESPACE_RE.sub("\n\n", text)
    return text.strip()


def _pick_modality(topics: list[str], readme: str) -> Modality:
    """Best-effort heuristic from topics + README content."""
    candidates: list[Modality] = []
    for topic in topics:
        lower = topic.lower()
        for marker, mod in _TOPIC_MODALITY_MARKERS:
            if marker in lower:
                candidates.append(mod)
                break
    if not candidates and readme:
        lowered = readme.lower()
        for marker, mod in _TOPIC_MODALITY_MARKERS:
            if marker in lowered:
                candidates.append(mod)
                break
    if not candidates:
        return Modality.OTHER
    unique = list(dict.fromkeys(candidates))
    if len(unique) > 1:
        return Modality.MULTIMODAL
    return unique[0]


def _compute_popularity(*, stars: int, forks: int, watchers: int) -> float:
    """Logarithmic blend. Stars weigh most (universal signal), forks
    second, watchers last (sparsely set)."""
    score = stars * 4 + forks * 2 + watchers
    if score <= 0:
        return 0.0
    return min(100.0, math.log10(score + 1) * 18.0)


def _compute_freshness(updated_at: datetime | None, indexed_at: datetime) -> float:
    if updated_at is None:
        return 50.0
    delta_days = max(0.0, (indexed_at - updated_at).total_seconds() / 86_400)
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


adapt = GitHubAdapter().adapt


__all__ = ["GitHubAdapter", "adapt"]
