"""Model enrichment pipeline tests.

Covers each of the five model-side enrichers in isolation:

    * ModelEmbeddingEnricher — dim correct + representation captures
      the differentiating signals (name, family, benchmarks).
    * ModelAISummaryEnricher — round-trips a deterministic stub
      client and parses SUMMARY / INSIGHTS correctly.
    * ModelLicenseAnalyzer — fills license_intelligence from
      LICENSE_PROFILES.
    * ModelLicenseWarner — Llama / Gemma / non-commercial cases.
    * ModelQualityScorer — completeness deltas hit expected ranges.

All tests run offline. The embedding test stubs the encoder via the
``encode_fn`` constructor argument; the AI summary test injects a
``_StubClient`` that mirrors the dataset-side fixture.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pytest

from datacrawlr.enrichment.llm_client import LLMClient
from datacrawlr.enrichment.model_ai_summary import ModelAISummaryEnricher
from datacrawlr.enrichment.model_embedding import ModelEmbeddingEnricher
from datacrawlr.enrichment.model_license import (
    ModelLicenseAnalyzer,
    ModelLicenseWarner,
)
from datacrawlr.enrichment.model_quality import ModelQualityScorer
from datacrawlr.models.enums import (
    AccessType,
    BenchmarkName,
    BenchmarkSource,
    LicenseType,
    Modality,
    ModelAccessType,
    ModelSourcePlatform,
    WarningLevel,
)
from datacrawlr.models.model_card import BenchmarkScore, Model, ModelPricing


def _make_model(**overrides: Any) -> Model:
    now = datetime.now(UTC)
    base: dict[str, Any] = {
        "model_id": "00000000-0000-0000-0000-000000000001",
        "slug": "test-model",
        "name": "Test Model 7B",
        "description": "A test model used by the enrichment tests.",
        "source_platform": ModelSourcePlatform.HUGGINGFACE,
        "source_url": "https://huggingface.co/test/test-model-7b",
        "source_native_id": "test/test-model-7b",
        "access_type": AccessType.PUBLIC,
        "model_access": ModelAccessType.OPEN_WEIGHTS,
        "organization": "test-org",
        "model_family": "test-family",
        "modalities_input": [Modality.TEXT],
        "modalities_output": [Modality.TEXT],
        "parameters": 7_000_000_000,
        "context_window": 32_000,
        "indexed_at": now,
        "last_seen_at": now,
    }
    base.update(overrides)
    return Model.model_validate(base)


# --------------------------------------------------------------------------
# Embedding
# --------------------------------------------------------------------------


def _fake_encoder(text: str) -> list[float]:
    """Deterministic 384-d unit-norm vector keyed on the text length."""
    seed = len(text) % 7 + 1
    raw = [(i + seed) % 5 + 1 for i in range(384)]
    norm = sum(v * v for v in raw) ** 0.5
    return [v / norm for v in raw]


async def test_model_embedding_dim_is_384() -> None:
    enricher = ModelEmbeddingEnricher(encode_fn=_fake_encoder)
    out = await enricher.enrich(_make_model())
    assert out.embedding is not None
    assert len(out.embedding) == 384
    assert out.embedding_model_version is not None


async def test_model_embedding_representation_includes_benchmarks() -> None:
    """Two models with the same name + description but very different
    benchmark scores should produce different representations — that's
    the whole point of including benchmarks in the embedding text."""
    captured: list[str] = []

    def capture(text: str) -> list[float]:
        captured.append(text)
        return _fake_encoder(text)

    enricher = ModelEmbeddingEnricher(encode_fn=capture)

    weak = _make_model(
        benchmark_scores=[
            BenchmarkScore(
                benchmark=BenchmarkName.MMLU_PRO,
                score=15.0,
                source=BenchmarkSource.OPEN_LLM_LEADERBOARD,
            ),
        ]
    )
    strong = _make_model(
        benchmark_scores=[
            BenchmarkScore(
                benchmark=BenchmarkName.MMLU_PRO,
                score=85.0,
                source=BenchmarkSource.OPEN_LLM_LEADERBOARD,
            ),
        ]
    )
    await enricher.enrich(weak)
    await enricher.enrich(strong)
    assert captured[0] != captured[1]
    assert "15.0" in captured[0]
    assert "85.0" in captured[1]


# --------------------------------------------------------------------------
# AI summary
# --------------------------------------------------------------------------


class _StubLLM(LLMClient):
    """Returns a canned SUMMARY/INSIGHTS body — no network."""

    def __init__(
        self,
        text: str = (
            "SUMMARY:\nA strong general-purpose 7B model.\n\n"
            "INSIGHTS:\n- Apache-2.0 license, commercial-safe.\n"
            "- Runs on a single 16GB GPU at int8.\n"
            "- MMLU-Pro within 5pp of the 70B class.\n"
        ),
    ) -> None:
        super().__init__()
        self.model = "stub"
        self._text = text
        self.calls: list[tuple[str, str]] = []

    async def complete(
        self, system: str, user: str, *, max_tokens: int = 700
    ) -> str:
        self.calls.append((system, user))
        self._last_usage = (200, 90)
        return self._text

    async def health_check(self) -> bool:
        return True


class _AlwaysAcquire:
    async def try_acquire(self) -> bool:
        return True


class _AlwaysBudget:
    async def has_budget(self, **_: Any) -> bool:
        return True

    async def remaining(self) -> float:
        return 99.0

    async def record(self, **_: Any) -> float:
        return 0.0


async def test_model_ai_summary_round_trips_and_parses() -> None:
    enricher = ModelAISummaryEnricher(
        client=_StubLLM(),
        budget=_AlwaysBudget(),  # type: ignore[arg-type]
        rate_budget=_AlwaysAcquire(),  # type: ignore[arg-type]
    )
    out = await enricher.enrich(_make_model())
    assert out.ai_summary is not None and "7B" in out.ai_summary
    assert out.ai_insights is not None and len(out.ai_insights) == 3
    assert "Apache" in out.ai_insights[0]


async def test_model_ai_summary_skips_when_already_present() -> None:
    """Backfills shouldn't burn budget re-summarising completed models."""
    client = _StubLLM()
    enricher = ModelAISummaryEnricher(
        client=client,
        budget=_AlwaysBudget(),  # type: ignore[arg-type]
        rate_budget=_AlwaysAcquire(),  # type: ignore[arg-type]
    )
    model = _make_model(ai_summary="already summarised")
    out = await enricher.enrich(model)
    assert out.ai_summary == "already summarised"
    assert client.calls == []


# --------------------------------------------------------------------------
# License analyzer
# --------------------------------------------------------------------------


async def test_license_analyzer_fills_intelligence_from_profile() -> None:
    enricher = ModelLicenseAnalyzer()
    # LICENSE_PROFILES is case-sensitive; the canonical key is
    # "Apache-2.0" (matches what the HF API returns).
    out = await enricher.enrich(_make_model(license="Apache-2.0"))
    assert out.license_intelligence is not None
    assert out.license_intelligence.commercial_use is True
    assert out.license_intelligence.risk_level in {"low", "medium", "unknown"}


async def test_license_analyzer_respects_existing_intelligence() -> None:
    """A model that already has license_intelligence set (e.g., from the
    OpenRouter adapter's vendor defaults) shouldn't get overwritten."""
    from datacrawlr.models.dataset import LicenseIntelligence

    pre = LicenseIntelligence(
        commercial_use=True, risk_level="low", notes="vendor-supplied"
    )
    enricher = ModelLicenseAnalyzer()
    out = await enricher.enrich(_make_model(license_intelligence=pre))
    assert out.license_intelligence is not None
    assert out.license_intelligence.notes == "vendor-supplied"


# --------------------------------------------------------------------------
# License warner
# --------------------------------------------------------------------------


async def test_license_warner_flags_llama() -> None:
    enricher = ModelLicenseWarner()
    out = await enricher.enrich(_make_model(license="Llama Community License"))
    titles = [w.title for w in (out.warnings or [])]
    assert any("Llama" in t for t in titles)
    levels = [w.level for w in out.warnings]
    assert WarningLevel.WARN.value in levels


async def test_license_warner_flags_gemma() -> None:
    enricher = ModelLicenseWarner()
    out = await enricher.enrich(_make_model(license="Gemma Terms of Use"))
    titles = [w.title for w in (out.warnings or [])]
    assert any("Gemma" in t for t in titles)


async def test_license_warner_flags_non_commercial_as_danger() -> None:
    enricher = ModelLicenseWarner()
    out = await enricher.enrich(_make_model(license="CC-BY-NC-4.0"))
    assert any(
        w.level == WarningLevel.DANGER.value
        for w in (out.warnings or [])
    )


async def test_license_warner_no_warning_for_permissive_apache() -> None:
    enricher = ModelLicenseWarner()
    out = await enricher.enrich(_make_model(license="apache-2.0"))
    assert out.warnings == []


# --------------------------------------------------------------------------
# Quality scorer
# --------------------------------------------------------------------------


async def test_quality_scorer_full_marks_for_complete_model() -> None:
    """A model with every signal lit should hit 100."""
    model = _make_model(
        license="apache-2.0",
        license_type=LicenseType.PERMISSIVE,
        long_description="x" * 600,
        trained_on_dataset_slugs=["hf-c4", "hf-the-pile"],
        pricing=ModelPricing(input_per_million_usd=0.5),
        benchmark_scores=[
            BenchmarkScore(
                benchmark=b,
                score=70.0,
                source=BenchmarkSource.OPEN_LLM_LEADERBOARD,
            )
            for b in (
                BenchmarkName.MMLU_PRO,
                BenchmarkName.GPQA,
                BenchmarkName.IFEVAL,
            )
        ],
    )
    enricher = ModelQualityScorer()
    out = await enricher.enrich(model)
    assert out.metadata_quality_score == 100.0


async def test_quality_scorer_partial_score_falls_in_band() -> None:
    """A barely-populated model lands somewhere in the 25-60 band."""
    enricher = ModelQualityScorer()
    out = await enricher.enrich(_make_model())
    assert 25.0 <= out.metadata_quality_score <= 60.0


async def test_quality_scorer_zero_when_minimal_signal() -> None:
    """A truly stripped-down model (closed weights, no params, no
    pricing, no description, no benchmarks) lands at zero."""
    enricher = ModelQualityScorer()
    minimal = _make_model(
        parameters=None,
        context_window=None,
        organization=None,
        modalities_input=[],
        modalities_output=[],
        model_access=ModelAccessType.CLOSED_WEIGHTS,
    )
    out = await enricher.enrich(minimal)
    assert out.metadata_quality_score == 0.0


async def test_quality_scorer_benchmarks_layer_their_contribution() -> None:
    """1 benchmark adds 20; 3 benchmarks add 30 (20 + 10)."""
    one = _make_model(
        benchmark_scores=[
            BenchmarkScore(
                benchmark=BenchmarkName.MMLU_PRO,
                score=50.0,
                source=BenchmarkSource.OPEN_LLM_LEADERBOARD,
            )
        ]
    )
    three = _make_model(
        benchmark_scores=[
            BenchmarkScore(
                benchmark=b,
                score=50.0,
                source=BenchmarkSource.OPEN_LLM_LEADERBOARD,
            )
            for b in (
                BenchmarkName.MMLU_PRO,
                BenchmarkName.GPQA,
                BenchmarkName.IFEVAL,
            )
        ]
    )
    enricher = ModelQualityScorer()
    out_one = await enricher.enrich(one)
    out_three = await enricher.enrich(three)
    assert out_three.metadata_quality_score - out_one.metadata_quality_score == pytest.approx(
        10.0
    )
