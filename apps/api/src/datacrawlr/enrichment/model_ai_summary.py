"""LLM-powered AI summary + insights enricher for models.

Same OpenRouter / LLMBudget infrastructure as the dataset-side
:mod:`datacrawlr.enrichment.ai_summary` — we deliberately share the
client + budget singletons so commercial-API spend and free-tier
request counts cap the model lane alongside the dataset lane.

Output fields land on :attr:`Model.ai_summary` and
:attr:`Model.ai_insights`. The parser is shared with the dataset
enricher — both prompts ship the same SUMMARY/INSIGHTS shape.
"""

from __future__ import annotations

from typing import ClassVar

from datacrawlr.enrichment.ai_summary import (
    _default_budget,
    _default_rate_budget,
    parse_response,
)
from datacrawlr.enrichment.budget import BudgetTracker
from datacrawlr.enrichment.llm_client import LLMClient, get_llm
from datacrawlr.enrichment.model_pipeline import ModelEnricher
from datacrawlr.enrichment.rate_budget import LLMBudget
from datacrawlr.models.model_card import Model
from datacrawlr.utils.logger import get_logger

log = get_logger(__name__)


MODEL_SYSTEM_PROMPT = (
    "You are a senior ML engineer reviewing language models. For each "
    "model, write a 3-4 sentence synthesis explaining WHO this model is "
    "good for, WHAT use cases it excels at, and WHAT to watch out for "
    "(cost, license, latency, etc). Then list 3-4 key insights as bullet "
    "points.\n\n"
    "Be concrete and technical. Reference benchmark scores when "
    "available. Avoid marketing language. Call out:\n"
    "- License restrictions for commercial use (especially Llama's "
    "acceptable-use policy, Gemma's terms, etc).\n"
    "- Practical deployment considerations (parameter count vs hardware).\n"
    "- How it compares to similar-tier models when relevant.\n"
    "- Pricing trade-offs for commercial APIs (e.g., 'more expensive than "
    "competitors but stronger on reasoning').\n\n"
    "Format your response EXACTLY as:\n\n"
    "SUMMARY:\n<3-4 sentences>\n\n"
    "INSIGHTS:\n- <insight 1>\n- <insight 2>\n- <insight 3>"
)


MODEL_USER_TEMPLATE = """\
Model: {name}
Organization: {organization}
Parameters: {parameters}
Context window: {context_window}
Access type: {access_type}
License: {license}
Modalities: {modalities}
Top benchmark scores: {top_scores}
Pricing: {pricing}
Tags: {tags}
Description: {description}
"""


_FIELD_CHAR_CAP = 600
_EST_INPUT_TOKENS = 700
_EST_OUTPUT_TOKENS = 400


class ModelAISummaryEnricher(ModelEnricher):
    """Populate ``ai_summary`` + ``ai_insights`` on a Model via the LLM."""

    name: ClassVar[str] = "model_ai_summary"
    priority: ClassVar[int] = 60

    def __init__(
        self,
        *,
        client: LLMClient | None = None,
        budget: BudgetTracker | None = None,
        rate_budget: LLMBudget | None = None,
        max_tokens: int = 700,
    ) -> None:
        self._client = client
        self._budget = budget
        self._rate_budget = rate_budget
        self._max_tokens = max_tokens

    async def enrich(self, model: Model) -> Model:
        if model.ai_summary and model.ai_summary.strip():
            return model

        client = self._client or get_llm()
        budget = self._budget or _default_budget()
        rate_budget = self._rate_budget or _default_rate_budget()

        # Request-count gate — counts the call BEFORE the round-trip
        # so a crash mid-call still consumes its budget slot. Shared
        # singleton across model + dataset summary jobs.
        if not await rate_budget.try_acquire():
            log.warning(
                "model_ai_summary_rate_budget_exhausted",
                slug=model.slug,
                model_name=client.model,
            )
            return model

        if not await budget.has_budget(
            model=client.model,
            est_input_tokens=_EST_INPUT_TOKENS,
            est_output_tokens=_EST_OUTPUT_TOKENS,
        ):
            log.warning(
                "model_ai_summary_budget_exhausted",
                slug=model.slug,
                model_name=client.model,
                remaining=await budget.remaining(),
            )
            return model

        user_prompt = self._render_prompt(model)
        if not user_prompt:
            return model

        try:
            raw = await client.complete(
                MODEL_SYSTEM_PROMPT,
                user_prompt,
                max_tokens=self._max_tokens,
            )
        except Exception as exc:
            log.error(
                "model_ai_summary_call_failed",
                slug=model.slug,
                model_name=client.model,
                error=str(exc),
                error_type=type(exc).__name__,
            )
            return model

        # Bill the budget against the resolved model so OpenRouter's
        # auto-free routing attributes spend to the actual underlying
        # ``:free`` model the request landed on.
        input_tokens, output_tokens = client.last_usage
        if input_tokens or output_tokens:
            await budget.record(
                model=client.resolved_model,
                input_tokens=input_tokens,
                output_tokens=output_tokens,
            )

        summary, insights = parse_response(raw)
        if not summary and not insights:
            log.warning("model_ai_summary_parse_empty", slug=model.slug)
            return model

        log.info(
            "model_summarized",
            slug=model.slug,
            model_name=client.model,
            summary_len=len(summary),
            insight_count=len(insights),
        )
        return model.model_copy(
            update={
                "ai_summary": summary or model.ai_summary,
                "ai_insights": insights or model.ai_insights,
            }
        )

    def _render_prompt(self, model: Model) -> str:
        return MODEL_USER_TEMPLATE.format(
            name=_clip(model.name),
            organization=_clip(model.organization or "unknown"),
            parameters=_format_params(model.parameters),
            context_window=_format_int(model.context_window),
            access_type=_clip(model.model_access),
            license=_clip(model.license or model.license_type or "unknown"),
            modalities=_clip(_format_modalities(model)),
            top_scores=_clip(_format_top_scores(model)),
            pricing=_clip(_format_pricing(model)),
            tags=_clip(", ".join(model.tags[:12]) or "—"),
            description=_clip(model.description or model.long_description or "—"),
        )


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------


def _clip(value: object) -> str:
    text = str(value or "—").strip() or "—"
    if len(text) <= _FIELD_CHAR_CAP:
        return text
    return text[: _FIELD_CHAR_CAP - 1].rstrip() + "…"


def _format_params(value: int | None) -> str:
    if value is None or value <= 0:
        return "unknown"
    if value >= 1_000_000_000:
        return f"{value / 1_000_000_000:.1f}B"
    if value >= 1_000_000:
        return f"{value / 1_000_000:.1f}M"
    return f"{value:,}"


def _format_int(value: int | None) -> str:
    if value is None or value <= 0:
        return "unknown"
    return f"{value:,}"


def _format_modalities(model: Model) -> str:
    ins = ", ".join(str(m) for m in (model.modalities_input or []))
    outs = ", ".join(str(m) for m in (model.modalities_output or []))
    if ins and outs:
        return f"{ins} → {outs}"
    if ins:
        return ins
    if outs:
        return outs
    return "unknown"


def _format_top_scores(model: Model) -> str:
    scores = list(model.benchmark_scores or [])
    if not scores:
        return "none reported"
    scores.sort(key=lambda s: -s.score)
    return ", ".join(f"{s.benchmark}={s.score:.1f}" for s in scores[:4])


def _format_pricing(model: Model) -> str:
    pricing = model.pricing
    if pricing is None:
        return "open-weights / unpriced"
    bits: list[str] = []
    if pricing.input_per_million_usd is not None:
        bits.append(f"${pricing.input_per_million_usd:.2f}/Mtok in")
    if pricing.output_per_million_usd is not None:
        bits.append(f"${pricing.output_per_million_usd:.2f}/Mtok out")
    if model.free_tier_available:
        bits.append("free tier available")
    return ", ".join(bits) or "no pricing reported"


__all__ = [
    "MODEL_SYSTEM_PROMPT",
    "MODEL_USER_TEMPLATE",
    "ModelAISummaryEnricher",
]
