"""Refine the modality the adapter assigned.

Adapters pick a modality from raw source signals; this stage layers
post-classification signals on top:

    file_formats   format families map cleanly to modalities
                   (png → IMAGE, wav → AUDIO, parquet → TABULAR, ...)
    ml_task        OBJECT_DETECTION / SEGMENTATION → IMAGE, ASR / TTS
                   → AUDIO, etc.
    tags           "vision", "cv", "nlp", "speech", "audio" carry signal
                   even when the source uses inconsistent vocab
    schema         columns named ``image_url`` / ``audio_path`` /
                   ``image_id`` are dead-giveaways

When two or more modalities score above the high-confidence bar, the
record is marked MULTIMODAL. We only override the adapter's choice
when:
    - the current value is OTHER (the adapter punted), OR
    - we detect a *clearly different* dominant modality (>= 0.8
      confidence and at least 0.3 above the current modality's score).
"""

from __future__ import annotations

from typing import ClassVar

from datacrawlr.enrichment.pipeline import Enricher
from datacrawlr.models.dataset import Dataset
from datacrawlr.models.enums import MLTask, Modality
from datacrawlr.utils.logger import get_logger

log = get_logger(__name__)


# --------------------------------------------------------------------------
# Signal → modality mappings + weights
# --------------------------------------------------------------------------

# File format families. Match against lowercased ``file_formats`` entries.
_FORMAT_TO_MODALITY: dict[str, Modality] = {
    # IMAGE
    "png": Modality.IMAGE,
    "jpg": Modality.IMAGE,
    "jpeg": Modality.IMAGE,
    "tiff": Modality.IMAGE,
    "webp": Modality.IMAGE,
    "bmp": Modality.IMAGE,
    "svg": Modality.IMAGE,
    "raw": Modality.IMAGE,
    "dicom": Modality.IMAGE,
    # AUDIO
    "wav": Modality.AUDIO,
    "mp3": Modality.AUDIO,
    "flac": Modality.AUDIO,
    "ogg": Modality.AUDIO,
    "m4a": Modality.AUDIO,
    "opus": Modality.AUDIO,
    "aac": Modality.AUDIO,
    # VIDEO
    "mp4": Modality.VIDEO,
    "mov": Modality.VIDEO,
    "mkv": Modality.VIDEO,
    "webm": Modality.VIDEO,
    "avi": Modality.VIDEO,
    # TABULAR
    "csv": Modality.TABULAR,
    "tsv": Modality.TABULAR,
    "parquet": Modality.TABULAR,
    "arff": Modality.TABULAR,
    "feather": Modality.TABULAR,
    "xlsx": Modality.TABULAR,
    "xls": Modality.TABULAR,
    # TEXT (lower priority than tabular when both appear; resolved by
    # higher-weight winning the cumulative score)
    "txt": Modality.TEXT,
    "json": Modality.TEXT,
    "jsonl": Modality.TEXT,
    "md": Modality.TEXT,
    "html": Modality.TEXT,
    "xml": Modality.TEXT,
}

_ML_TASK_TO_MODALITY: dict[MLTask, Modality] = {
    MLTask.OBJECT_DETECTION: Modality.IMAGE,
    MLTask.SEGMENTATION: Modality.IMAGE,
    MLTask.ASR: Modality.AUDIO,
    MLTask.TTS: Modality.AUDIO,
    MLTask.NER: Modality.TEXT,
    MLTask.QA: Modality.TEXT,
    MLTask.SUMMARIZATION: Modality.TEXT,
    MLTask.TRANSLATION: Modality.TEXT,
}

# Tag tokens worth scoring (lowercased substring match).
_TAG_HINTS: dict[str, Modality] = {
    "vision": Modality.IMAGE,
    "cv": Modality.IMAGE,
    "image": Modality.IMAGE,
    "nlp": Modality.TEXT,
    "text": Modality.TEXT,
    "language": Modality.TEXT,
    "speech": Modality.AUDIO,
    "audio": Modality.AUDIO,
    "sound": Modality.AUDIO,
    "video": Modality.VIDEO,
    "tabular": Modality.TABULAR,
    "table": Modality.TABULAR,
    "time-series": Modality.TIME_SERIES,
    "graph": Modality.GRAPH,
}

# Schema column-name hints (substring match, lowercased).
_SCHEMA_HINTS: dict[str, Modality] = {
    "image_url": Modality.IMAGE,
    "image_path": Modality.IMAGE,
    "image_id": Modality.IMAGE,
    "img_path": Modality.IMAGE,
    "audio_path": Modality.AUDIO,
    "audio_url": Modality.AUDIO,
    "audio_id": Modality.AUDIO,
    "waveform": Modality.AUDIO,
    "video_path": Modality.VIDEO,
    "video_url": Modality.VIDEO,
    "transcript": Modality.AUDIO,
    "caption": Modality.IMAGE,
}


# Per-signal weight. The cumulative score per modality drives the
# decision; the highest scoring modality wins. Order matters only for
# ties (deterministic dict insertion order in 3.7+).
_WEIGHT_FORMAT = 0.45
_WEIGHT_ML_TASK = 0.40
_WEIGHT_SCHEMA = 0.35
_WEIGHT_TAG = 0.30
_WEIGHT_CURRENT = 0.35

_HIGH_CONFIDENCE = 0.70  # threshold for "this is a real modality signal"
_OVERRIDE_CONFIDENCE = 0.80  # need 0.8+ to override a non-OTHER current
_OVERRIDE_LEAD = 0.30  # ...AND beat current by this much


# --------------------------------------------------------------------------


class ModalityRefiner(Enricher):
    """Score every modality signal we have and pick the best one."""

    name: ClassVar[str] = "modality_refiner"
    priority: ClassVar[int] = 20

    async def enrich(self, dataset: Dataset) -> Dataset:
        scores = self._score(dataset)
        if not scores:
            return dataset

        current = self._coerce(dataset.modality)
        current_score = scores.get(current, 0.0) if current is not None else 0.0

        # Promote MULTIMODAL when two or more independent signals clear
        # the high-confidence bar.
        confident = [m for m, s in scores.items() if s >= _HIGH_CONFIDENCE]
        if len(confident) >= 2 and current != Modality.MULTIMODAL:
            log.info(
                "modality_refined_multimodal",
                slug=dataset.slug,
                from_=str(current),
                signals={m.value: round(s, 2) for m, s in scores.items()},
            )
            return dataset.model_copy(update={"modality": Modality.MULTIMODAL})

        winner, top_score = max(scores.items(), key=lambda kv: kv[1])
        if winner == current:
            return dataset

        is_other = current == Modality.OTHER or current is None
        clear_lead = (
            top_score >= _OVERRIDE_CONFIDENCE and (top_score - current_score) >= _OVERRIDE_LEAD
        )
        if not (is_other or clear_lead):
            return dataset

        log.info(
            "modality_refined",
            slug=dataset.slug,
            from_=str(current),
            to=winner.value,
            score=round(top_score, 2),
        )
        return dataset.model_copy(update={"modality": winner})

    # ------------------------------------------------------------------

    def _score(self, dataset: Dataset) -> dict[Modality, float]:
        scores: dict[Modality, float] = {}

        for fmt in dataset.file_formats or ():
            mod = _FORMAT_TO_MODALITY.get(fmt.lower().lstrip("."))
            if mod is not None:
                scores[mod] = scores.get(mod, 0.0) + _WEIGHT_FORMAT

        for task in dataset.ml_task or ():
            coerced = _coerce_task(task)
            if coerced is None:
                continue
            mod = _ML_TASK_TO_MODALITY.get(coerced)
            if mod is not None:
                scores[mod] = scores.get(mod, 0.0) + _WEIGHT_ML_TASK

        for tag in dataset.tags or ():
            tl = tag.lower()
            for hint, mod in _TAG_HINTS.items():
                if hint in tl:
                    scores[mod] = scores.get(mod, 0.0) + _WEIGHT_TAG
                    break

        if dataset.schema:
            for field in dataset.schema:
                nl = field.name.lower()
                for hint, mod in _SCHEMA_HINTS.items():
                    if hint in nl:
                        scores[mod] = scores.get(mod, 0.0) + _WEIGHT_SCHEMA
                        break

        # Anchor on whatever the adapter picked.
        current = self._coerce(dataset.modality)
        if current is not None and current != Modality.OTHER:
            scores[current] = scores.get(current, 0.0) + _WEIGHT_CURRENT

        return scores

    @staticmethod
    def _coerce(value: object) -> Modality | None:
        if isinstance(value, Modality):
            return value
        if isinstance(value, str):
            try:
                return Modality(value)
            except ValueError:
                return None
        return None


def _coerce_task(value: object) -> MLTask | None:
    if isinstance(value, MLTask):
        return value
    if isinstance(value, str):
        try:
            return MLTask(value)
        except ValueError:
            return None
    return None


__all__ = ["ModalityRefiner"]
