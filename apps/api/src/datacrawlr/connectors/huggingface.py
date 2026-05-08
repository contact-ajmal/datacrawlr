"""HuggingFace Datasets connector.

Pulls dataset metadata from the official `Hub API
<https://huggingface.co/docs/hub/api>`_. Pagination is cursor-based via
the ``Link`` header (``rel="next"``); we store the next URL verbatim in
``ConnectorContext.cursor`` so resumption is trivial.

Auth is optional — adding a HF token only lifts rate limits; the catalog
itself is public.
"""

from __future__ import annotations

import re
from datetime import datetime
from typing import TYPE_CHECKING, Any

import httpx

from datacrawlr.connectors.base import (
    BaseConnector,
    ConnectorContext,
    ConnectorResult,
    RawDataset,
)
from datacrawlr.models.enums import SourcePlatform
from datacrawlr.settings import get_settings
from datacrawlr.utils.logger import get_logger

if TYPE_CHECKING:  # pragma: no cover
    pass

log = get_logger(__name__)

_LINK_NEXT_RE = re.compile(r"<([^>]+)>;\s*rel=\"next\"")


class HuggingFaceConnector(BaseConnector):
    """Connector for the HuggingFace Datasets catalog."""

    source_platform = SourcePlatform.HUGGINGFACE
    source_name = "HuggingFace Datasets"
    requires_auth = False
    default_rate_limit_rps = 5.0  # HF is generous for read traffic.
    BASE_URL = "https://huggingface.co/api"

    # ------------------------------------------------------------------
    # Public connector contract
    # ------------------------------------------------------------------

    async def fetch_batch(self, ctx: ConnectorContext, batch_size: int = 100) -> ConnectorResult:
        """Fetch one page of datasets, sorted by ``lastModified`` desc.

        First call uses the configured base URL; subsequent calls use the
        ``Link: rel="next"`` URL stored in ``ctx.cursor``. Stops early if
        ``ctx.last_run_at`` is set and we've walked past it (incremental
        refresh).
        """
        url = ctx.cursor or self._initial_url(batch_size)
        await self.rate_limiter.acquire_for(url)

        response = await self.http.get(url, headers=self._auth_headers())
        response.raise_for_status()
        items: list[dict[str, Any]] = response.json()

        # Honor incremental refresh: items are sorted lastModified desc, so
        # the first one whose timestamp is older than ``ctx.last_run_at``
        # marks the boundary — drop it and everything after.
        truncated = False
        if ctx.last_run_at is not None:
            truncated_items: list[dict[str, Any]] = []
            for item in items:
                ts = _parse_iso(item.get("lastModified"))
                if ts is not None and ts < ctx.last_run_at:
                    truncated = True
                    break
                truncated_items.append(item)
            items = truncated_items

        datasets = [self._build_raw(item) for item in items]
        next_cursor = self._next_link(response.headers)
        # If we truncated mid-page, don't advance — the run is incrementally
        # done.
        has_more = bool(next_cursor) and not truncated
        if truncated:
            next_cursor = None

        log.info(
            "huggingface_batch",
            url=url,
            count=len(datasets),
            truncated=truncated,
            has_more=has_more,
        )
        return ConnectorResult(
            datasets=datasets,
            next_cursor=next_cursor,
            has_more=has_more,
        )

    async def fetch_one(self, source_native_id: str) -> RawDataset | None:
        """GET the full /api/datasets/{repo_id} payload, or ``None`` on 404."""
        url = f"{self.BASE_URL}/datasets/{source_native_id}"
        await self.rate_limiter.acquire_for(url)
        try:
            response = await self.http.get(url, headers=self._auth_headers())
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code == 404:
                return None
            raise
        if response.status_code == 404:
            return None
        response.raise_for_status()
        return self._build_raw(response.json())

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _initial_url(self, batch_size: int) -> str:
        return (
            f"{self.BASE_URL}/datasets?full=true&limit={batch_size}&direction=-1&sort=lastModified"
        )

    def _auth_headers(self) -> dict[str, str]:
        settings = get_settings()
        if not settings.huggingface_token:
            return {}
        return {"Authorization": f"Bearer {settings.huggingface_token}"}

    @staticmethod
    def _next_link(headers: httpx.Headers) -> str | None:
        link = headers.get("link")
        if not link:
            return None
        match = _LINK_NEXT_RE.search(link)
        return match.group(1) if match else None

    def _build_raw(self, item: dict[str, Any]) -> RawDataset:
        return RawDataset.model_validate(
            {
                "source_native_id": item["id"],
                "source_platform": self.source_platform,
                "payload": item,
                "source_url": f"https://huggingface.co/datasets/{item['id']}",
            }
        )


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------


def _parse_iso(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        # HF returns "2024-09-21T11:47:32.000Z" — fromisoformat needs +00:00.
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
