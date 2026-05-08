"""OpenML connector — tabular ML benchmarks with rich schema metadata.

OpenML's REST API splits a dataset across three endpoints:

    /data/list         — page of summaries (id, name, format, status, ...)
    /data/{did}        — full ``data_set_description``
    /data/features/{did} — column-level schema (``data_features.feature[*]``)

We page through the list with ``offset/limit``, then fan out to fetch the
full description + features per id concurrently. The per-host rate
limiter still serializes calls in production; ``asyncio.gather`` is here
mostly so test transports respond in parallel.
"""

from __future__ import annotations

import asyncio
from typing import Any, cast

import httpx

from datacrawlr.connectors.base import (
    BaseConnector,
    ConnectorContext,
    ConnectorResult,
    RawDataset,
)
from datacrawlr.models.enums import SourcePlatform
from datacrawlr.utils.logger import get_logger

log = get_logger(__name__)


class OpenMLConnector(BaseConnector):
    """OpenML datasets connector."""

    source_platform = SourcePlatform.OPENML
    source_name = "OpenML"
    requires_auth = False
    default_rate_limit_rps = 2.0
    BASE_URL = "https://www.openml.org/api/v1/json"

    # ------------------------------------------------------------------
    # Public connector contract
    # ------------------------------------------------------------------

    async def fetch_batch(self, ctx: ConnectorContext, batch_size: int = 100) -> ConnectorResult:
        """Fetch one page of summaries, then full description + features per row.

        OpenML's ``/data/list`` ignores ``limit``/``offset`` and always
        returns the full active catalog (~6K rows, ~4MB), so we honor the
        caller's ``batch_size`` by slicing client-side. The cursor still
        advances by ``batch_size`` so consecutive batches walk the catalog
        without redoing earlier work.
        """
        offset = int(ctx.cursor or "0")
        list_url = f"{self.BASE_URL}/data/list?status=active&limit={batch_size}&offset={offset}"
        await self.rate_limiter.acquire_for(list_url)
        list_response = await self.http.get(list_url)
        list_response.raise_for_status()

        full_summaries = self._extract_summaries(list_response.json())
        if not full_summaries:
            return ConnectorResult(datasets=[], next_cursor=None, has_more=False)

        summaries = full_summaries[offset : offset + batch_size]
        if not summaries:
            return ConnectorResult(datasets=[], next_cursor=None, has_more=False)

        # Fetch full payload + features concurrently. The rate limiter
        # serializes through its per-host bucket so this stays polite in
        # production; in tests it lets the mock transport respond fast.
        full_payloads = await asyncio.gather(
            *[self._fetch_full(str(s["did"])) for s in summaries],
            return_exceptions=True,
        )

        datasets: list[RawDataset] = []
        errors: list[str] = []
        for summary, payload in zip(summaries, full_payloads, strict=False):
            if isinstance(payload, BaseException):
                errors.append(f"did={summary.get('did')}: {payload!s}")
                continue
            if payload is None:
                errors.append(f"did={summary.get('did')}: missing")
                continue
            datasets.append(self._build_raw(payload))

        # has_more is true if there are more rows past this slice; OpenML's
        # ignored-limit behaviour means we know the total catalog size up
        # front and can compute exactly.
        has_more = (offset + len(summaries)) < len(full_summaries)
        next_cursor = str(offset + len(summaries)) if has_more else None

        log.info(
            "openml_batch",
            offset=offset,
            count=len(datasets),
            errors=len(errors),
            has_more=has_more,
        )
        return ConnectorResult(
            datasets=datasets,
            next_cursor=next_cursor,
            has_more=has_more,
            errors=errors,
        )

    async def fetch_one(self, source_native_id: str) -> RawDataset | None:
        payload = await self._fetch_full(source_native_id)
        return self._build_raw(payload) if payload else None

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    async def _fetch_full(self, did: str) -> dict[str, Any] | None:
        """Combine ``/data/{did}`` + ``/data/features/{did}`` into one payload."""
        desc_url = f"{self.BASE_URL}/data/{did}"
        feat_url = f"{self.BASE_URL}/data/features/{did}"

        await self.rate_limiter.acquire_for(desc_url)
        try:
            desc_resp = await self.http.get(desc_url)
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code == 404:
                return None
            raise
        if desc_resp.status_code == 404:
            return None
        desc_resp.raise_for_status()

        await self.rate_limiter.acquire_for(feat_url)
        try:
            feat_resp = await self.http.get(feat_url)
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code == 404:
                feat_resp = None
            else:
                raise

        description = desc_resp.json().get("data_set_description") or {}
        features = self._extract_features(feat_resp.json() if feat_resp is not None else {})
        return {
            "did": str(description.get("id") or did),
            "data_set_description": description,
            "features": features,
        }

    @staticmethod
    def _extract_summaries(body: dict[str, Any]) -> list[dict[str, Any]]:
        """Pull the ``data.dataset`` array out of a ``/data/list`` response."""
        data = body.get("data") or {}
        rows = data.get("dataset")
        if rows is None:
            return []
        if isinstance(rows, dict):
            return [cast("dict[str, Any]", rows)]
        return [r for r in rows if isinstance(r, dict)]

    @staticmethod
    def _extract_features(body: dict[str, Any]) -> list[dict[str, Any]]:
        """Pull the ``data_features.feature`` array out of a features response."""
        feats = (body.get("data_features") or {}).get("feature")
        if feats is None:
            return []
        if isinstance(feats, dict):
            return [cast("dict[str, Any]", feats)]
        return [f for f in feats if isinstance(f, dict)]

    def _build_raw(self, payload: dict[str, Any]) -> RawDataset:
        did = str(payload.get("did"))
        return RawDataset.model_validate(
            {
                "source_native_id": did,
                "source_platform": self.source_platform,
                "payload": payload,
                "source_url": f"https://www.openml.org/d/{did}",
            }
        )
