"""HuggingFace → canonical Dataset adapter."""

from __future__ import annotations

import math
from datetime import UTC, datetime
from typing import Any

from datacrawlr.connectors.base import RawDataset
from datacrawlr.models.dataset import Creator, Dataset
from datacrawlr.models.enums import (
    AccessType,
    MLTask,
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
# Tag → enum heuristics
# --------------------------------------------------------------------------

_TASK_TO_MLTASK: dict[str, MLTask] = {
    "text-classification": MLTask.CLASSIFICATION,
    "image-classification": MLTask.CLASSIFICATION,
    "audio-classification": MLTask.CLASSIFICATION,
    "video-classification": MLTask.CLASSIFICATION,
    "tabular-classification": MLTask.CLASSIFICATION,
    "tabular-regression": MLTask.REGRESSION,
    "text-generation": MLTask.GENERATION,
    "text-to-image": MLTask.GENERATION,
    "image-to-image": MLTask.GENERATION,
    "image-to-text": MLTask.GENERATION,
    "text-to-video": MLTask.GENERATION,
    "summarization": MLTask.SUMMARIZATION,
    "translation": MLTask.TRANSLATION,
    "question-answering": MLTask.QA,
    "automatic-speech-recognition": MLTask.ASR,
    "text-to-speech": MLTask.TTS,
    "object-detection": MLTask.OBJECT_DETECTION,
    "image-segmentation": MLTask.SEGMENTATION,
    "token-classification": MLTask.NER,
    "fill-mask": MLTask.GENERATION,
    "zero-shot-classification": MLTask.CLASSIFICATION,
    "reinforcement-learning": MLTask.REINFORCEMENT_LEARNING,
}

_TASK_TO_MODALITY: dict[str, Modality] = {
    "text": Modality.TEXT,
    "image": Modality.IMAGE,
    "audio": Modality.AUDIO,
    "video": Modality.VIDEO,
    "tabular": Modality.TABULAR,
    "time-series": Modality.TIME_SERIES,
    "graph": Modality.GRAPH,
    "multimodal": Modality.MULTIMODAL,
}

# Tasks whose name doesn't start with a modality prefix.
_TASK_MODALITY_OVERRIDES: dict[str, Modality] = {
    "automatic-speech-recognition": Modality.AUDIO,
    "speech-recognition": Modality.AUDIO,
    "text-to-speech": Modality.AUDIO,
    "voice-activity-detection": Modality.AUDIO,
    "object-detection": Modality.IMAGE,
    "depth-estimation": Modality.IMAGE,
    "question-answering": Modality.TEXT,
    "summarization": Modality.TEXT,
    "translation": Modality.TEXT,
    "fill-mask": Modality.TEXT,
    "token-classification": Modality.TEXT,
    "zero-shot-classification": Modality.TEXT,
    "feature-extraction": Modality.TEXT,
    "sentence-similarity": Modality.TEXT,
    "reinforcement-learning": Modality.OTHER,
}


# --------------------------------------------------------------------------
# Adapter
# --------------------------------------------------------------------------


class HuggingFaceAdapter(BaseAdapter):
    """Map HuggingFace Hub payloads onto the canonical Dataset."""

    source_platform = SourcePlatform.HUGGINGFACE

    def adapt(self, raw: RawDataset) -> Dataset:
        payload = raw.payload
        repo_id: str = payload.get("id") or raw.source_native_id
        if not repo_id:
            log.warning("hf_adapter_missing_id", source_native_id=raw.source_native_id)
            repo_id = raw.source_native_id

        # Name + organization come from "{org}/{name}" or "{name}".
        org, _, short_name = repo_id.partition("/")
        if not short_name:
            org, short_name = "", org

        tags = [t for t in payload.get("tags", []) if isinstance(t, str)]
        plain_tags, languages, ml_tasks, modality, license_from_tags = _parse_tags(tags)

        card = payload.get("cardData") or {}
        raw_license = (
            _coerce_license(card.get("license"))
            or _coerce_license(payload.get("license"))
            or license_from_tags
        )
        canonical_license, license_type = normalize_license(raw_license)

        description_raw = (payload.get("description") or "").strip() or repo_id
        description_one_line = _cap(description_raw.splitlines()[0], MAX_DESCRIPTION_LENGTH)

        long_description_raw: str | None = None
        if isinstance(card.get("description"), str):
            long_description_raw = card["description"]
        elif isinstance(payload.get("description"), str):
            long_description_raw = payload["description"]
        long_description = _cap(long_description_raw, MAX_LONG_DESCRIPTION_LENGTH)

        creators: list[Creator] = []
        author = payload.get("author") or org
        if author:
            creators.append(Creator(name=str(author)))

        indexed_at = datetime.now(UTC)
        likes = int(payload.get("likes") or 0)
        downloads = int(payload.get("downloads") or 0)
        citations_count = 1 if payload.get("paperswithcode_id") else 0

        data: dict[str, Any] = {
            "dataset_id": f"hf-{repo_id.replace('/', '-').lower()}",
            "slug": f"hf-{repo_id.replace('/', '-').lower()}",
            "name": _cap(repo_id, MAX_NAME_LENGTH),
            "description": description_one_line,
            "long_description": long_description,
            "source_platform": SourcePlatform.HUGGINGFACE.value,
            "source_url": f"https://huggingface.co/datasets/{repo_id}",
            "source_native_id": repo_id,
            "license": canonical_license,
            "license_type": license_type,
            "access_type": AccessType.GATED if payload.get("gated") else AccessType.PUBLIC,
            "citation": payload.get("citation") or card.get("citation"),
            "doi": _extract_doi(payload, card),
            "creators": creators,
            "organization": org or None,
            "tags": plain_tags,
            "modality": modality,
            "ml_task": ml_tasks,
            "language": languages,
            "created_at": _parse_iso(payload.get("createdAt")),
            "updated_at": _parse_iso(payload.get("lastModified")),
            "indexed_at": indexed_at,
            "last_seen_at": indexed_at,
            "api_available": True,
            "benchmark_available": bool(payload.get("paperswithcode_id")),
            "downloads_count": downloads or None,
            "popularity_score": _compute_popularity(likes=likes, downloads=downloads),
            # metadata_quality_score is overwritten by the pipeline post-validate.
            "metadata_quality_score": 0.0,
            "freshness_score": _compute_freshness(payload.get("lastModified"), indexed_at),
            "citations_count": citations_count,
        }
        return Dataset.model_validate(data)


# --------------------------------------------------------------------------
# Tag parsing helpers
# --------------------------------------------------------------------------


def _parse_tags(
    tags: list[str],
) -> tuple[list[str], list[str], list[MLTask], Modality, str | None]:
    plain: list[str] = []
    languages: list[str] = []
    ml_tasks: list[MLTask] = []
    modality_candidates: list[Modality] = []
    license_value: str | None = None

    for tag in tags:
        if ":" not in tag:
            plain.append(tag)
            continue
        prefix, _, value = tag.partition(":")
        prefix = prefix.lower()
        value = value.strip()

        if prefix == "language":
            languages.append(value)
        elif prefix in {"task_categories", "task_ids"}:
            mapped = _TASK_TO_MLTASK.get(value.lower())
            if mapped is not None and mapped not in ml_tasks:
                ml_tasks.append(mapped)
            modality_from_task = _modality_from_task(value)
            if modality_from_task is not None:
                modality_candidates.append(modality_from_task)
        elif prefix == "modality":
            mapped_mod = _TASK_TO_MODALITY.get(value.lower())
            if mapped_mod is not None:
                modality_candidates.append(mapped_mod)
        elif prefix == "license":
            license_value = value
        else:
            plain.append(tag)

    modality = _pick_modality(modality_candidates)
    return plain, _dedup(languages), ml_tasks, modality, license_value


def _modality_from_task(task: str) -> Modality | None:
    task_lower = task.lower()
    if (override := _TASK_MODALITY_OVERRIDES.get(task_lower)) is not None:
        return override
    for prefix, mod in _TASK_TO_MODALITY.items():
        if task_lower.startswith(prefix):
            return mod
    return None


def _pick_modality(candidates: list[Modality]) -> Modality:
    if not candidates:
        return Modality.OTHER
    if len(set(candidates)) > 1:
        return Modality.MULTIMODAL
    return candidates[0]


# --------------------------------------------------------------------------
# Misc helpers
# --------------------------------------------------------------------------


def _coerce_license(value: object) -> str | None:
    if isinstance(value, str):
        return value.strip() or None
    if isinstance(value, list) and value:
        first = value[0]
        return str(first).strip() or None
    return None


def _extract_doi(payload: dict[str, Any], card: dict[str, Any]) -> str | None:
    doi = payload.get("doi") or card.get("doi")
    if isinstance(doi, str) and doi.strip():
        return doi.strip()
    return None


def _cap(value: str | None, limit: int) -> str | None:
    if value is None:
        return None
    return value if len(value) <= limit else value[: limit - 1] + "…"


def _compute_popularity(*, likes: int, downloads: int) -> float:
    score = likes * 5 + downloads
    if score <= 0:
        return 0.0
    return min(100.0, math.log10(score + 1) * 18.0)


def _compute_freshness(last_modified: object, indexed_at: datetime) -> float:
    parsed = _parse_iso(last_modified)
    if parsed is None:
        return 50.0
    delta_days = max(0.0, (indexed_at - parsed).total_seconds() / 86_400)
    return round(max(0.0, 100.0 * (1 - min(delta_days, 365.0) / 365.0)), 2)


def _parse_iso(value: object) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def _dedup(items: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for item in items:
        if item and item not in seen:
            seen.add(item)
            out.append(item)
    return out


# Back-compat: existing tests + the registry import this name.
adapt = HuggingFaceAdapter().adapt
