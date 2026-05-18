"""Daily LLM-spend tracker with Redis durability + in-memory fallback.

The :class:`BudgetTracker` is a soft guardrail, not an accounting system:

    * Counts every successful LLM completion in USD using the static
      pricing table below.
    * Stores the running total in a Redis key namespaced by UTC date
      so it auto-rotates at midnight (and survives worker restarts).
    * Falls back to an in-memory counter when no Redis client is wired
      — keeps unit tests fast and works in single-process dev.
    * ``has_budget`` peeks the consumed total *before* the call and
      returns False if the call would push us past the daily cap.

Pricing numbers are rounded conservatives drawn from public docs. The
exact bill comes from the provider; this table only decides when to
stop calling.
"""

from __future__ import annotations

from datetime import UTC, date
from typing import Any, Protocol

from datacrawlr.utils.logger import get_logger

log = get_logger(__name__)


class RedisLike(Protocol):
    """Minimal async-Redis surface BudgetTracker needs.

    Both ``redis.asyncio.Redis`` and the test doubles in this codebase
    satisfy this — no need for a hard dependency on the real client.
    """

    async def incrbyfloat(self, key: str, amount: float) -> Any: ...

    async def expire(self, key: str, seconds: int) -> Any: ...

    async def get(self, key: str) -> Any: ...


# --------------------------------------------------------------------------
# Pricing — USD per *million* tokens. (input, output)
#
# Numbers are intentionally conservative; the guardrail prefers to stop
# slightly early over silently overshooting the cap. Update as providers
# publish new rates.
# --------------------------------------------------------------------------

_DEFAULT_PRICING: tuple[float, float] = (3.0, 15.0)

PRICING_USD_PER_MTOKEN: dict[str, tuple[float, float]] = {
    # Anthropic
    "claude-haiku-4-5-20251001": (1.0, 5.0),
    "claude-haiku-4-5": (1.0, 5.0),
    "claude-sonnet-4-6": (3.0, 15.0),
    "claude-sonnet-4-5": (3.0, 15.0),
    "claude-opus-4-7": (15.0, 75.0),
    "claude-opus-4-6": (15.0, 75.0),
    # OpenAI
    "gpt-4o-mini": (0.15, 0.60),
    "gpt-4o": (2.50, 10.00),
    "gpt-4.1-mini": (0.30, 1.20),
    "gpt-4.1": (5.00, 15.00),
}


def estimate_cost_usd(model: str, input_tokens: int, output_tokens: int) -> float:
    """USD cost for one completion. Unknown models fall back to a
    conservative Sonnet-ish rate so we never undercount silently."""
    rate_in, rate_out = PRICING_USD_PER_MTOKEN.get(model, _DEFAULT_PRICING)
    return (input_tokens / 1_000_000) * rate_in + (output_tokens / 1_000_000) * rate_out


# --------------------------------------------------------------------------


_DAY_TTL_SECONDS = 90_000  # 25 h — covers the post-midnight transition


class BudgetTracker:
    """Tracks LLM USD spend per UTC day."""

    def __init__(
        self,
        daily_limit_usd: float,
        *,
        redis: RedisLike | None = None,
        key_prefix: str = "datacrawlr:llm:budget",
    ) -> None:
        if daily_limit_usd < 0:
            raise ValueError("daily_limit_usd must be >= 0")
        self.daily_limit_usd = daily_limit_usd
        self._redis = redis
        self._prefix = key_prefix
        self._mem_total = 0.0
        self._mem_date: date | None = None

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    async def consumed_today(self) -> float:
        """USD spent on this UTC day."""
        if self._redis is None:
            self._roll_day_if_needed()
            return self._mem_total
        raw = await self._redis.get(self._key())
        if raw is None:
            return 0.0
        try:
            return float(raw)
        except (TypeError, ValueError):
            return 0.0

    async def remaining(self) -> float:
        """USD left for today (clamped at zero)."""
        return max(0.0, self.daily_limit_usd - await self.consumed_today())

    async def has_budget(
        self,
        *,
        model: str,
        est_input_tokens: int,
        est_output_tokens: int,
    ) -> bool:
        """True if a hypothetical call of the given size would fit."""
        est = estimate_cost_usd(model, est_input_tokens, est_output_tokens)
        return est <= await self.remaining()

    async def record(
        self,
        *,
        model: str,
        input_tokens: int,
        output_tokens: int,
    ) -> float:
        """Add a completed call to the day's total. Returns the USD added."""
        cost = estimate_cost_usd(model, input_tokens, output_tokens)
        if cost == 0:
            return 0.0
        if self._redis is None:
            self._roll_day_if_needed()
            self._mem_total += cost
        else:
            try:
                await self._redis.incrbyfloat(self._key(), cost)
                await self._redis.expire(self._key(), _DAY_TTL_SECONDS)
            except Exception as exc:  # pragma: no cover — pure-Redis path
                log.warning("budget_redis_record_failed", error=str(exc))
        # Surface token counts on the Prometheus side so the dashboard
        # can show cumulative usage + cost without re-implementing the
        # pricing table. Imported lazily to avoid a hard dep on the
        # observability layer from the LLM module.
        try:
            from datacrawlr.observability.metrics import llm_tokens_total

            llm_tokens_total.labels(model=model, direction="input").inc(input_tokens)
            llm_tokens_total.labels(model=model, direction="output").inc(output_tokens)
        except Exception:  # pragma: no cover — never fail the budget on metrics
            pass

        log.info(
            "llm_call_costed",
            model=model,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            usd=round(cost, 6),
        )
        return cost

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------

    def _key(self) -> str:
        return f"{self._prefix}:{self._today().isoformat()}"

    @staticmethod
    def _today() -> date:
        from datetime import datetime  # local import to avoid top-level cost

        return datetime.now(UTC).date()

    def _roll_day_if_needed(self) -> None:
        today = self._today()
        if self._mem_date != today:
            self._mem_total = 0.0
            self._mem_date = today


__all__ = [
    "PRICING_USD_PER_MTOKEN",
    "BudgetTracker",
    "RedisLike",
    "estimate_cost_usd",
]
