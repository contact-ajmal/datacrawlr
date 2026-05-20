"""Dense-vector embedding enricher.

Builds a single representation string from the most discriminative
canonical fields (name + description + tags + modality + ml_task +
domain), embeds it with ``BAAI/bge-small-en-v1.5`` (384-d, cosine), and
records the embedding plus the model version on the Dataset.

Design notes:

    * The SentenceTransformer model is loaded lazily on first use. Tests
      inject a stub encoder via the ``encode_fn`` constructor argument
      so unit tests never download the 130 MB checkpoint.
    * Encoding is CPU-bound; we offload to the default thread pool so an
      async worker doesn't block the event loop on a long batch.
    * ``normalize_embeddings=True`` produces unit vectors, which makes
      cosine distance the natural pgvector ``<=>`` metric.
    * Representation is capped at ``MAX_REPR_CHARS`` so we don't pay
      tokenizer cost on long-form datasets — the model is trained on a
      512-token window anyway, and bge-small saturates quality well
      before that.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from typing import Any, ClassVar

from datacrawlr.enrichment.pipeline import Enricher
from datacrawlr.models.dataset import Dataset
from datacrawlr.models.orm import EMBEDDING_DIM
from datacrawlr.utils.logger import get_logger

log = get_logger(__name__)


#: Default model. 384-d, ~130 MB on disk, strong on retrieval benchmarks.
DEFAULT_MODEL = "BAAI/bge-small-en-v1.5"

#: Representation char cap. Roughly ~512 tokens for the bge tokenizer.
MAX_REPR_CHARS = 2000

#: Module-level model cache. Multiple enricher instances created with
#: the same model name share one underlying SentenceTransformer to keep
#: memory bounded (the worker may instantiate the enricher per task).
_MODEL_CACHE: dict[str, Any] = {}


EncodeFn = Callable[[str], list[float]]


class EmbeddingEnricher(Enricher):
    """Embed the dataset representation into a 384-d unit vector."""

    name: ClassVar[str] = "embedding_enricher"
    priority: ClassVar[int] = 50

    def __init__(
        self,
        model_name: str = DEFAULT_MODEL,
        *,
        encode_fn: EncodeFn | None = None,
    ) -> None:
        self.model_name = model_name
        self._encode_fn = encode_fn

    # ------------------------------------------------------------------
    # Enricher API
    # ------------------------------------------------------------------

    async def enrich(self, dataset: Dataset) -> Dataset:
        text = self._build_representation(dataset)
        if not text.strip():
            return dataset

        embedding = await self._embed(text)
        if len(embedding) != EMBEDDING_DIM:
            log.warning(
                "embedding_dim_mismatch",
                slug=dataset.slug,
                expected=EMBEDDING_DIM,
                got=len(embedding),
                model=self.model_name,
            )
            return dataset

        log.info(
            "dataset_embedded",
            slug=dataset.slug,
            model=self.model_name,
            dim=len(embedding),
        )
        return dataset.model_copy(
            update={
                "embedding": embedding,
                "embedding_model_version": self.model_name,
            }
        )

    # ------------------------------------------------------------------
    # Internals (also exercised by tests)
    # ------------------------------------------------------------------

    def _build_representation(self, dataset: Dataset) -> str:
        """Concatenate the most discriminative canonical fields.

        Order matters: name first (highest signal), then descriptions,
        then categorical metadata. Cap at :data:`MAX_REPR_CHARS`.
        """
        parts: list[str] = []
        if dataset.name:
            parts.append(dataset.name)
        if dataset.description:
            parts.append(dataset.description)
        if dataset.long_description:
            parts.append(dataset.long_description)
        if dataset.tags:
            parts.append("tags: " + ", ".join(dataset.tags))
        if dataset.modality:
            parts.append(f"modality: {dataset.modality}")
        if dataset.ml_task:
            parts.append("tasks: " + ", ".join(str(t) for t in dataset.ml_task))
        if dataset.domain:
            parts.append("domain: " + ", ".join(dataset.domain))
        if dataset.language:
            parts.append("language: " + ", ".join(dataset.language))
        text = " · ".join(parts)
        if len(text) > MAX_REPR_CHARS:
            text = text[:MAX_REPR_CHARS]
        return text

    async def _embed(self, text: str) -> list[float]:
        """Encode ``text`` into a unit-norm float vector.

        Uses the injected ``encode_fn`` when present (unit tests). For
        real model invocation, lazy-loads the SentenceTransformer
        checkpoint and offloads the CPU-bound encode call to the default
        thread pool.
        """
        if self._encode_fn is not None:
            return self._encode_fn(text)

        model = _load_model(self.model_name)
        loop = asyncio.get_running_loop()
        vector = await loop.run_in_executor(
            None,
            lambda: model.encode(text, normalize_embeddings=True),
        )
        # SentenceTransformer returns a numpy array — flatten to a Python
        # list of floats so SQLAlchemy + pgvector can bind it natively.
        return [float(x) for x in vector.tolist()]


def _load_model(model_name: str) -> Any:
    """Get-or-create the cached SentenceTransformer instance."""
    cached = _MODEL_CACHE.get(model_name)
    if cached is not None:
        return cached
    # Imported here so unit tests that inject ``encode_fn`` never pay the
    # cost of importing sentence_transformers + torch.
    from sentence_transformers import SentenceTransformer

    log.info("embedding_model_loading", model=model_name)
    model = SentenceTransformer(model_name)
    _MODEL_CACHE[model_name] = model
    return model


async def embed_text(text: str, *, model_name: str = DEFAULT_MODEL) -> list[float]:
    """Embed a free-form string into a unit-norm 384-d vector.

    Module-level helper so the model-side ``ModelEmbeddingEnricher``
    can reuse the SentenceTransformer cache without instantiating an
    :class:`EmbeddingEnricher` (which is dataset-typed). CPU-bound;
    offloads to the default executor.
    """
    import asyncio as _asyncio

    model = _load_model(model_name)
    loop = _asyncio.get_running_loop()
    vector = await loop.run_in_executor(
        None,
        lambda: model.encode(text, normalize_embeddings=True),
    )
    return [float(x) for x in vector.tolist()]


__all__ = [
    "DEFAULT_MODEL",
    "MAX_REPR_CHARS",
    "EmbeddingEnricher",
    "embed_text",
]
