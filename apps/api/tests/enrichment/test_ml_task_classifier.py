"""Tests for the rule-based MLTaskClassifier enricher."""

from __future__ import annotations

from datacrawlr.enrichment.ml_task_classifier import MLTaskClassifier
from datacrawlr.models.dataset import SchemaField
from datacrawlr.models.enums import MLTask

from .conftest import make_dataset


async def test_explicit_tag_classifies() -> None:
    """A ``task_categories:image-classification`` tag pins CLASSIFICATION."""
    ds = make_dataset(tags=["task_categories:image-classification"])
    enriched = await MLTaskClassifier().enrich(ds)
    assert MLTask.CLASSIFICATION.value in enriched.ml_task


async def test_card_data_marker_classifies() -> None:
    """A namespaced ``card:`` marker counts as cardData (lower confidence)."""
    ds = make_dataset(tags=["card:summarization"])
    enriched = await MLTaskClassifier().enrich(ds)
    assert MLTask.SUMMARIZATION.value in enriched.ml_task


async def test_description_regex_object_detection() -> None:
    ds = make_dataset(
        description="A benchmark for object detection with bounding boxes.",
    )
    enriched = await MLTaskClassifier().enrich(ds)
    assert MLTask.OBJECT_DETECTION.value in enriched.ml_task


async def test_description_regex_translation() -> None:
    ds = make_dataset(
        long_description="Sentence pairs for machine translation between English and French.",
    )
    enriched = await MLTaskClassifier().enrich(ds)
    assert MLTask.TRANSLATION.value in enriched.ml_task


async def test_schema_numeric_target_implies_regression() -> None:
    ds = make_dataset(
        schema=[
            SchemaField(name="feature_1", type="float"),
            SchemaField(name="target", type="float"),
        ],
    )
    enriched = await MLTaskClassifier().enrich(ds)
    assert MLTask.REGRESSION.value in enriched.ml_task


async def test_schema_categorical_target_implies_classification() -> None:
    ds = make_dataset(
        schema=[
            SchemaField(name="x1", type="float"),
            SchemaField(name="label", type="enum<a,b,c>"),
        ],
    )
    enriched = await MLTaskClassifier().enrich(ds)
    assert MLTask.CLASSIFICATION.value in enriched.ml_task


async def test_no_signals_no_change() -> None:
    """If no rule fires we keep the existing (empty) list untouched."""
    ds = make_dataset()
    enriched = await MLTaskClassifier().enrich(ds)
    assert enriched.ml_task == []
    # Same instance, no allocation churn.
    assert enriched is ds


async def test_existing_ml_task_preserved_and_extended() -> None:
    """Adapter-provided tasks survive; the classifier only adds."""
    ds = make_dataset(
        ml_task=[MLTask.GENERATION],
        tags=["task_categories:question-answering"],
    )
    enriched = await MLTaskClassifier().enrich(ds)
    assert MLTask.GENERATION.value in enriched.ml_task
    assert MLTask.QA.value in enriched.ml_task


async def test_multiple_signals_unique_dedup() -> None:
    """A tag AND a description match for the same task should produce
    one entry, not two."""
    ds = make_dataset(
        tags=["task_categories:summarization"],
        description="A corpus for summarization research.",
    )
    enriched = await MLTaskClassifier().enrich(ds)
    assert enriched.ml_task.count(MLTask.SUMMARIZATION.value) == 1
