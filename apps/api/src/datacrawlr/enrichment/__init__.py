"""Enrichment pipeline + concrete enrichers.

A Dataset coming out of the normalization layer is canonical but
content-only. The enrichment stage layers AI-derived signals on top:
ML-task classification, modality refinement, license intelligence,
dense embeddings, and a final pass on quality / popularity / freshness
scores.

Public surface:

    EnrichmentPipeline       chain runner, priority-ordered
    Enricher                 ABC every stage extends
    default_pipeline()       build the production chain

Individual enrichers are also exported for direct unit testing.
"""

from __future__ import annotations

from datacrawlr.enrichment.embedding import EmbeddingEnricher
from datacrawlr.enrichment.license_analyzer import LicenseAnalyzer
from datacrawlr.enrichment.ml_task_classifier import MLTaskClassifier
from datacrawlr.enrichment.modality_detector import ModalityRefiner
from datacrawlr.enrichment.pipeline import Enricher, EnrichmentPipeline
from datacrawlr.enrichment.quality import QualityScorer


def default_pipeline() -> EnrichmentPipeline:
    """Production chain — ml_task → modality → license → quality → embedding.

    Priority order is set by each enricher's ``priority`` ClassVar
    (10/20/30/40/50). Quality scoring runs before the embedder because
    its formula doesn't depend on the embedding; putting the embedder
    last keeps the longest-running stage isolated and easy to skip when
    the model isn't installed (CI without the heavy ML deps).
    """
    return EnrichmentPipeline(
        [
            MLTaskClassifier(),
            ModalityRefiner(),
            LicenseAnalyzer(),
            QualityScorer(),
            EmbeddingEnricher(),
        ]
    )


__all__ = [
    "EmbeddingEnricher",
    "Enricher",
    "EnrichmentPipeline",
    "LicenseAnalyzer",
    "MLTaskClassifier",
    "ModalityRefiner",
    "QualityScorer",
    "default_pipeline",
]
