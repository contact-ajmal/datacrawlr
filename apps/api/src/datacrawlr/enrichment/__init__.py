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

from datacrawlr.enrichment.ai_summary import AISummaryEnricher
from datacrawlr.enrichment.embedding import EmbeddingEnricher
from datacrawlr.enrichment.license_analyzer import LicenseAnalyzer
from datacrawlr.enrichment.ml_task_classifier import MLTaskClassifier
from datacrawlr.enrichment.modality_detector import ModalityRefiner
from datacrawlr.enrichment.model_ai_summary import ModelAISummaryEnricher
from datacrawlr.enrichment.model_embedding import ModelEmbeddingEnricher
from datacrawlr.enrichment.model_license import (
    ModelLicenseAnalyzer,
    ModelLicenseWarner,
)
from datacrawlr.enrichment.model_pipeline import (
    ModelEnricher,
    ModelEnrichmentPipeline,
)
from datacrawlr.enrichment.model_quality import ModelQualityScorer
from datacrawlr.enrichment.pipeline import Enricher, EnrichmentPipeline
from datacrawlr.enrichment.quality import QualityScorer


def default_pipeline() -> EnrichmentPipeline:
    """Production chain — ml_task → modality → license → quality → embedding → ai_summary.

    Priority order is set by each enricher's ``priority`` ClassVar
    (10/20/30/40/50/60). Quality scoring runs before the embedder because
    its formula doesn't depend on the embedding. The AI summary stage runs
    last because it's the only stage that costs real money — putting it
    after embedding means we never burn LLM budget on a record whose
    cheaper enrichments failed.
    """
    return EnrichmentPipeline(
        [
            MLTaskClassifier(),
            ModalityRefiner(),
            LicenseAnalyzer(),
            QualityScorer(),
            EmbeddingEnricher(),
            AISummaryEnricher(),
        ]
    )


def default_model_pipeline() -> ModelEnrichmentPipeline:
    """Production chain for the Model index.

    Order: license analyzer → license warner → embedding → AI summary
    → quality scorer. Priorities are baked into each enricher; the
    pipeline just sorts them. License analysis runs first so the
    intelligence + warnings exist before the quality scorer counts
    "has license" and before the AI summary references the risk.
    """
    return ModelEnrichmentPipeline(
        [
            ModelLicenseAnalyzer(),
            ModelLicenseWarner(),
            ModelEmbeddingEnricher(),
            ModelAISummaryEnricher(),
            ModelQualityScorer(),
        ]
    )


__all__ = [
    "AISummaryEnricher",
    "EmbeddingEnricher",
    "Enricher",
    "EnrichmentPipeline",
    "LicenseAnalyzer",
    "MLTaskClassifier",
    "ModalityRefiner",
    "ModelAISummaryEnricher",
    "ModelEmbeddingEnricher",
    "ModelEnricher",
    "ModelEnrichmentPipeline",
    "ModelLicenseAnalyzer",
    "ModelLicenseWarner",
    "ModelQualityScorer",
    "QualityScorer",
    "default_model_pipeline",
    "default_pipeline",
]
