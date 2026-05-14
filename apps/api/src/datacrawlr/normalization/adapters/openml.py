"""OpenML → canonical Dataset adapter."""

from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import Any

from datacrawlr.connectors.base import RawDataset
from datacrawlr.models.dataset import Creator, Dataset, SchemaField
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

_NUMERIC_TYPES = frozenset({"numeric", "real", "integer", "ratio"})
_CATEGORICAL_TYPES = frozenset({"nominal", "categorical", "string"})

_CREATOR_SPLIT_RE = re.compile(r"[,;]| and ")


class OpenMLAdapter(BaseAdapter):
    """Map OpenML payloads onto the canonical Dataset."""

    source_platform = SourcePlatform.OPENML

    def adapt(self, raw: RawDataset) -> Dataset:
        payload = raw.payload
        description = payload.get("data_set_description") or {}
        features = payload.get("features") or []
        did = str(payload.get("did") or description.get("id") or raw.source_native_id)

        name = _cap((description.get("name") or "").strip() or f"openml-{did}", MAX_NAME_LENGTH)
        long_description_raw = description.get("description") or None
        long_description = _cap(long_description_raw, MAX_LONG_DESCRIPTION_LENGTH)
        description_one_line = _cap(
            long_description.splitlines()[0] if long_description else name,
            MAX_DESCRIPTION_LENGTH,
        )

        creators = _parse_creators(description.get("creator"))
        tags = _coerce_list(description.get("tag"))
        file_formats = _coerce_list(description.get("format"))
        canonical_license, license_type = normalize_license(_coerce_str(description.get("licence")))
        citation = _coerce_str(description.get("citation"))
        download_url = _coerce_str(description.get("url"))

        schema = [_feature_to_schema_field(f) for f in features]
        target_field = description.get("default_target_attribute")
        ml_tasks = _infer_ml_tasks(features, target_field)

        num_rows = _coerce_int(description.get("NumberOfInstances"))
        num_features = _coerce_int(description.get("NumberOfFeatures"))

        indexed_at = datetime.now(UTC)
        created_at = _parse_iso(description.get("upload_date"))
        updated_at = _parse_iso(description.get("processing_date")) or created_at

        data: dict[str, Any] = {
            "dataset_id": f"openml-{did}",
            "slug": f"openml-{did}",
            "name": name,
            "description": description_one_line,
            "long_description": long_description,
            "source_platform": SourcePlatform.OPENML.value,
            "source_url": f"https://www.openml.org/d/{did}",
            "source_native_id": did,
            "download_url": download_url,
            "license": canonical_license,
            "license_type": license_type,
            "access_type": AccessType.PUBLIC,
            "citation": citation,
            "creators": creators,
            "tags": tags,
            "modality": Modality.TABULAR,
            "ml_task": ml_tasks,
            "file_formats": file_formats,
            "schema": schema,
            "num_rows": num_rows,
            "num_files": 1,
            "created_at": created_at,
            "updated_at": updated_at,
            "indexed_at": indexed_at,
            "last_seen_at": indexed_at,
            "api_available": True,
            "benchmark_available": True,
            # metadata_quality_score is overwritten by the pipeline.
            "metadata_quality_score": 0.0,
            "freshness_score": _compute_freshness(updated_at, indexed_at),
            "popularity_score": 50.0,
        }
        if num_features is not None:
            data["ai_insights"] = [f"{num_features} features (OpenML reported)."]

        return Dataset.model_validate(data)


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------


def _parse_creators(value: object) -> list[Creator]:
    if value is None:
        return []
    if isinstance(value, list):
        names = [str(v).strip() for v in value if str(v).strip()]
    else:
        names = [part.strip() for part in _CREATOR_SPLIT_RE.split(str(value)) if part.strip()]
    return [Creator(name=name) for name in names]


def _coerce_list(value: object) -> list[str]:
    if value is None:
        return []
    if isinstance(value, list):
        return [str(v).strip() for v in value if str(v).strip()]
    s = str(value).strip()
    return [s] if s else []


def _coerce_str(value: object) -> str | None:
    if value is None:
        return None
    s = str(value).strip()
    return s or None


def _coerce_int(value: object) -> int | None:
    if value is None:
        return None
    try:
        return int(float(str(value)))
    except (ValueError, TypeError):
        return None


def _cap(value: str | None, limit: int) -> str | None:
    if value is None:
        return None
    return value if len(value) <= limit else value[: limit - 1] + "…"


def _feature_to_schema_field(feature: dict[str, Any]) -> SchemaField:
    return SchemaField(
        name=str(feature.get("name") or feature.get("index") or "unknown"),
        type=str(feature.get("data_type") or "unknown"),
        description=_coerce_str(feature.get("description")),
        nullable=str(feature.get("number_of_missing_values") or "0") != "0",
    )


def _infer_ml_tasks(features: list[dict[str, Any]], target: object) -> list[MLTask]:
    if not target:
        return []
    target_name = str(target).strip()
    if not target_name:
        return []
    target_feature = next(
        (f for f in features if str(f.get("name", "")).strip() == target_name),
        None,
    )
    if target_feature is None:
        return []
    dtype = str(target_feature.get("data_type") or "").lower()
    if dtype in _CATEGORICAL_TYPES:
        return [MLTask.CLASSIFICATION]
    if dtype in _NUMERIC_TYPES:
        return [MLTask.REGRESSION]
    return []


def _parse_iso(value: object) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    candidates = (value, value.replace(" ", "T"))
    for candidate in candidates:
        try:
            parsed = datetime.fromisoformat(candidate.replace("Z", "+00:00"))
        except ValueError:
            continue
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=UTC)
        return parsed
    return None


def _compute_freshness(updated_at: datetime | None, indexed_at: datetime) -> float:
    if updated_at is None:
        return 50.0
    delta_days = max(0.0, (indexed_at - updated_at).total_seconds() / 86_400)
    return round(max(0.0, 100.0 * (1 - min(delta_days, 365.0) / 365.0)), 2)


# Back-compat alias.
adapt = OpenMLAdapter().adapt
