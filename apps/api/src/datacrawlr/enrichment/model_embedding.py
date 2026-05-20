"""Embedding enricher for the Model index.

Mirrors :class:`~datacrawlr.enrichment.embedding.EmbeddingEnricher`
on the model side. Uses the same ``BAAI/bge-small-en-v1.5`` checkpoint
(384-d, cosine-normalized) so models and datasets land in the same
vector space — opens the door to cross-entity similarity surfaces
later without re-embedding either side.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import ClassVar

from datacrawlr.enrichment.embedding import (
    DEFAULT_MODEL,
    MAX_REPR_CHARS,
    embed_text,
)
from datacrawlr.enrichment.model_pipeline import ModelEnricher
from datacrawlr.models.model_card import Model
from datacrawlr.models.orm import EMBEDDING_DIM
from datacrawlr.utils.logger import get_logger

log = get_logger(__name__)


EncodeFn = Callable[[str], list[float]]


class ModelEmbeddingEnricher(ModelEnricher):
    """Embed the model representation into a 384-d unit vector."""

    name: ClassVar[str] = "model_embedding"
    priority: ClassVar[int] = 50

    def __init__(
        self,
        model_name: str = DEFAULT_MODEL,
        *,
        encode_fn: EncodeFn | None = None,
    ) -> None:
        self.model_name = model_name
        self._encode_fn = encode_fn

    async def enrich(self, model: Model) -> Model:
        text = self._build_representation(model)
        if not text.strip():
            return model

        if self._encode_fn is not None:
            embedding = self._encode_fn(text)
        else:
            embedding = await embed_text(text, model_name=self.model_name)

        if len(embedding) != EMBEDDING_DIM:
            log.warning(
                "model_embedding_dim_mismatch",
                slug=model.slug,
                expected=EMBEDDING_DIM,
                got=len(embedding),
                model_name=self.model_name,
            )
            return model

        log.info(
            "model_embedded",
            slug=model.slug,
            model_name=self.model_name,
            dim=len(embedding),
        )
        return model.model_copy(
            update={
                "embedding": embedding,
                "embedding_model_version": self.model_name,
            }
        )

    def _build_representation(self, model: Model) -> str:
        """Concatenate the most discriminative model fields.

        Order matters: name first (highest signal), then descriptive
        + categorical metadata. Benchmark scores get included so two
        models with similar text but very different capability
        profiles don't collide in vector space. Cap at
        :data:`MAX_REPR_CHARS`.
        """
        parts: list[str] = []
        if model.name:
            parts.append(model.name)
        if model.description:
            parts.append(model.description)
        if model.long_description and len(model.long_description) > 80:
            parts.append(model.long_description)
        if model.organization:
            parts.append(f"organization: {model.organization}")
        if model.model_family:
            parts.append(f"family: {model.model_family}")
        if model.modalities_input:
            parts.append(
                "input modalities: "
                + ", ".join(str(m) for m in model.modalities_input)
            )
        if model.modalities_output:
            parts.append(
                "output modalities: "
                + ", ".join(str(m) for m in model.modalities_output)
            )
        if model.tags:
            parts.append("tags: " + ", ".join(model.tags))
        if model.parameters:
            parts.append(f"parameters: {model.parameters:,}")
        if model.context_window:
            parts.append(f"context_window: {model.context_window:,}")
        # Top-3 benchmark scores by score value — the differentiating
        # signal between a 7B and a 70B that share text descriptions.
        if model.benchmark_scores:
            top = sorted(
                model.benchmark_scores, key=lambda s: -s.score
            )[:3]
            parts.append(
                "benchmarks: "
                + ", ".join(f"{s.benchmark}={s.score:.1f}" for s in top)
            )

        text = " · ".join(parts)
        if len(text) > MAX_REPR_CHARS:
            text = text[:MAX_REPR_CHARS]
        return text


__all__ = ["ModelEmbeddingEnricher"]
