"""Tests for the ModalityRefiner enricher."""

from __future__ import annotations

from datacrawlr.enrichment.modality_detector import ModalityRefiner
from datacrawlr.models.dataset import SchemaField
from datacrawlr.models.enums import MLTask, Modality

from .conftest import make_dataset


async def test_file_formats_pick_image() -> None:
    ds = make_dataset(file_formats=["png", "jpg"])
    enriched = await ModalityRefiner().enrich(ds)
    assert enriched.modality == Modality.IMAGE.value


async def test_file_formats_pick_audio() -> None:
    ds = make_dataset(file_formats=["wav", "flac"])
    enriched = await ModalityRefiner().enrich(ds)
    assert enriched.modality == Modality.AUDIO.value


async def test_file_formats_pick_tabular() -> None:
    ds = make_dataset(file_formats=["parquet"])
    enriched = await ModalityRefiner().enrich(ds)
    assert enriched.modality == Modality.TABULAR.value


async def test_ml_task_promotes_audio() -> None:
    """An ASR ml_task is strong enough to overturn OTHER."""
    ds = make_dataset(ml_task=[MLTask.ASR])
    enriched = await ModalityRefiner().enrich(ds)
    assert enriched.modality == Modality.AUDIO.value


async def test_tags_promote_text() -> None:
    ds = make_dataset(tags=["nlp", "language"])
    enriched = await ModalityRefiner().enrich(ds)
    assert enriched.modality == Modality.TEXT.value


async def test_schema_hint_image() -> None:
    ds = make_dataset(
        schema=[
            SchemaField(name="image_url", type="string"),
            SchemaField(name="caption", type="string"),
        ]
    )
    enriched = await ModalityRefiner().enrich(ds)
    assert enriched.modality == Modality.IMAGE.value


async def test_multimodal_when_two_independent_signals() -> None:
    """File formats AND an ml_task in another modality → MULTIMODAL."""
    ds = make_dataset(
        file_formats=["png", "jpg", "wav"],
        ml_task=[MLTask.ASR],
    )
    enriched = await ModalityRefiner().enrich(ds)
    assert enriched.modality == Modality.MULTIMODAL.value


async def test_does_not_override_strong_existing() -> None:
    """A confident existing modality stays unless the alternative
    beats it by 0.3 with score >= 0.8."""
    ds = make_dataset(
        modality=Modality.TEXT,
        # Only a weak tag signal for image — should not flip TEXT.
        tags=["vision"],
    )
    enriched = await ModalityRefiner().enrich(ds)
    assert enriched.modality == Modality.TEXT.value


async def test_overrides_other_with_anything() -> None:
    """OTHER means the adapter punted; even one moderate signal wins."""
    ds = make_dataset(modality=Modality.OTHER, file_formats=["csv"])
    enriched = await ModalityRefiner().enrich(ds)
    assert enriched.modality == Modality.TABULAR.value


async def test_no_signals_no_change() -> None:
    ds = make_dataset(modality=Modality.OTHER)
    enriched = await ModalityRefiner().enrich(ds)
    # No file formats / tasks / tags / schema → no changes.
    assert enriched.modality == Modality.OTHER.value
