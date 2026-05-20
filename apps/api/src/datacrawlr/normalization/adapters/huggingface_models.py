"""HuggingFace Models → canonical Model adapter.

Maps the rich ``/api/models/{repo_id}`` payload onto
:class:`~datacrawlr.models.model_card.Model`. The mappings are
heuristic in places — HF model cards aren't uniformly populated —
but the canonical fields the rest of the system depends on
(``slug``, ``source_platform``, ``model_access``, ``parameters``)
always come back with a sensible default.

Notable inference paths:

    * ``parameters`` — try ``cardData.parameters`` first, then a
      ``params:N`` / ``params-N`` tag, then a name-regex (``70B``,
      ``8x22B``, etc).
    * ``modalities_input`` / ``modalities_output`` — derived from
      ``cardData.pipeline_tag`` via :data:`_PIPELINE_TO_MODALITIES`.
    * ``model_access`` — gated models stay ``OPEN_WEIGHTS`` (the
      weights ARE released, just behind a click-through); private /
      disabled models are filtered out upstream by the connector.
    * ``context_window`` — pull from ``cardData.context_window`` /
      ``cardData.max_position_embeddings`` when present.
"""

from __future__ import annotations

import math
import re
from datetime import UTC, datetime
from typing import Any

from datacrawlr.connectors.base import RawModel
from datacrawlr.models.dataset import Creator
from datacrawlr.models.enums import (
    AccessType,
    Modality,
    ModelAccessType,
    ModelSourcePlatform,
)
from datacrawlr.models.model_card import Model
from datacrawlr.normalization.adapters.base_model import BaseModelAdapter
from datacrawlr.normalization.license_map import normalize_license
from datacrawlr.normalization.validators import (
    MAX_DESCRIPTION_LENGTH,
    MAX_LONG_DESCRIPTION_LENGTH,
    MAX_NAME_LENGTH,
)
from datacrawlr.utils.logger import get_logger

log = get_logger(__name__)


# --------------------------------------------------------------------------
# pipeline_tag → (modalities_input, modalities_output)
#
# Drawn from the HF pipeline_tag taxonomy. Anything not listed defaults
# to (TEXT, TEXT) when the pipeline tag *exists*, or empty lists when
# none does.
# --------------------------------------------------------------------------

_PIPELINE_TO_MODALITIES: dict[str, tuple[list[Modality], list[Modality]]] = {
    # text-only
    "text-generation": ([Modality.TEXT], [Modality.TEXT]),
    "text-classification": ([Modality.TEXT], [Modality.TEXT]),
    "fill-mask": ([Modality.TEXT], [Modality.TEXT]),
    "token-classification": ([Modality.TEXT], [Modality.TEXT]),
    "summarization": ([Modality.TEXT], [Modality.TEXT]),
    "translation": ([Modality.TEXT], [Modality.TEXT]),
    "question-answering": ([Modality.TEXT], [Modality.TEXT]),
    "sentence-similarity": ([Modality.TEXT], [Modality.TEXT]),
    "zero-shot-classification": ([Modality.TEXT], [Modality.TEXT]),
    "feature-extraction": ([Modality.TEXT], [Modality.TEXT]),
    # vision-language
    "image-to-text": ([Modality.IMAGE], [Modality.TEXT]),
    "visual-question-answering": ([Modality.TEXT, Modality.IMAGE], [Modality.TEXT]),
    "image-text-to-text": ([Modality.TEXT, Modality.IMAGE], [Modality.TEXT]),
    "text-to-image": ([Modality.TEXT], [Modality.IMAGE]),
    "text-to-video": ([Modality.TEXT], [Modality.VIDEO]),
    "image-classification": ([Modality.IMAGE], [Modality.TEXT]),
    "object-detection": ([Modality.IMAGE], [Modality.TEXT]),
    "image-segmentation": ([Modality.IMAGE], [Modality.IMAGE]),
    "depth-estimation": ([Modality.IMAGE], [Modality.IMAGE]),
    "image-to-image": ([Modality.IMAGE], [Modality.IMAGE]),
    # audio
    "automatic-speech-recognition": ([Modality.AUDIO], [Modality.TEXT]),
    "text-to-speech": ([Modality.TEXT], [Modality.AUDIO]),
    "audio-classification": ([Modality.AUDIO], [Modality.TEXT]),
    "audio-to-audio": ([Modality.AUDIO], [Modality.AUDIO]),
    "voice-activity-detection": ([Modality.AUDIO], [Modality.TEXT]),
    # anything-to-anything
    "any-to-any": (
        [Modality.TEXT, Modality.IMAGE, Modality.AUDIO],
        [Modality.TEXT, Modality.IMAGE, Modality.AUDIO],
    ),
    # tabular / regression
    "tabular-classification": ([Modality.TABULAR], [Modality.TEXT]),
    "tabular-regression": ([Modality.TABULAR], [Modality.TEXT]),
    "time-series-forecasting": ([Modality.TIME_SERIES], [Modality.TIME_SERIES]),
    # RL
    "reinforcement-learning": ([Modality.OTHER], [Modality.OTHER]),
    # embeddings
    "embeddings": ([Modality.TEXT], [Modality.OTHER]),
}


# Order matters: most-specific regex first so "8x22b" matches the MoE
# pattern before falling through to the plain "22b" regex.
_PARAM_FROM_NAME = (
    # MoE-style "NxM" (e.g. Mixtral 8x22B) — interpret as N * M.
    re.compile(r"(?P<experts>\d+)x(?P<num>\d+(?:\.\d+)?)(?P<unit>[bm])", re.IGNORECASE),
    # Plain "70b", "8b", "350m"
    re.compile(r"(?P<num>\d+(?:\.\d+)?)\s*(?P<unit>[bm])(?:[-_]|$|\b)", re.IGNORECASE),
)

_PARAM_FROM_TAG = re.compile(
    r"^params[-:_]?(?P<num>\d+(?:\.\d+)?)\s*(?P<unit>[bm])?$",
    re.IGNORECASE,
)


# Architecture defaults — last-resort context window if the card
# doesn't tell us. Conservative; meant to back off rather than to
# advertise capabilities.
_CONTEXT_DEFAULTS: dict[str, int] = {
    "llama": 8192,
    "llama-2": 4096,
    "llama-3": 128_000,
    "qwen": 32_768,
    "qwen3": 128_000,
    "mistral": 32_768,
    "mixtral": 32_768,
    "deepseek": 64_000,
    "gpt": 8192,
}


class HuggingFaceModelAdapter(BaseModelAdapter):
    """Map HuggingFace Models payloads onto the canonical :class:`Model`."""

    source_platform = ModelSourcePlatform.HUGGINGFACE

    def adapt(self, raw: RawModel) -> Model:
        payload = raw.payload
        repo_id: str = payload.get("id") or raw.source_native_id
        if not repo_id:
            log.warning(
                "hf_model_adapter_missing_id",
                source_native_id=raw.source_native_id,
            )
            repo_id = raw.source_native_id

        # "{org}/{name}" or just "{name}" for org-less canonical entries.
        org, _, short_name = repo_id.partition("/")
        if not short_name:
            org, short_name = "", org

        card = payload.get("cardData") or {}
        config = payload.get("config") or {}
        tags = [t for t in (payload.get("tags") or []) if isinstance(t, str)]
        plain_tags = [t for t in tags if ":" not in t and "-" not in t[:6]]
        plain_tags = plain_tags or tags  # fall back to raw tags

        raw_license = _coerce_license(card.get("license")) or _coerce_license(
            payload.get("license")
        )
        canonical_license, license_type = normalize_license(raw_license)

        pipeline = (
            card.get("pipeline_tag") or payload.get("pipeline_tag") or ""
        )
        pipeline = pipeline.lower() if isinstance(pipeline, str) else ""
        modalities_in, modalities_out = _PIPELINE_TO_MODALITIES.get(
            pipeline, ([], [])
        )

        languages = _coerce_list(card.get("language")) or _coerce_list(
            card.get("languages")
        )
        datasets_trained = _coerce_list(card.get("datasets"))
        datasets_finetuned = _coerce_list(
            card.get("finetuned_on") or card.get("fine_tuned_on")
        )

        parameters = _detect_parameters(card, tags, short_name)
        context_window = _detect_context_window(card, config, short_name, payload)
        max_output_tokens = _coerce_int(
            card.get("max_output_tokens") or config.get("max_output_tokens")
        )

        description_raw = (
            payload.get("description")
            or card.get("description")
            or short_name
            or repo_id
        )
        description_raw = str(description_raw).strip() or repo_id
        description_one_line = _cap(
            description_raw.splitlines()[0], MAX_DESCRIPTION_LENGTH
        )
        long_description = _cap(
            card.get("description") or payload.get("description"),
            MAX_LONG_DESCRIPTION_LENGTH,
        )

        creators: list[Creator] = []
        author = payload.get("author") or org
        if author:
            creators.append(Creator(name=str(author)))

        gated = bool(payload.get("gated"))
        # HF models are weight-public by default. Gated => still
        # OPEN_WEIGHTS (Llama, Gemma) — the weights are released, just
        # behind a click-through. ``access_type`` on the metadata
        # surface flips to GATED so the UI shows the click-through
        # warning.
        model_access = ModelAccessType.OPEN_WEIGHTS
        access_type = AccessType.GATED if gated else AccessType.PUBLIC

        downloads = _coerce_int(payload.get("downloads"))
        likes = _coerce_int(payload.get("likes"))
        indexed_at = datetime.now(UTC)

        data: dict[str, Any] = {
            "model_id": f"hf-{repo_id.replace('/', '-').lower()}",
            "slug": f"hf-{repo_id.replace('/', '-').lower()}",
            "name": _cap(repo_id, MAX_NAME_LENGTH),
            "description": description_one_line,
            "long_description": long_description,
            "source_platform": ModelSourcePlatform.HUGGINGFACE,
            "source_url": f"https://huggingface.co/{repo_id}",
            "source_native_id": repo_id,
            "model_card_url": f"https://huggingface.co/{repo_id}/blob/main/README.md",
            "license": canonical_license,
            "license_type": license_type,
            "access_type": access_type,
            "model_access": model_access,
            "creators": creators,
            "organization": org or None,
            "paper_url": _coerce_url(card.get("paper")),
            "tags": _dedup(plain_tags),
            "model_type": pipeline or None,
            "model_family": _detect_family(short_name, repo_id),
            "modalities_input": modalities_in,
            "modalities_output": modalities_out,
            "languages": [str(loc) for loc in languages] if languages else [],
            "parameters": parameters,
            "context_window": context_window,
            "max_output_tokens": max_output_tokens,
            "architecture": (
                str(card.get("library_name") or payload.get("library_name") or "")
                or None
            ),
            "quantizations": _coerce_list(card.get("quantizations")),
            "base_model_slug": _coerce_str(card.get("base_model")),
            "trained_on_dataset_slugs": [str(s) for s in datasets_trained],
            "finetuned_on_dataset_slugs": [str(s) for s in datasets_finetuned],
            # HF *is* the canonical HF repo — set the cross-source key
            # so the model dedup layer can collapse this row with the
            # matching OpenRouter / vendor-API rows for the same model.
            # Lower-cased because HF is case-insensitive for repo
            # lookups and OpenRouter publishes lowercase ids; storing
            # both as lowercase lets the dedup equality query land.
            "huggingface_repo": repo_id.lower(),
            "released_at": _parse_iso(payload.get("createdAt")),
            "created_at": _parse_iso(payload.get("createdAt")),
            "updated_at": _parse_iso(payload.get("lastModified")),
            "indexed_at": indexed_at,
            "last_seen_at": indexed_at,
            "downloads_count": downloads or None,
            "likes_count": likes or None,
            "popularity_score": _compute_popularity(downloads=downloads, likes=likes),
            "freshness_score": _compute_freshness(
                payload.get("lastModified"), indexed_at
            ),
        }
        return Model.model_validate(data)


# --------------------------------------------------------------------------
# Inference helpers
# --------------------------------------------------------------------------


def _detect_parameters(
    card: dict[str, Any], tags: list[str], short_name: str
) -> int | None:
    """Order of preference: card → params:N tag → name regex."""
    direct = _coerce_int(card.get("parameters") or card.get("num_parameters"))
    if direct:
        return direct

    for tag in tags:
        if not isinstance(tag, str):
            continue
        # Prefixed form "params:7b" / "params-70B".
        match = _PARAM_FROM_TAG.match(tag.strip())
        if match:
            return _params_to_int(match.group("num"), match.group("unit"))

    for pattern in _PARAM_FROM_NAME:
        match = pattern.search(short_name)
        if match:
            num = float(match.group("num"))
            unit = match.group("unit").lower()
            if "experts" in match.groupdict():
                num *= int(match.group("experts"))
            return _params_to_int(str(num), unit)

    return None


def _params_to_int(num: str, unit: str | None) -> int | None:
    try:
        value = float(num)
    except ValueError:
        return None
    multiplier = 1
    if unit:
        u = unit.lower()
        if u == "b":
            multiplier = 1_000_000_000
        elif u == "m":
            multiplier = 1_000_000
    return int(value * multiplier)


def _detect_context_window(
    card: dict[str, Any],
    config: dict[str, Any],
    short_name: str,
    payload: dict[str, Any],
) -> int | None:
    """Order of preference: card → config → family default."""
    direct = _coerce_int(
        card.get("context_window")
        or config.get("max_position_embeddings")
        or payload.get("context_window")
    )
    if direct:
        return direct
    name_lower = short_name.lower()
    for prefix, ctx in _CONTEXT_DEFAULTS.items():
        if prefix in name_lower:
            return ctx
    return None


def _detect_family(short_name: str, repo_id: str) -> str | None:
    """Best-effort family from the model name.

    Looks for one of the well-known prefixes in either the short name
    or the full repo id. Doesn't try to be exhaustive — anything not
    matched gets ``None`` and the operator can backfill via /admin.
    """
    haystack = f"{short_name} {repo_id}".lower()
    for family in (
        "claude",
        "gpt",
        "llama",
        "mistral",
        "mixtral",
        "qwen",
        "deepseek",
        "gemma",
        "phi",
        "yi",
        "command",
        "falcon",
    ):
        if family in haystack:
            return family
    return None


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


def _coerce_list(value: object) -> list[str]:
    if isinstance(value, list):
        return [str(v).strip() for v in value if v]
    if isinstance(value, str) and value.strip():
        return [value.strip()]
    return []


def _coerce_str(value: object) -> str | None:
    if isinstance(value, str) and value.strip():
        return value.strip()
    if isinstance(value, list) and value:
        return _coerce_str(value[0])
    return None


def _coerce_url(value: object) -> str | None:
    s = _coerce_str(value)
    if s and (s.startswith("http://") or s.startswith("https://")):
        return s
    return None


def _coerce_int(value: object) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value)
    if isinstance(value, str) and value.strip().isdigit():
        return int(value.strip())
    return None


def _cap(value: str | None, limit: int) -> str | None:
    if value is None:
        return None
    value = str(value)
    return value if len(value) <= limit else value[: limit - 1] + "…"


def _parse_iso(value: object) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def _compute_popularity(*, downloads: int | None, likes: int | None) -> float:
    """Same log-scale rollup the dataset adapter uses, slightly biased
    toward likes since model star-counts are scarcer than dataset ones."""
    downloads_n = downloads or 0
    likes_n = likes or 0
    score = likes_n * 8 + downloads_n
    if score <= 0:
        return 0.0
    return round(min(100.0, math.log10(score + 1) * 18.0), 2)


def _compute_freshness(last_modified: object, indexed_at: datetime) -> float:
    parsed = _parse_iso(last_modified)
    if parsed is None:
        return 50.0
    delta_days = max(0.0, (indexed_at - parsed).total_seconds() / 86_400)
    return round(max(0.0, 100.0 * (1 - min(delta_days, 365.0) / 365.0)), 2)


def _dedup(items: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for item in items:
        if item and item not in seen:
            seen.add(item)
            out.append(item)
    return out


# Back-compat exposure for tests + future direct importers.
adapt = HuggingFaceModelAdapter().adapt
