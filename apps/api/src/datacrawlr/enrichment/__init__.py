"""Enrichment pipeline + concrete enrichers.

A Dataset coming out of the normalization layer is canonical but
content-only. The enrichment stage layers AI-derived signals on top:
ML-task classification, modality refinement, license intelligence, and
a final pass on quality / popularity / freshness scores.

Public surface:

    EnrichmentPipeline       chain runner, priority-ordered
    Enricher                 ABC every stage extends
    default_pipeline()       build the production chain

Individual enrichers are also exported for direct unit testing.
"""

from __future__ import annotations

from datacrawlr.enrichment.license_analyzer import LicenseAnalyzer
from datacrawlr.enrichment.ml_task_classifier import MLTaskClassifier
from datacrawlr.enrichment.modality_detector import ModalityRefiner
from datacrawlr.enrichment.pipeline import Enricher, EnrichmentPipeline
from datacrawlr.enrichment.quality import QualityScorer


def default_pipeline() -> EnrichmentPipeline:
    """The production chain — ml_task → modality → license → quality."""
    return EnrichmentPipeline(
        [
            MLTaskClassifier(),
            ModalityRefiner(),
            LicenseAnalyzer(),
            QualityScorer(),
        ]
    )


__all__ = [
    "Enricher",
    "EnrichmentPipeline",
    "LicenseAnalyzer",
    "MLTaskClassifier",
    "ModalityRefiner",
    "QualityScorer",
    "default_pipeline",
]
