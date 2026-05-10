"""Zenodo connector — CERN-operated open research data repository.

Zenodo's records API embeds full metadata in each search hit, so the
connector doesn't need a per-record follow-up call. We page by integer
``page`` (1-based) and use ``hits.total`` to compute ``has_more``.

Anonymous rate limit is 60/min and 2000/hour; ``default_rate_limit_rps =
1.0`` keeps us comfortably under both.
"""

from __future__ import annotations

from typing import Any

from datacrawlr.connectors.base import (
    BaseConnector,
    ConnectorContext,
    ConnectorResult,
    RawDataset,
)
from datacrawlr.models.enums import SourcePlatform
from datacrawlr.utils.logger import get_logger

log = get_logger(__name__)


class ZenodoConnector(BaseConnector):
    source_platform = SourcePlatform.ZENODO
    source_name = "Zenodo"
    requires_auth = False
    default_rate_limit_rps = 1.0  # 60/min anonymous limit
    BASE_URL = "https://zenodo.org/api"

    # ------------------------------------------------------------------
    # Public connector contract
    # ------------------------------------------------------------------

    async def fetch_batch(self, ctx: ConnectorContext, batch_size: int = 100) -> ConnectorResult:
        page = int(ctx.cursor or "1")
        url = (
            f"{self.BASE_URL}/records?q=type:dataset&size={batch_size}&page={page}&sort=mostrecent"
        )
        await self.rate_limiter.acquire_for(url)

        response = await self.http.get(url)
        response.raise_for_status()
        body = response.json()

        hits_root = body.get("hits") or {}
        raw_hits = hits_root.get("hits") or []
        total = self._extract_total(hits_root.get("total"))

        datasets = [self._build_raw(hit) for hit in raw_hits if isinstance(hit, dict)]

        consumed = page * batch_size
        has_more = bool(datasets) and consumed < total
        next_cursor = str(page + 1) if has_more else None

        log.info(
            "zenodo_batch",
            page=page,
            count=len(datasets),
            total=total,
            has_more=has_more,
        )
        return ConnectorResult(
            datasets=datasets,
            next_cursor=next_cursor,
            has_more=has_more,
        )

    async def fetch_one(self, source_native_id: str) -> RawDataset | None:
        url = f"{self.BASE_URL}/records/{source_native_id}"
        await self.rate_limiter.acquire_for(url)
        response = await self.http.get(url)
        if response.status_code == 404:
            return None
        response.raise_for_status()
        return self._build_raw(response.json())

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _extract_total(total: Any) -> int:
        """``hits.total`` is either an int (older API) or {"value": n} (newer)."""
        if isinstance(total, int):
            return total
        if isinstance(total, dict):
            value = total.get("value")
            if isinstance(value, int):
                return value
        return 0

    def _build_raw(self, hit: dict[str, Any]) -> RawDataset:
        record_id = str(hit.get("id"))
        links = hit.get("links") or {}
        source_url = (
            links.get("html")
            or links.get("self_html")
            or links.get("self")
            or f"https://zenodo.org/records/{record_id}"
        )
        return RawDataset.model_validate(
            {
                "source_native_id": record_id,
                "source_platform": self.source_platform,
                "payload": hit,
                "source_url": source_url,
            }
        )
