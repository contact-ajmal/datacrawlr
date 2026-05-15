"""Tests for the EnrichmentPipeline runner."""

from __future__ import annotations

from typing import ClassVar

from datacrawlr.enrichment import default_pipeline
from datacrawlr.enrichment.pipeline import Enricher, EnrichmentPipeline
from datacrawlr.models.dataset import Dataset

from .conftest import make_dataset


class _Append(Enricher):
    """Test enricher that appends to ``tags`` so we can observe ordering."""

    def __init__(self, name: str, priority: int) -> None:
        self._name = name
        self._priority = priority

    @property
    def name(self) -> str:  # type: ignore[override]
        return self._name

    @property
    def priority(self) -> int:  # type: ignore[override]
        return self._priority

    async def enrich(self, dataset: Dataset) -> Dataset:
        return dataset.model_copy(update={"tags": [*dataset.tags, self._name]})


class _Boom(Enricher):
    name: ClassVar[str] = "boom"
    priority: ClassVar[int] = 50

    async def enrich(self, dataset: Dataset) -> Dataset:
        raise RuntimeError("intentional")


async def test_run_chains_in_priority_order() -> None:
    pipeline = EnrichmentPipeline(
        [
            _Append("c", priority=30),
            _Append("a", priority=10),
            _Append("b", priority=20),
        ]
    )
    enriched = await pipeline.run(make_dataset(tags=[]))
    assert enriched.tags == ["a", "b", "c"]


async def test_run_isolates_failures() -> None:
    """An exception in one enricher does not break the chain."""
    pipeline = EnrichmentPipeline(
        [
            _Append("first", priority=10),
            _Boom(),
            _Append("third", priority=100),
        ]
    )
    enriched = await pipeline.run(make_dataset(tags=[]))
    assert enriched.tags == ["first", "third"]


async def test_default_pipeline_has_all_six_enrichers() -> None:
    """Spec priorities — ml_task(10) → modality(20) → license(30) →
    quality(40) → embedding(50) → ai_summary(60)."""
    pipeline = default_pipeline()
    names = [e.name for e in pipeline.enrichers]
    assert names == [
        "ml_task_classifier",
        "modality_refiner",
        "license_analyzer",
        "quality_scorer",
        "embedding_enricher",
        "ai_summary_enricher",
    ]


async def test_end_to_end_real_dataset_produces_scores() -> None:
    """Run the production chain (with a stub embedder) over a realistic
    dataset and verify each enricher's footprint shows up in the output.

    Build the pipeline by hand so the embedder gets a stub encode_fn —
    otherwise this test would download the 130 MB SentenceTransformer
    checkpoint on every run.
    """
    from datacrawlr.enrichment import (
        EmbeddingEnricher,
        EnrichmentPipeline,
        LicenseAnalyzer,
        MLTaskClassifier,
        ModalityRefiner,
        QualityScorer,
    )
    from datacrawlr.models.orm import EMBEDDING_DIM

    pipeline = EnrichmentPipeline(
        [
            MLTaskClassifier(),
            ModalityRefiner(),
            LicenseAnalyzer(),
            EmbeddingEnricher(encode_fn=lambda _text: [0.1] * EMBEDDING_DIM),
            QualityScorer(),
        ]
    )

    ds = make_dataset(
        tags=["task_categories:image-classification", "vision"],
        file_formats=["png", "jpg"],
        license="MIT",
        long_description="A complete dataset.",
        downloads_count=1_000,
    )
    enriched = await pipeline.run(ds)
    # Classifier added the task.
    assert "classification" in enriched.ml_task
    # Modality refiner promoted IMAGE from OTHER.
    assert enriched.modality == "image"
    # License analyzer produced intelligence.
    assert enriched.license_intelligence is not None
    assert enriched.license_intelligence.risk_level == "low"
    # Embedder ran.
    assert enriched.embedding is not None
    assert len(enriched.embedding) == EMBEDDING_DIM
    # Quality scorer set the final scores.
    assert enriched.metadata_quality_score > 0
    assert enriched.popularity_score > 0
