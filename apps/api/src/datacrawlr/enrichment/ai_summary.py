"""LLM-powered AI summary + insights enricher.

Generates two human-readable fields on a Dataset:

    ai_summary      one-paragraph natural-language overview
    ai_insights     up to ~5 short bullet points highlighting strengths,
                    caveats, or notable structural facts

The enricher is best-effort:

    * Honors :class:`BudgetTracker` — once the daily USD cap is hit it
      logs and returns the dataset untouched.
    * Skips datasets that already have ``ai_summary`` set so backfills
      are cheap.
    * Catches every provider exception so an upstream outage cannot
      poison the rest of the enrichment chain.
"""

from __future__ import annotations

import re
from typing import ClassVar

from datacrawlr.enrichment.budget import BudgetTracker
from datacrawlr.enrichment.llm_client import LLMClient, get_llm
from datacrawlr.enrichment.pipeline import Enricher
from datacrawlr.enrichment.rate_budget import LLMBudget
from datacrawlr.models.dataset import Dataset
from datacrawlr.settings import get_settings
from datacrawlr.utils.logger import get_logger

log = get_logger(__name__)


SYSTEM_PROMPT = (
    "You are an expert data scientist writing concise, factual overviews of "
    "datasets for other practitioners. Be specific. Avoid marketing language. "
    "If a piece of information is missing, do not invent it. Always respond "
    "in the exact two-section format the user specifies."
)


USER_PROMPT_TEMPLATE = """\
Write a short profile of the dataset below. Use **exactly** this format:

SUMMARY:
<one paragraph, 2-4 sentences, covering what the dataset contains,
who would use it, and any standout traits>

INSIGHTS:
- <short bullet>
- <short bullet>
- <short bullet>
(3-5 bullets total; each <= 20 words; no trailing period needed)

Dataset:
- Name: {name}
- Source: {source}
- Description: {description}
- Modality: {modality}
- ML tasks: {ml_task}
- Domain: {domain}
- Languages: {language}
- License: {license}
- Size: {size}
- Records: {records}
- Tags: {tags}
"""


#: Char cap on each input field so a single mis-encoded record can't blow
#: up the prompt or the bill. Tuned around bge-small's window for parity
#: with the embedding stage.
_FIELD_CHAR_CAP = 600

#: Conservative pre-call estimate. Used purely to decide whether the
#: budget allows the call; actual recorded cost comes from the provider.
_EST_INPUT_TOKENS = 600
_EST_OUTPUT_TOKENS = 400

#: Max number of insights kept per dataset; trims runaway responses.
_MAX_INSIGHTS = 5


class AISummaryEnricher(Enricher):
    """Populate ``ai_summary`` and ``ai_insights`` via an LLM."""

    name: ClassVar[str] = "ai_summary_enricher"
    priority: ClassVar[int] = 60

    def __init__(
        self,
        *,
        client: LLMClient | None = None,
        budget: BudgetTracker | None = None,
        rate_budget: LLMBudget | None = None,
        max_tokens: int = 600,
    ) -> None:
        self._client = client
        self._budget = budget
        self._rate_budget = rate_budget
        self._max_tokens = max_tokens

    # ------------------------------------------------------------------
    # Enricher API
    # ------------------------------------------------------------------

    async def enrich(self, dataset: Dataset) -> Dataset:
        # 1. Skip if we already have a summary — backfills shouldn't burn
        #    the budget re-summarizing finished work.
        if dataset.ai_summary and dataset.ai_summary.strip():
            return dataset

        client = self._client or get_llm()
        budget = self._budget or _default_budget()
        rate_budget = self._rate_budget or _default_rate_budget()

        # 2a. Request-count gate (free-tier / shared with paid).
        # The atomic INCR happens inside ``try_acquire`` so even when
        # this check passes, the counter has *already* been bumped —
        # we deliberately count the call before the LLM round-trip
        # so a crash mid-call still consumes its budget slot.
        if not await rate_budget.try_acquire():
            log.warning(
                "ai_summary_rate_budget_exhausted",
                slug=dataset.slug,
                model=client.model,
            )
            return dataset

        # 2b. USD-spend gate for paid providers. Free-tier OpenRouter
        # / NoOp consumers fall through cheaply (the pricing table
        # returns zero for unknown models the operator passed through).
        if not await budget.has_budget(
            model=client.model,
            est_input_tokens=_EST_INPUT_TOKENS,
            est_output_tokens=_EST_OUTPUT_TOKENS,
        ):
            log.warning(
                "ai_summary_budget_exhausted",
                slug=dataset.slug,
                model=client.model,
                remaining=await budget.remaining(),
            )
            return dataset

        user_prompt = self._render_prompt(dataset)
        if not user_prompt:
            return dataset

        # 3. Call the model. Provider outages are non-fatal.
        try:
            raw = await client.complete(
                SYSTEM_PROMPT,
                user_prompt,
                max_tokens=self._max_tokens,
            )
        except Exception as exc:
            log.error(
                "ai_summary_call_failed",
                slug=dataset.slug,
                model=client.model,
                error=str(exc),
                error_type=type(exc).__name__,
            )
            return dataset

        # 4. Bill the budget with the real token counts from the provider.
        # ``resolved_model`` mirrors ``client.model`` for most clients
        # but resolves the OpenRouter auto-free sentinel to the concrete
        # ``:free`` model OpenRouter actually routed to — keeps token
        # telemetry aligned with the pricing table.
        input_tokens, output_tokens = client.last_usage
        if input_tokens or output_tokens:
            await budget.record(
                model=client.resolved_model,
                input_tokens=input_tokens,
                output_tokens=output_tokens,
            )

        # 5. Parse + persist.
        summary, insights = parse_response(raw)
        if not summary and not insights:
            log.warning("ai_summary_parse_empty", slug=dataset.slug)
            return dataset

        log.info(
            "dataset_summarized",
            slug=dataset.slug,
            model=client.model,
            summary_len=len(summary),
            insight_count=len(insights),
        )
        return dataset.model_copy(
            update={
                "ai_summary": summary or dataset.ai_summary,
                "ai_insights": insights or dataset.ai_insights,
            }
        )

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------

    def _render_prompt(self, dataset: Dataset) -> str:
        def first(value: object) -> str:
            return _clip(_format(value))

        return USER_PROMPT_TEMPLATE.format(
            name=first(dataset.name),
            source=first(dataset.source_platform),
            description=first(dataset.description or dataset.long_description),
            modality=first(dataset.modality),
            ml_task=first(dataset.ml_task),
            domain=first(dataset.domain),
            language=first(dataset.language),
            license=first(dataset.license),
            size=first(dataset.size_bytes),
            records=first(dataset.num_rows),
            tags=first(dataset.tags),
        )


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------


def _format(value: object) -> str:
    if value is None:
        return "unknown"
    if isinstance(value, list | tuple | set):
        rendered = ", ".join(str(v) for v in value if v not in (None, ""))
        return rendered or "unknown"
    text = str(value).strip()
    return text or "unknown"


def _clip(value: str) -> str:
    if len(value) <= _FIELD_CHAR_CAP:
        return value
    return value[: _FIELD_CHAR_CAP - 1].rstrip() + "…"


def parse_response(text: str) -> tuple[str, list[str]]:
    """Split a model response into (summary, insights).

    Tolerant of the common malformed shapes:
        * Missing ``SUMMARY:`` / ``INSIGHTS:`` headers
        * Markdown bullets (``- ``, ``* ``, ``• ``)
        * Numbered lists (``1.``, ``1)``)
        * Trailing whitespace / blank lines
    """
    text = (text or "").strip()
    if not text:
        return "", []

    parts = re.split(r"insights\s*:", text, maxsplit=1, flags=re.IGNORECASE)
    if len(parts) == 2:
        summary_part, insights_part = parts
    else:
        summary_part, insights_part = text, ""

    summary = re.sub(
        r"^\s*summary\s*:\s*", "", summary_part, flags=re.IGNORECASE
    ).strip()

    insights: list[str] = []
    for raw_line in insights_part.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        # Strip exactly one bullet/numbered marker so digits inside the
        # text (e.g. "- 50k labeled rows") aren't swallowed.
        cleaned = re.sub(
            r"^(?:[-*•–]|\d+[.)])\s*",  # noqa: RUF001 — en-dash bullet is intentional
            "",
            line,
            count=1,
        ).strip()
        if cleaned:
            insights.append(cleaned)
    return summary, insights[:_MAX_INSIGHTS]


def _default_budget() -> BudgetTracker:
    """One process-wide USD tracker so calls inside the same worker share state."""
    global _BUDGET_SINGLETON
    if _BUDGET_SINGLETON is None:
        settings = get_settings()
        _BUDGET_SINGLETON = BudgetTracker(daily_limit_usd=settings.llm_daily_budget_usd)
    return _BUDGET_SINGLETON


def _default_rate_budget() -> LLMBudget:
    """Process-wide :class:`LLMBudget`. Counts requests, not dollars."""
    global _RATE_BUDGET_SINGLETON
    if _RATE_BUDGET_SINGLETON is None:
        _RATE_BUDGET_SINGLETON = LLMBudget()
    return _RATE_BUDGET_SINGLETON


_BUDGET_SINGLETON: BudgetTracker | None = None
_RATE_BUDGET_SINGLETON: LLMBudget | None = None


__all__ = [
    "SYSTEM_PROMPT",
    "USER_PROMPT_TEMPLATE",
    "AISummaryEnricher",
    "parse_response",
]
