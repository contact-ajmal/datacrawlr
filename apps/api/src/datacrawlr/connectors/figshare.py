"""Figshare connector.

API: https://docs.figshare.com/

Figshare's list endpoint (``/v2/articles?item_type=3``) returns thin
records: id, title, doi, published_date, and a couple of URLs — not
enough to build a useful canonical Dataset. The detail endpoint
(``/v2/articles/{id}``) adds authors, license, tags, categories, files,
size, and description. The connector therefore lists *and* hydrates,
one detail call per list hit. Costs an extra HTTP round-trip per
dataset but the rate limiter throttles us anyway and there's no
batch-detail alternative.

Pagination: 1-based ``page`` + fixed ``page_size``. Cursor = next page
number. ``has_more`` is inferred from the list length — Figshare's list
endpoint has no total count.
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


class FigshareConnector(BaseConnector):
    source_platform = SourcePlatform.FIGSHARE
    source_name = "Figshare"
    requires_auth = False
    default_rate_limit_rps = 2.0
    BASE_URL = "https://api.figshare.com/v2"

    # Figshare allows up to 1000 per page but the list payload is large
    # enough that 100 is the sweet spot for memory.
    _MAX_PAGE_SIZE = 100

    # ``item_type=3`` is Figshare's "dataset" category — without it the
    # list also returns figures, presentations, posters, etc.
    _ITEM_TYPE = 3

    async def fetch_batch(
        self, ctx: ConnectorContext, batch_size: int = 100
    ) -> ConnectorResult:
        page = int(ctx.cursor or "1")
        page_size = min(batch_size, self._MAX_PAGE_SIZE)
        list_url = (
            f"{self.BASE_URL}/articles"
            f"?item_type={self._ITEM_TYPE}&page={page}&page_size={page_size}"
        )
        await self.rate_limiter.acquire_for(list_url)
        response = await self.http.get(list_url)
        response.raise_for_status()
        body = response.json()
        if not isinstance(body, list):
            log.warning(
                "figshare_unexpected_list_shape",
                page=page,
                type=type(body).__name__,
            )
            return ConnectorResult(datasets=[], next_cursor=None, has_more=False)

        kept: list[RawDataset] = []
        skipped = 0
        for stub in body:
            if not isinstance(stub, dict):
                skipped += 1
                continue
            article_id = stub.get("id")
            if not isinstance(article_id, int | str):
                skipped += 1
                continue
            detail = await self._fetch_detail(str(article_id))
            if detail is None:
                skipped += 1
                continue
            kept.append(self._build_raw(detail))

        has_more = len(body) >= page_size
        next_cursor = str(page + 1) if has_more else None

        log.info(
            "figshare_batch",
            page=page,
            received=len(body),
            kept=len(kept),
            skipped=skipped,
            has_more=has_more,
        )
        return ConnectorResult(
            datasets=kept,
            next_cursor=next_cursor,
            has_more=has_more,
        )

    async def fetch_one(self, source_native_id: str) -> RawDataset | None:
        detail = await self._fetch_detail(source_native_id)
        return self._build_raw(detail) if detail is not None else None

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------

    async def _fetch_detail(self, article_id: str) -> dict[str, Any] | None:
        url = f"{self.BASE_URL}/articles/{article_id}"
        await self.rate_limiter.acquire_for(url)
        response = await self.http.get(url)
        if response.status_code == 404:
            return None
        response.raise_for_status()
        detail = response.json()
        return detail if isinstance(detail, dict) else None

    def _build_raw(self, detail: dict[str, Any]) -> RawDataset:
        article_id = str(detail.get("id"))
        source_url = (
            detail.get("url_public_html")
            or detail.get("figshare_url")
            or f"https://figshare.com/articles/dataset/_/{article_id}"
        )
        return RawDataset.model_validate(
            {
                "source_native_id": article_id,
                "source_platform": self.source_platform,
                "payload": detail,
                "source_url": source_url,
            }
        )


__all__ = ["FigshareConnector"]
