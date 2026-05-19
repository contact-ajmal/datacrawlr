"""Request-count budget tuned for OpenRouter free-tier ceilings.

The existing :class:`~datacrawlr.enrichment.budget.BudgetTracker` caps
*spend in USD per UTC day* — the right shape for paid Anthropic /
OpenAI calls. OpenRouter's free tier doesn't bill in dollars; it
rate-limits in raw request counts (~20/min, ~200/day per account).
This module adds a Redis-backed counter for that second axis.

Both budgets coexist:
    * Paid providers consult :class:`BudgetTracker` (USD).
    * Free-tier providers consult :class:`LLMBudget` (requests).
    * The AISummary enricher gates LLM calls on whichever budget
      applies to the active client.

Implementation detail: each ``try_acquire`` runs ``INCR`` +
``EXPIRE`` in a single Redis pipeline so the per-minute and per-day
counters update atomically. The expirations are slightly longer than
the corresponding wall-clock window so a worker clock skew of a
second or two can't roll the bucket too early.

When Redis is unreachable we *fail open* — better to log a warning
and risk a brief overshoot of the free-tier ceiling than to halt
summary generation. The receiver-side rate limit on OpenRouter is
the hard backstop anyway.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import redis.asyncio as redis

from datacrawlr.settings import get_settings
from datacrawlr.utils.logger import get_logger

log = get_logger(__name__)


_MINUTE_TTL = 70  # seconds — slight buffer over 60s
_DAY_TTL = 90_000  # seconds — slight buffer over 24h
_KEY_PREFIX = "datacrawlr:llm:budget"


@dataclass(frozen=True)
class LLMBudgetStatus:
    """One snapshot of the budget for ``/v1/admin/llm/budget``."""

    per_minute_used: int
    per_minute_limit: int
    per_minute_remaining: int
    per_day_used: int
    per_day_limit: int
    per_day_remaining: int
    minute_resets_at: datetime
    day_resets_at: datetime


class LLMBudget:
    """Tracks LLM request counts against per-minute and per-day budgets.

    The class is constructed with a Redis client + limits — the
    free-tier defaults live in ``Settings``. Tests pass a stub client
    that records keys; production passes a real :class:`redis.Redis`.
    """

    def __init__(
        self,
        redis_client: Any | None = None,
        *,
        per_minute: int | None = None,
        per_day: int | None = None,
    ) -> None:
        settings = get_settings()
        self._redis: Any = redis_client if redis_client is not None else _shared_client()
        self.per_minute = per_minute or settings.llm_per_minute_budget
        self.per_day = per_day or settings.llm_daily_request_budget

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    async def try_acquire(self) -> bool:
        """Atomically check + increment counters.

        Returns ``False`` when either budget would be exceeded.
        Failure-open semantics on Redis outages: returns ``True`` so
        the caller still tries the LLM (the upstream receiver will
        rate-limit if we overshoot).
        """
        if self._redis is None:
            return True
        minute_key, day_key = self._keys()
        try:
            async with self._redis.pipeline() as pipe:
                pipe.incr(minute_key)
                pipe.expire(minute_key, _MINUTE_TTL)
                pipe.incr(day_key)
                pipe.expire(day_key, _DAY_TTL)
                results = await pipe.execute()
        except Exception as exc:
            log.warning("llm_budget_redis_failed", error=str(exc))
            return True
        minute_count = int(results[0])
        day_count = int(results[2])
        if minute_count > self.per_minute:
            log.info(
                "llm_budget_minute_exceeded",
                used=minute_count,
                limit=self.per_minute,
            )
            return False
        if day_count > self.per_day:
            log.info(
                "llm_budget_day_exceeded",
                used=day_count,
                limit=self.per_day,
            )
            return False
        return True

    async def status(self) -> LLMBudgetStatus:
        """Read the current counters without incrementing."""
        minute_key, day_key = self._keys()
        minute_used = await self._safe_get(minute_key)
        day_used = await self._safe_get(day_key)
        now = datetime.now(UTC)
        next_minute = (now + timedelta(minutes=1)).replace(second=0, microsecond=0)
        next_day = (now + timedelta(days=1)).replace(
            hour=0, minute=0, second=0, microsecond=0
        )
        return LLMBudgetStatus(
            per_minute_used=minute_used,
            per_minute_limit=self.per_minute,
            per_minute_remaining=max(0, self.per_minute - minute_used),
            per_day_used=day_used,
            per_day_limit=self.per_day,
            per_day_remaining=max(0, self.per_day - day_used),
            minute_resets_at=next_minute,
            day_resets_at=next_day,
        )

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------

    def _keys(self) -> tuple[str, str]:
        now = datetime.now(UTC)
        return (
            f"{_KEY_PREFIX}:minute:{now.strftime('%Y%m%d%H%M')}",
            f"{_KEY_PREFIX}:day:{now.strftime('%Y%m%d')}",
        )

    async def _safe_get(self, key: str) -> int:
        if self._redis is None:
            return 0
        try:
            raw = await self._redis.get(key)
        except Exception as exc:
            log.warning("llm_budget_get_failed", key=key, error=str(exc))
            return 0
        if raw is None:
            return 0
        try:
            return int(raw)
        except (TypeError, ValueError):
            return 0


# --------------------------------------------------------------------------
# Module-private Redis client
# --------------------------------------------------------------------------


_SHARED: Any | None = None


def _shared_client() -> Any:
    """Process-wide async Redis client. ``None`` on init failure."""
    global _SHARED
    if _SHARED is not None:
        return _SHARED
    settings = get_settings()
    try:
        _SHARED = redis.Redis.from_url(
            str(settings.redis_url),
            decode_responses=True,
            socket_connect_timeout=1.0,
            socket_timeout=1.0,
        )
    except Exception as exc:  # pragma: no cover — malformed URL only
        log.warning("llm_budget_client_init_failed", error=str(exc))
        _SHARED = None
    return _SHARED


__all__ = ["LLMBudget", "LLMBudgetStatus"]
