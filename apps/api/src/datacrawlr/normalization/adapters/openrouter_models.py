"""OpenRouter Models → canonical Model adapter.

OpenRouter model entries look roughly like::

    {
      "id": "anthropic/claude-opus-4.7",
      "name": "Anthropic: Claude Opus 4.7",
      "description": "...",
      "context_length": 200000,
      "pricing": {"prompt": "0.000015", "completion": "0.000075", ...},
      "top_provider": {"context_length": 200000, "max_completion_tokens": 32000},
      "architecture": {"modality": "text->text", "input_modalities": [...], ...},
      "supported_parameters": ["tools", "tool_choice", ...]
    }

Prices on OpenRouter are per-token strings. We multiply by 1_000_000
to land on the per-million-USD shape :class:`ModelPricing` carries.

The ``:free`` suffix flips :attr:`Model.free_tier_available` but
doesn't change the canonical model identity — the model lives on the
underlying free OpenRouter rail with $0/token pricing.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from datacrawlr.connectors.base import RawModel
from datacrawlr.models.dataset import Creator, LicenseIntelligence
from datacrawlr.models.enums import (
    AccessType,
    LicenseType,
    Modality,
    ModelAccessType,
    ModelSourcePlatform,
)
from datacrawlr.models.model_card import Model, ModelPricing
from datacrawlr.normalization.adapters.base_model import BaseModelAdapter
from datacrawlr.normalization.validators import (
    MAX_DESCRIPTION_LENGTH,
    MAX_LONG_DESCRIPTION_LENGTH,
    MAX_NAME_LENGTH,
)
from datacrawlr.utils.logger import get_logger

log = get_logger(__name__)


# Vendor → license_intelligence prefill. These are *editorial defaults*
# (the real license terms live on the vendor's own page); they let the
# frontend surface a sensible risk tier on first index, and operators
# override per-row via /admin if needed.
_VENDOR_LICENSE_DEFAULTS: dict[str, dict[str, Any]] = {
    "anthropic": {
        "license": "Anthropic Commercial Terms",
        "license_type": LicenseType.PROPRIETARY,
        "intelligence": LicenseIntelligence(
            commercial_use=True,
            attribution_required=False,
            redistribution_allowed=False,
            modification_allowed=False,
            risk_level="medium",
            notes="API-only; weights closed; usage governed by Anthropic ToS.",
        ),
    },
    "openai": {
        "license": "OpenAI API Terms",
        "license_type": LicenseType.PROPRIETARY,
        "intelligence": LicenseIntelligence(
            commercial_use=True,
            attribution_required=False,
            redistribution_allowed=False,
            modification_allowed=False,
            risk_level="medium",
            notes="API-only; usage governed by OpenAI ToS.",
        ),
    },
    "google": {
        "license": "Google AI Terms",
        "license_type": LicenseType.PROPRIETARY,
        "intelligence": LicenseIntelligence(
            commercial_use=True,
            attribution_required=False,
            redistribution_allowed=False,
            modification_allowed=False,
            risk_level="medium",
            notes="Most Gemini variants are API-only; check Gemma for open-weight.",
        ),
    },
    "mistral": {
        "license": "Mixed (Apache-2.0 open + Mistral Commercial closed)",
        "license_type": LicenseType.PERMISSIVE,
        "intelligence": LicenseIntelligence(
            commercial_use=True,
            attribution_required=False,
            redistribution_allowed=True,
            modification_allowed=True,
            risk_level="low",
            notes="Open variants are Apache-2.0; Large/Codestral commercial-only.",
        ),
    },
    "meta-llama": {
        "license": "Llama Community License",
        "license_type": LicenseType.RESTRICTIVE,
        "intelligence": LicenseIntelligence(
            commercial_use=True,
            attribution_required=True,
            redistribution_allowed=True,
            modification_allowed=True,
            risk_level="medium",
            notes="Commercial allowed below MAU thresholds; check the license body.",
        ),
    },
    "meta": {
        "license": "Llama Community License",
        "license_type": LicenseType.RESTRICTIVE,
        "intelligence": LicenseIntelligence(
            commercial_use=True,
            attribution_required=True,
            redistribution_allowed=True,
            modification_allowed=True,
            risk_level="medium",
            notes="Commercial allowed below MAU thresholds; check the license body.",
        ),
    },
    "deepseek": {
        "license": "MIT (model weights)",
        "license_type": LicenseType.PERMISSIVE,
        "intelligence": LicenseIntelligence(
            commercial_use=True,
            attribution_required=True,
            redistribution_allowed=True,
            modification_allowed=True,
            risk_level="low",
            notes="DeepSeek model weights MIT; verify if the API ToS differs.",
        ),
    },
    "qwen": {
        "license": "Apache-2.0 (most variants)",
        "license_type": LicenseType.PERMISSIVE,
        "intelligence": LicenseIntelligence(
            commercial_use=True,
            attribution_required=True,
            redistribution_allowed=True,
            modification_allowed=True,
            risk_level="low",
            notes="Most Qwen variants are Apache-2.0; check vision/coder variants.",
        ),
    },
}


# Map an OpenRouter vendor slug to a (model_access, source_platform_enum).
# Closed-weight vendors stay COMMERCIAL_API; open-weight vendors stay
# OPEN_WEIGHTS because the canonical model is the weights release —
# OpenRouter is just one inference endpoint.
_VENDOR_TO_MODEL_ACCESS: dict[str, ModelAccessType] = {
    "anthropic": ModelAccessType.COMMERCIAL_API,
    "openai": ModelAccessType.COMMERCIAL_API,
    "google": ModelAccessType.COMMERCIAL_API,
    "cohere": ModelAccessType.COMMERCIAL_API,
    "perplexity": ModelAccessType.COMMERCIAL_API,
    "amazon": ModelAccessType.COMMERCIAL_API,
    "mistralai": ModelAccessType.OPEN_WEIGHTS,
    "mistral": ModelAccessType.OPEN_WEIGHTS,
    "meta-llama": ModelAccessType.OPEN_WEIGHTS,
    "meta": ModelAccessType.OPEN_WEIGHTS,
    "deepseek": ModelAccessType.OPEN_WEIGHTS,
    "qwen": ModelAccessType.OPEN_WEIGHTS,
    "google-gemma": ModelAccessType.OPEN_WEIGHTS,
    "microsoft": ModelAccessType.OPEN_WEIGHTS,
    "x-ai": ModelAccessType.COMMERCIAL_API,
}

# Vendor slugs whose HuggingFace repos use a different namespace prefix
# than the OpenRouter org slug. Used to build the cross-source
# ``huggingface_repo`` anchor.
_VENDOR_HF_PREFIX: dict[str, str] = {
    "meta": "meta-llama",
    "google-gemma": "google",
    "deepseek": "deepseek-ai",
    "mistralai": "mistralai",
    # OpenRouter publishes Qwen as ``qwen/...``; HF mirrors live at
    # ``Qwen/...`` but our lowercase normalization collapses both.
    "qwen": "qwen",
}

_OPEN_WEIGHT_VENDORS: frozenset[str] = frozenset(
    {
        "mistral",
        "mistralai",
        "meta",
        "meta-llama",
        "deepseek",
        "qwen",
        "microsoft",
        "google-gemma",
    }
)


class OpenRouterModelAdapter(BaseModelAdapter):
    """Map OpenRouter catalog entries onto the canonical :class:`Model`."""

    source_platform = ModelSourcePlatform.OPENROUTER

    def adapt(self, raw: RawModel) -> Model:
        payload = raw.payload
        raw_id: str = payload.get("id") or raw.source_native_id
        free_tier = raw_id.endswith(":free")
        canonical_id = raw_id[: -len(":free")] if free_tier else raw_id
        vendor, _, vendor_model = canonical_id.partition("/")
        if not vendor_model:
            vendor, vendor_model = "", vendor

        # Display name. OpenRouter publishes "Vendor: Model Name"; strip
        # the prefix if the part before the colon matches the vendor.
        raw_name = str(payload.get("name") or canonical_id)
        display_name = raw_name
        if ":" in raw_name:
            prefix, _, tail = raw_name.partition(":")
            if prefix.strip().lower().startswith(vendor.lower()) and tail.strip():
                display_name = tail.strip()

        pricing = _build_pricing(payload.get("pricing") or {})
        if free_tier and pricing is not None:
            # Free-tier rails publish $0 pricing already; pin to zero
            # explicitly so downstream cost reporting doesn't show the
            # paid rate when an operator switches LLM_MODEL to the free
            # variant.
            pricing = pricing.model_copy(
                update={
                    "input_per_million_usd": 0.0,
                    "output_per_million_usd": 0.0,
                }
            )

        modalities_in, modalities_out = _parse_architecture(
            payload.get("architecture") or {}
        )

        top_provider = payload.get("top_provider") or {}
        context_window = _coerce_int(
            top_provider.get("context_length") or payload.get("context_length")
        )
        max_output_tokens = _coerce_int(
            top_provider.get("max_completion_tokens")
            or top_provider.get("max_output_tokens")
        )

        license_default = _VENDOR_LICENSE_DEFAULTS.get(vendor, {})
        license_text = license_default.get("license") or _coerce_str(
            payload.get("license")
        )
        license_type = license_default.get("license_type")
        license_intelligence = license_default.get("intelligence")

        model_access = _VENDOR_TO_MODEL_ACCESS.get(
            vendor, ModelAccessType.COMMERCIAL_API
        )

        # Cross-source anchor: open-weight vendors get a synthetic HF
        # repo id so the dedup layer can collapse OR + HF rows. Closed
        # vendors stay None.
        hf_repo: str | None = None
        if vendor in _OPEN_WEIGHT_VENDORS:
            hf_prefix = _VENDOR_HF_PREFIX.get(vendor, vendor)
            hf_repo = f"{hf_prefix}/{vendor_model}"

        tags = _build_tags(payload, free_tier=free_tier)

        description = (payload.get("description") or "").strip() or display_name
        description_one_line = _cap(
            description.splitlines()[0], MAX_DESCRIPTION_LENGTH
        )
        long_description = _cap(
            payload.get("description"), MAX_LONG_DESCRIPTION_LENGTH
        )

        creators = [Creator(name=vendor)] if vendor else []

        indexed_at = datetime.now(UTC)
        # Keep the :free suffix in the slug so paid + free rails of the
        # same upstream model (e.g. ``google/gemma-4-26b-a4b-it`` and
        # its ``:free`` variant) get distinct canonical rows. They're
        # different inference endpoints with different prices /
        # quotas. The huggingface_repo cross-source key still uses the
        # bare id so both rails dedup against the open-weights HF row.
        slug_root = raw_id.replace("/", "-").replace(":", "-").lower()
        slug = f"or-{slug_root}"

        data: dict[str, Any] = {
            "model_id": slug,
            "slug": slug,
            "name": _cap(display_name, MAX_NAME_LENGTH),
            "description": description_one_line,
            "long_description": long_description,
            "source_platform": ModelSourcePlatform.OPENROUTER,
            "source_url": f"https://openrouter.ai/{raw_id}",
            "source_native_id": raw_id,
            "license": license_text,
            "license_type": license_type,
            "license_intelligence": license_intelligence,
            "access_type": AccessType.PUBLIC,
            "model_access": model_access,
            "creators": creators,
            "organization": vendor or None,
            "tags": tags,
            "model_type": _coerce_str(
                (payload.get("architecture") or {}).get("instruct_type")
            ),
            "model_family": _detect_family(vendor_model),
            "modalities_input": modalities_in,
            "modalities_output": modalities_out,
            "languages": [],
            "context_window": context_window,
            "max_output_tokens": max_output_tokens,
            "architecture": _coerce_str(
                (payload.get("architecture") or {}).get("tokenizer")
            ),
            "huggingface_repo": hf_repo,
            "pricing": pricing,
            "free_tier_available": free_tier,
            "indexed_at": indexed_at,
            "last_seen_at": indexed_at,
        }
        return Model.model_validate(data)


# --------------------------------------------------------------------------
# Pricing
# --------------------------------------------------------------------------


def _build_pricing(pricing: dict[str, Any]) -> ModelPricing | None:
    """Convert OpenRouter per-token strings into per-million USD floats."""
    if not pricing:
        return None
    prompt = _per_million(pricing.get("prompt"))
    completion = _per_million(pricing.get("completion"))
    image = _per_million(pricing.get("image"))
    request = _per_million(pricing.get("request"))
    if all(v is None for v in (prompt, completion, image, request)):
        return None
    return ModelPricing(
        input_per_million_usd=prompt,
        output_per_million_usd=completion,
        image_per_image_usd=image,
        request_per_million_usd=request,
    )


def _per_million(value: object) -> float | None:
    """Multiply a per-token price string into per-million USD.

    OpenRouter publishes prices like ``"0.000015"`` (USD per token) —
    multiply by 1e6 to get $/Mtok. Empty strings / "0" both map to
    ``0.0`` which is what free-tier rails advertise.
    """
    if value is None:
        return None
    try:
        return round(float(value) * 1_000_000, 6)
    except (TypeError, ValueError):
        return None


# --------------------------------------------------------------------------
# Architecture / modality
# --------------------------------------------------------------------------


_MODALITY_TOKEN_MAP: dict[str, Modality] = {
    "text": Modality.TEXT,
    "image": Modality.IMAGE,
    "audio": Modality.AUDIO,
    "video": Modality.VIDEO,
    "multimodal": Modality.MULTIMODAL,
}


def _parse_architecture(
    arch: dict[str, Any],
) -> tuple[list[Modality], list[Modality]]:
    """Parse OpenRouter's ``modality`` string + modality arrays.

    ``modality`` is usually ``"text->text"`` / ``"text+image->text"``.
    Newer entries also expose ``input_modalities`` / ``output_modalities``
    as arrays — we prefer those when present, falling back to the arrow
    string otherwise.
    """
    inputs = arch.get("input_modalities") or arch.get("inputs")
    outputs = arch.get("output_modalities") or arch.get("outputs")
    if isinstance(inputs, list) and isinstance(outputs, list):
        return _map_modality_list(inputs), _map_modality_list(outputs)

    arrow = arch.get("modality")
    if isinstance(arrow, str) and "->" in arrow:
        left, _, right = arrow.partition("->")
        return _map_modality_string(left), _map_modality_string(right)
    return [], []


def _map_modality_string(value: str) -> list[Modality]:
    parts = [p.strip() for p in value.replace(",", "+").split("+") if p.strip()]
    out: list[Modality] = []
    for part in parts:
        mod = _MODALITY_TOKEN_MAP.get(part.lower())
        if mod is not None and mod not in out:
            out.append(mod)
    return out


def _map_modality_list(values: list[Any]) -> list[Modality]:
    out: list[Modality] = []
    for raw in values:
        if not isinstance(raw, str):
            continue
        mod = _MODALITY_TOKEN_MAP.get(raw.lower())
        if mod is not None and mod not in out:
            out.append(mod)
    return out


# --------------------------------------------------------------------------
# Misc
# --------------------------------------------------------------------------


def _build_tags(payload: dict[str, Any], *, free_tier: bool) -> list[str]:
    """Surface the supported_parameters list plus a synthetic ``free`` tag."""
    tags: list[str] = []
    for tag in payload.get("supported_parameters") or []:
        if isinstance(tag, str) and tag not in tags:
            tags.append(tag)
    if free_tier:
        tags.append("free-tier")
    return tags


def _detect_family(vendor_model: str) -> str | None:
    lower = vendor_model.lower()
    for family in (
        "claude",
        "gpt",
        "llama",
        "mistral",
        "mixtral",
        "qwen",
        "deepseek",
        "gemma",
        "gemini",
        "phi",
        "yi",
        "command",
        "falcon",
        "grok",
    ):
        if family in lower:
            return family
    return None


def _coerce_str(value: object) -> str | None:
    if isinstance(value, str) and value.strip():
        return value.strip()
    if isinstance(value, list) and value:
        return _coerce_str(value[0])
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


adapt = OpenRouterModelAdapter().adapt
