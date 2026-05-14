"""Tests for the EmbeddingEnricher.

Unit tests inject a deterministic stub encoder so they run in
milliseconds without downloading the SentenceTransformer checkpoint.

A real-model test is gated behind module availability and a
``DATACRAWLR_RUN_EMBEDDING_INTEGRATION`` env flag — left off in CI
where the 130 MB model download is wasteful, easy to flip on locally
with ``DATACRAWLR_RUN_EMBEDDING_INTEGRATION=1 pytest``.
"""

from __future__ import annotations

import hashlib
import os
from collections.abc import Iterable

import pytest

from datacrawlr.enrichment.embedding import (
    DEFAULT_MODEL,
    MAX_REPR_CHARS,
    EmbeddingEnricher,
)
from datacrawlr.models.enums import MLTask, Modality
from datacrawlr.models.orm import EMBEDDING_DIM

from .conftest import make_dataset

# --------------------------------------------------------------------------
# Stub encoder
# --------------------------------------------------------------------------


def _deterministic_encoder(text: str) -> list[float]:
    """Hash-based pseudo-embedding.

    Same text → same vector; texts that overlap a lot share more of
    their hash neighbourhood, so the cosine similarity is loosely
    related to content. Good enough to test that the *plumbing* works
    without loading a real model.
    """
    digest = hashlib.sha512(text.encode("utf-8")).digest()
    raw = [b / 255.0 for b in digest]
    while len(raw) < EMBEDDING_DIM:
        digest = hashlib.sha512(digest).digest()
        raw.extend(b / 255.0 for b in digest)
    return raw[:EMBEDDING_DIM]


def _cosine(a: Iterable[float], b: Iterable[float]) -> float:
    av = list(a)
    bv = list(b)
    dot = sum(x * y for x, y in zip(av, bv, strict=False))
    norm_a = sum(x * x for x in av) ** 0.5
    norm_b = sum(x * x for x in bv) ** 0.5
    if norm_a == 0 or norm_b == 0:
        return 0.0
    return dot / (norm_a * norm_b)


# --------------------------------------------------------------------------
# Representation builder
# --------------------------------------------------------------------------


def test_representation_includes_core_fields() -> None:
    ds = make_dataset(
        name="Wiki Text",
        description="A corpus of wikipedia articles.",
        tags=["nlp", "english"],
        ml_task=[MLTask.GENERATION],
        modality=Modality.TEXT,
        domain=["general"],
        language=["en"],
    )
    repr_text = EmbeddingEnricher()._build_representation(ds)
    assert "Wiki Text" in repr_text
    assert "wikipedia" in repr_text
    assert "nlp" in repr_text
    assert "text" in repr_text  # modality
    assert "generation" in repr_text  # ml_task
    assert "general" in repr_text  # domain
    assert "en" in repr_text  # language


def test_representation_is_capped() -> None:
    """Long descriptions are truncated to MAX_REPR_CHARS."""
    long_desc = "blah " * 1000  # 5000 chars
    ds = make_dataset(long_description=long_desc)
    repr_text = EmbeddingEnricher()._build_representation(ds)
    assert len(repr_text) <= MAX_REPR_CHARS


def test_representation_handles_missing_optionals() -> None:
    """Optional fields absent → still produces something embeddable."""
    repr_text = EmbeddingEnricher()._build_representation(make_dataset(name="X", description="Y"))
    assert "X" in repr_text
    assert "Y" in repr_text


# --------------------------------------------------------------------------
# Enrich (with stub encoder)
# --------------------------------------------------------------------------


async def test_enrich_sets_embedding_and_model_version() -> None:
    enricher = EmbeddingEnricher(encode_fn=_deterministic_encoder)
    enriched = await enricher.enrich(make_dataset())
    assert enriched.embedding is not None
    assert len(enriched.embedding) == EMBEDDING_DIM
    assert enriched.embedding_model_version == DEFAULT_MODEL


async def test_enrich_skips_blank_representation(monkeypatch: pytest.MonkeyPatch) -> None:
    """If the representation comes out whitespace-only, no embed call."""
    enricher = EmbeddingEnricher(encode_fn=_deterministic_encoder)
    # Pydantic's NonEmptyStr blocks an empty-name Dataset at construction
    # time, so we patch the builder to simulate an all-blank corner
    # case (e.g. a malformed Dataset slipping past validation).
    monkeypatch.setattr(
        EmbeddingEnricher,
        "_build_representation",
        lambda self, dataset: "   ",
    )
    enriched = await enricher.enrich(make_dataset())
    assert enriched.embedding is None


async def test_enrich_records_custom_model_name() -> None:
    enricher = EmbeddingEnricher(
        "custom/model-v2",
        encode_fn=_deterministic_encoder,
    )
    enriched = await enricher.enrich(make_dataset())
    assert enriched.embedding_model_version == "custom/model-v2"


async def test_dimension_mismatch_logs_and_skips() -> None:
    """A stub returning the wrong dimension shouldn't poison the row."""

    def bad_encoder(_: str) -> list[float]:
        return [0.5] * 100  # wrong dim

    enricher = EmbeddingEnricher(encode_fn=bad_encoder)
    enriched = await enricher.enrich(make_dataset())
    assert enriched.embedding is None
    assert enriched.embedding_model_version is None


async def test_priority_is_50() -> None:
    """Phase 6.2 spec — embedding runs between license analyzer (30)
    and quality scorer (40 today, but logically after embedding)."""
    assert EmbeddingEnricher.priority == 50


# --------------------------------------------------------------------------
# Loose semantic-sanity test using the stub encoder
# --------------------------------------------------------------------------


async def test_identical_text_produces_identical_vector() -> None:
    enricher = EmbeddingEnricher(encode_fn=_deterministic_encoder)
    a = await enricher.enrich(make_dataset(name="ImageNet"))
    b = await enricher.enrich(make_dataset(name="ImageNet"))
    assert a.embedding == b.embedding


async def test_different_text_produces_different_vector() -> None:
    enricher = EmbeddingEnricher(encode_fn=_deterministic_encoder)
    a = await enricher.enrich(make_dataset(name="ImageNet"))
    b = await enricher.enrich(make_dataset(name="WikiText"))
    assert a.embedding != b.embedding


# --------------------------------------------------------------------------
# Real model integration — opt-in only
# --------------------------------------------------------------------------


_RUN_INTEGRATION = os.environ.get("DATACRAWLR_RUN_EMBEDDING_INTEGRATION", "0").lower() in {
    "1",
    "true",
    "yes",
}


@pytest.mark.skipif(
    not _RUN_INTEGRATION,
    reason="set DATACRAWLR_RUN_EMBEDDING_INTEGRATION=1 to download bge-small and run",
)
async def test_real_model_same_topic_has_higher_similarity() -> None:
    """Two NLP datasets should embed closer together than NLP vs CV.

    Loads the real bge-small-en-v1.5 checkpoint (~130 MB) on first call.
    Skipped unless ``DATACRAWLR_RUN_EMBEDDING_INTEGRATION=1`` is in env.
    """
    enricher = EmbeddingEnricher()

    nlp_a = await enricher.enrich(
        make_dataset(
            name="WikiText",
            description="A wikipedia text corpus for language modeling.",
            modality=Modality.TEXT,
            tags=["nlp"],
        )
    )
    nlp_b = await enricher.enrich(
        make_dataset(
            name="BookCorpus",
            description="Books for language model pretraining.",
            modality=Modality.TEXT,
            tags=["nlp"],
        )
    )
    cv = await enricher.enrich(
        make_dataset(
            name="ImageNet",
            description="A 14M image classification dataset.",
            modality=Modality.IMAGE,
            tags=["vision"],
        )
    )

    assert nlp_a.embedding and nlp_b.embedding and cv.embedding
    assert len(nlp_a.embedding) == EMBEDDING_DIM

    sim_same = _cosine(nlp_a.embedding, nlp_b.embedding)
    sim_diff = _cosine(nlp_a.embedding, cv.embedding)
    assert sim_same > sim_diff
