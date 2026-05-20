"""OpenRouter Models connector — commercial pricing source of truth.

OpenRouter aggregates models from OpenAI, Anthropic, Google, Mistral,
Meta, DeepSeek, Qwen, and others into one OpenAI-compatible API and
publishes normalized pricing alongside each. We never call completions
through them; we just consume the catalog endpoint for the pricing
metadata.

The list endpoint is small (~200-300 entries) and unpaginated — a
single GET returns the entire catalog. We treat each run as a full
replace and have no need for a cursor.
"""

from __future__ import annotations

from typing import Any

import httpx

from datacrawlr.connectors.base import (
    BaseConnector,
    ConnectorContext,
    ConnectorResult,
    RawModel,
)
from datacrawlr.models.enums import ModelSourcePlatform, SourceKind
from datacrawlr.utils.logger import get_logger

log = get_logger(__name__)


class OpenRouterModelsConnector(BaseConnector):
    """Connector for the OpenRouter Models catalog."""

    source_platform = ModelSourcePlatform.OPENROUTER
    source_name = "OpenRouter Models"
    kind = SourceKind.MODELS.value
    requires_auth = False
    default_rate_limit_rps = 2.0
    BASE_URL = "https://openrouter.ai/api/v1"

    # ------------------------------------------------------------------
    # Public connector contract
    # ------------------------------------------------------------------

    async def fetch_batch(
        self, ctx: ConnectorContext, batch_size: int = 100
    ) -> ConnectorResult:
        """One call → whole catalog → ``has_more=False``.

        ``batch_size`` is honoured as a *ceiling*; OpenRouter doesn't
        support it as a query param. The catalog is small enough that
        we return the whole list and let the upstream task fan out
        normalize per entry.
        """
        url = f"{self.BASE_URL}/models"
        await self.rate_limiter.acquire_for(url)
        response = await self.http.get(url)
        response.raise_for_status()
        payload = response.json()
        items = payload.get("data") if isinstance(payload, dict) else payload
        if not isinstance(items, list):
            log.warning(
                "openrouter_models_unexpected_shape", url=url, keys=list(
                    (payload or {}).keys() if isinstance(payload, dict) else []
                )
            )
            return ConnectorResult(models=[], next_cursor=None, has_more=False)

        models: list[RawModel] = []
        for item in items:
            try:
                models.append(self._build_raw(item))
            except (KeyError, ValueError) as exc:
                log.warning(
                    "openrouter_skip_malformed_entry",
                    id=item.get("id") if isinstance(item, dict) else None,
                    error=str(exc),
                )

        log.info(
            "openrouter_models_batch",
            url=url,
            fetched=len(items),
            emitted=len(models),
        )
        return ConnectorResult(models=models, next_cursor=None, has_more=False)

    async def fetch_one(self, source_native_id: str) -> RawModel | None:
        """Filter the catalog response to one model.

        OpenRouter doesn't expose a ``/models/{id}`` endpoint — the
        catalog is the only read path — so a single-row refresh hits
        the same URL and filters client-side.
        """
        url = f"{self.BASE_URL}/models"
        await self.rate_limiter.acquire_for(url)
        try:
            response = await self.http.get(url)
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code == 404:
                return None
            raise
        response.raise_for_status()
        payload = response.json()
        items = payload.get("data") if isinstance(payload, dict) else payload
        for item in items or []:
            if isinstance(item, dict) and item.get("id") == source_native_id:
                return self._build_raw(item)
        return None

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _build_raw(self, item: dict[str, Any]) -> RawModel:
        item_id = item.get("id")
        if not item_id:
            raise KeyError("openrouter model entry missing id")
        return RawModel.model_validate(
            {
                "source_native_id": item_id,
                "source_platform": self.source_platform,
                "payload": item,
                "source_url": f"https://openrouter.ai/{item_id}",
            }
        )


__all__ = ["OpenRouterModelsConnector"]
