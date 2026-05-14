"""Rule-based ML-task classification.

Strategy: cheap deterministic rules first, ML later (Phase 6.2+ can
swap in a learned model behind the same interface).

Inputs we lean on, in descending confidence:

    1. Explicit ``task_categories:<task>`` tags HuggingFace surfaces
       (confidence 1.0)
    2. HuggingFace ``cardData.task_categories`` if a connector
       smuggles it into ``Dataset.tags`` or ``Dataset.domain`` as a
       ``card:<task>`` marker (confidence 0.7)
    3. Description / long_description keyword regex (confidence 0.5)
    4. Schema target column hints — numeric → REGRESSION,
       categorical/enum → CLASSIFICATION (confidence 0.6)

We never overwrite an ml_task list the adapter already produced — the
adapter saw raw source signals we don't have access to. This stage only
*adds* to that set.
"""

from __future__ import annotations

import re
from typing import ClassVar

from datacrawlr.enrichment.pipeline import Enricher
from datacrawlr.models.dataset import Dataset
from datacrawlr.models.enums import MLTask
from datacrawlr.utils.logger import get_logger

log = get_logger(__name__)


# --------------------------------------------------------------------------
# Tag → MLTask. HuggingFace, OpenML, Kaggle all emit something close to
# these strings. Match case-insensitively, ignore separators.
# --------------------------------------------------------------------------

_TAG_TO_TASK: dict[str, MLTask] = {
    "classification": MLTask.CLASSIFICATION,
    "image-classification": MLTask.CLASSIFICATION,
    "text-classification": MLTask.CLASSIFICATION,
    "audio-classification": MLTask.CLASSIFICATION,
    "video-classification": MLTask.CLASSIFICATION,
    "tabular-classification": MLTask.CLASSIFICATION,
    "token-classification": MLTask.NER,
    "regression": MLTask.REGRESSION,
    "tabular-regression": MLTask.REGRESSION,
    "clustering": MLTask.CLUSTERING,
    "generation": MLTask.GENERATION,
    "text-generation": MLTask.GENERATION,
    "text-to-image": MLTask.GENERATION,
    "text-to-video": MLTask.GENERATION,
    "image-to-image": MLTask.GENERATION,
    "image-to-text": MLTask.GENERATION,
    "summarization": MLTask.SUMMARIZATION,
    "translation": MLTask.TRANSLATION,
    "question-answering": MLTask.QA,
    "qa": MLTask.QA,
    "ner": MLTask.NER,
    "named-entity-recognition": MLTask.NER,
    "object-detection": MLTask.OBJECT_DETECTION,
    "image-segmentation": MLTask.SEGMENTATION,
    "semantic-segmentation": MLTask.SEGMENTATION,
    "segmentation": MLTask.SEGMENTATION,
    "automatic-speech-recognition": MLTask.ASR,
    "asr": MLTask.ASR,
    "text-to-speech": MLTask.TTS,
    "tts": MLTask.TTS,
    "reinforcement-learning": MLTask.REINFORCEMENT_LEARNING,
    "rl": MLTask.REINFORCEMENT_LEARNING,
}


# --------------------------------------------------------------------------
# Description keyword regex. Compile once. Word boundaries so "translation
# benchmarks" doesn't fire on "translate" alone.
# --------------------------------------------------------------------------


def _compile(*patterns: str) -> re.Pattern[str]:
    return re.compile(r"\b(?:" + "|".join(patterns) + r")\b", flags=re.IGNORECASE)


_DESC_PATTERNS: dict[re.Pattern[str], MLTask] = {
    _compile(r"object detection", r"bounding box(es)?"): MLTask.OBJECT_DETECTION,
    _compile(r"(semantic|instance) segmentation", r"pixel(-| )level mask"): MLTask.SEGMENTATION,
    _compile(r"named entity recognition", r"\bner\b"): MLTask.NER,
    _compile(r"summarization", r"summari[sz]e"): MLTask.SUMMARIZATION,
    _compile(r"(machine )?translation", r"translate"): MLTask.TRANSLATION,
    _compile(r"question[ -]answering", r"\bqa pair", r"\bsquad\b"): MLTask.QA,
    _compile(r"speech recognition", r"\basr\b"): MLTask.ASR,
    _compile(r"text[ -]to[ -]speech", r"\btts\b", r"speech synthesis"): MLTask.TTS,
    _compile(r"reinforcement learning"): MLTask.REINFORCEMENT_LEARNING,
    _compile(r"classification"): MLTask.CLASSIFICATION,
    _compile(r"regression"): MLTask.REGRESSION,
    _compile(r"clustering"): MLTask.CLUSTERING,
    _compile(
        r"text generation",
        r"image generation",
        r"generative",
    ): MLTask.GENERATION,
}


_CATEGORICAL_TYPES = (
    "enum",
    "bool",
    "boolean",
    "category",
    "categorical",
    "nominal",
)
_NUMERIC_TYPES = ("int", "float", "double", "decimal", "numeric")


def _strip_namespace(tag: str) -> str:
    """``task_categories:image-classification`` → ``image-classification``."""
    return tag.split(":", 1)[-1].strip().lower()


# --------------------------------------------------------------------------


class MLTaskClassifier(Enricher):
    """Adds high-confidence ``MLTask`` values inferred from the dataset's
    existing tags, schema, and description.

    Confidence model (informational — we just record the strongest signal
    for telemetry; the field stays a deduped list):

        1.0  explicit ``task_categories:<task>`` tag
        0.7  card-data marker (``card:<task>``)
        0.6  schema target-column type heuristic
        0.5  description / long_description regex hit
    """

    name: ClassVar[str] = "ml_task_classifier"
    priority: ClassVar[int] = 10

    async def enrich(self, dataset: Dataset) -> Dataset:
        existing = {self._coerce(t) for t in dataset.ml_task}
        existing.discard(None)

        inferred: dict[MLTask, float] = {}

        # 1.0 — explicit tags / 0.7 — card-data markers
        for tag in dataset.tags:
            key = _strip_namespace(tag)
            task = _TAG_TO_TASK.get(key)
            if task is None:
                continue
            confidence = 1.0 if ":" in tag else 0.7
            inferred[task] = max(inferred.get(task, 0.0), confidence)

        # 0.6 — schema-based heuristics. Look at columns whose names look
        # like targets ("target", "label", "class", "y") AND fall back to
        # the dataset's schema as a whole when no obvious target column
        # exists.
        schema_task = _classify_from_schema(dataset)
        if schema_task is not None:
            inferred[schema_task] = max(inferred.get(schema_task, 0.0), 0.6)

        # 0.5 — description regex
        haystack = " ".join(t for t in (dataset.description, dataset.long_description) if t)
        for pattern, task in _DESC_PATTERNS.items():
            if pattern.search(haystack):
                inferred[task] = max(inferred.get(task, 0.0), 0.5)

        if not inferred:
            return dataset

        merged = list(existing) + [t for t in inferred if t not in existing]
        if len(merged) == len(existing):
            return dataset

        log.info(
            "ml_task_classified",
            slug=dataset.slug,
            added=[t.value for t in inferred if t not in existing],
        )
        return dataset.model_copy(update={"ml_task": merged})

    @staticmethod
    def _coerce(value: object) -> MLTask | None:
        """Tolerate either a MLTask enum or a raw string (use_enum_values
        config flips Pydantic into raw-string land)."""
        if isinstance(value, MLTask):
            return value
        if isinstance(value, str):
            try:
                return MLTask(value)
            except ValueError:
                return None
        return None


def _classify_from_schema(dataset: Dataset) -> MLTask | None:
    """Pick CLASSIFICATION / REGRESSION from the schema target column."""
    if not dataset.schema:
        return None
    target_field = None
    for field in dataset.schema:
        if field.name.lower() in {"target", "label", "class", "y"}:
            target_field = field
            break
    if target_field is None:
        return None
    field_type = (target_field.type or "").lower()
    if any(field_type.startswith(t) for t in _NUMERIC_TYPES):
        return MLTask.REGRESSION
    if any(t in field_type for t in _CATEGORICAL_TYPES):
        return MLTask.CLASSIFICATION
    return None


__all__ = ["MLTaskClassifier"]
