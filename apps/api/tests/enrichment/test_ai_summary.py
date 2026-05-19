"""Tests for the LLM-backed AI summary enricher.

Coverage targets:

    * NoOpClient round-trip — enricher writes a summary + bullets without
      any network access (the default LLM_PROVIDER=none path).
    * Parser robustness — malformed LLM responses still produce
      well-formed (summary, insights) tuples.
    * Budget gating — once the daily cap is exhausted the enricher
      records no LLM call and leaves the dataset untouched.
    * Pre-existing summary — re-running the enricher on a dataset that
      already has ai_summary set is a no-op (no LLM call).
"""

from __future__ import annotations

from typing import Any

from datacrawlr.enrichment.ai_summary import (
    AISummaryEnricher,
    parse_response,
)
from datacrawlr.enrichment.budget import BudgetTracker, estimate_cost_usd
from datacrawlr.enrichment.llm_client import LLMClient, NoOpClient

from .conftest import make_dataset

# --------------------------------------------------------------------------
# Test doubles
# --------------------------------------------------------------------------


class _StubClient(LLMClient):
    """Records the last prompt + returns a canned response.

    Tests can also inject a callable to vary the response by call count.
    """

    def __init__(
        self,
        response: str | list[str] = "SUMMARY:\nA fine dataset.\n\nINSIGHTS:\n- One\n- Two\n",
        *,
        usage: tuple[int, int] = (100, 50),
        model: str = "stub-model",
    ) -> None:
        super().__init__()
        self.model = model
        self._responses = [response] if isinstance(response, str) else list(response)
        self._usage = usage
        self.calls: list[tuple[str, str]] = []

    async def complete(
        self,
        system: str,
        user: str,
        *,
        max_tokens: int = 500,
    ) -> str:
        self.calls.append((system, user))
        text = self._responses[min(len(self.calls) - 1, len(self._responses) - 1)]
        self._last_usage = self._usage
        return text

    async def health_check(self) -> bool:
        # Stub always reports healthy; tests that care about the
        # unhealthy branch construct a separate subclass.
        return True


# --------------------------------------------------------------------------
# parse_response
# --------------------------------------------------------------------------


class TestParseResponse:
    def test_canonical_format(self) -> None:
        summary, insights = parse_response(
            "SUMMARY:\nA classification benchmark.\n\n"
            "INSIGHTS:\n- High quality labels\n- Small for its domain\n- MIT licensed\n"
        )
        assert summary == "A classification benchmark."
        assert insights == ["High quality labels", "Small for its domain", "MIT licensed"]

    def test_missing_headers(self) -> None:
        # No "SUMMARY:" or "INSIGHTS:" — everything becomes the summary.
        summary, insights = parse_response("Just a free-form paragraph about the data.")
        assert summary == "Just a free-form paragraph about the data."
        assert insights == []

    def test_mixed_bullet_styles(self) -> None:
        body = (
            "SUMMARY:\nx\n\nINSIGHTS:\n"
            "* star bullet\n"
            "• dot bullet\n"
            "1. numbered\n"
            "2) numbered alt\n"
            "– en-dash\n"  # noqa: RUF001 — en-dash bullet is intentional
        )
        _, insights = parse_response(body)
        assert insights == [
            "star bullet",
            "dot bullet",
            "numbered",
            "numbered alt",
            "en-dash",
        ]

    def test_lowercase_headers(self) -> None:
        summary, insights = parse_response("summary:\nlower\n\ninsights:\n- a")
        assert summary == "lower"
        assert insights == ["a"]

    def test_empty_string(self) -> None:
        assert parse_response("") == ("", [])
        assert parse_response("   \n\t\n") == ("", [])

    def test_caps_insight_count(self) -> None:
        # parser should keep at most 5 insights
        body = "SUMMARY:\nx\n\nINSIGHTS:\n" + "\n".join(f"- bullet {i}" for i in range(20))
        _, insights = parse_response(body)
        assert len(insights) == 5

    def test_drops_blank_bullets(self) -> None:
        _, insights = parse_response("SUMMARY:\nx\n\nINSIGHTS:\n- one\n\n-\n- two\n")
        assert insights == ["one", "two"]


# --------------------------------------------------------------------------
# AISummaryEnricher with NoOpClient
# --------------------------------------------------------------------------


async def test_noop_client_round_trip() -> None:
    """Default config (LLM_PROVIDER=none) populates both fields deterministically."""
    enricher = AISummaryEnricher(
        client=NoOpClient(model="noop"),
        budget=BudgetTracker(daily_limit_usd=1.00),
    )
    dataset = make_dataset()
    enriched = await enricher.enrich(dataset)

    assert enriched.ai_summary is not None
    assert "placeholder summary" in (enriched.ai_summary or "").lower()
    assert enriched.ai_insights is not None
    assert len(enriched.ai_insights) >= 1
    # Determinism: same input → same output.
    again = await enricher.enrich(make_dataset())
    assert again.ai_summary == enriched.ai_summary


async def test_skips_when_summary_already_set() -> None:
    client = _StubClient()
    enricher = AISummaryEnricher(
        client=client,
        budget=BudgetTracker(daily_limit_usd=1.00),
    )
    dataset = make_dataset(ai_summary="Already summarized.")
    enriched = await enricher.enrich(dataset)

    assert enriched.ai_summary == "Already summarized."
    assert client.calls == []  # no LLM call burned


async def test_writes_parsed_fields_from_stub() -> None:
    client = _StubClient(
        response=(
            "SUMMARY:\nA strong baseline for text classification.\n\n"
            "INSIGHTS:\n- 50k labeled rows\n- MIT licensed\n- Updated quarterly\n"
        ),
    )
    enricher = AISummaryEnricher(
        client=client,
        budget=BudgetTracker(daily_limit_usd=1.00),
    )
    enriched = await enricher.enrich(make_dataset())

    assert enriched.ai_summary == "A strong baseline for text classification."
    assert enriched.ai_insights == ["50k labeled rows", "MIT licensed", "Updated quarterly"]
    assert len(client.calls) == 1


# --------------------------------------------------------------------------
# Budget gating
# --------------------------------------------------------------------------


async def test_budget_exhausted_skips_call() -> None:
    """When the daily cap is already spent, the enricher must not call the LLM."""
    client = _StubClient()
    budget = BudgetTracker(daily_limit_usd=1.00)
    # Pre-spend the entire budget.
    await budget.record(model=client.model, input_tokens=10_000_000, output_tokens=10_000_000)
    assert (await budget.remaining()) == 0.0

    enricher = AISummaryEnricher(client=client, budget=budget)
    dataset = make_dataset()
    enriched = await enricher.enrich(dataset)

    assert client.calls == []
    assert enriched.ai_summary is None
    assert enriched.ai_insights is None


async def test_budget_records_call_cost() -> None:
    client = _StubClient(usage=(1000, 500), model="claude-haiku-4-5-20251001")
    budget = BudgetTracker(daily_limit_usd=10.00)
    enricher = AISummaryEnricher(client=client, budget=budget)

    await enricher.enrich(make_dataset())
    expected = estimate_cost_usd("claude-haiku-4-5-20251001", 1000, 500)
    assert abs(await budget.consumed_today() - expected) < 1e-9


async def test_provider_exception_is_swallowed() -> None:
    """If the provider raises, the enricher logs and returns the dataset untouched."""

    class _BrokenClient(_StubClient):
        async def complete(self, system: str, user: str, *, max_tokens: int = 500) -> str:
            self.calls.append((system, user))
            raise RuntimeError("provider 503")

    client = _BrokenClient()
    budget = BudgetTracker(daily_limit_usd=1.00)
    enricher = AISummaryEnricher(client=client, budget=budget)

    enriched = await enricher.enrich(make_dataset())
    assert enriched.ai_summary is None
    assert client.calls == [client.calls[-1]]  # exactly one attempt


# --------------------------------------------------------------------------
# BudgetTracker — in-memory path
# --------------------------------------------------------------------------


async def test_budget_in_memory_accounts_each_call() -> None:
    budget = BudgetTracker(daily_limit_usd=10.00)
    assert (await budget.consumed_today()) == 0.0
    await budget.record(model="gpt-4o-mini", input_tokens=1_000, output_tokens=500)
    after_one = await budget.consumed_today()
    assert after_one > 0
    await budget.record(model="gpt-4o-mini", input_tokens=2_000, output_tokens=1_000)
    assert (await budget.consumed_today()) > after_one


async def test_budget_has_budget_respects_remaining() -> None:
    budget = BudgetTracker(daily_limit_usd=0.001)  # ~1 mil-dollar
    # gpt-4o-mini: $0.15/Mtok in, $0.60/Mtok out — a 1k/500 call costs
    # ~$0.00045 which is < $0.001, so allowed.
    assert await budget.has_budget(
        model="gpt-4o-mini", est_input_tokens=1_000, est_output_tokens=500
    )
    # ...but a 100k/50k call would blow past the cap.
    assert not await budget.has_budget(
        model="gpt-4o-mini", est_input_tokens=100_000, est_output_tokens=50_000
    )


# --------------------------------------------------------------------------
# Prompt rendering — defensive against missing optional fields
# --------------------------------------------------------------------------


async def test_prompt_handles_missing_optional_fields() -> None:
    """Datasets with sparse metadata still render a prompt without raising."""
    client = _StubClient()
    enricher = AISummaryEnricher(
        client=client,
        budget=BudgetTracker(daily_limit_usd=1.00),
    )

    dataset = make_dataset(
        description="",
        tags=[],
        ml_task=[],
        domain=[],
        language=[],
        license=None,
        size_bytes=None,
        num_rows=None,
    )
    await enricher.enrich(dataset)

    assert len(client.calls) == 1
    _, user_prompt = client.calls[0]
    # "unknown" is the placeholder _format() inserts for None/empty values.
    assert "unknown" in user_prompt


__all__: list[Any] = []
