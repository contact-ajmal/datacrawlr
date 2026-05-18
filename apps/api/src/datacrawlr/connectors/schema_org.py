"""Schema.org JSON-LD dataset-discovery connector.

The schema.org Dataset vocabulary is the de facto cross-publisher way
to describe a dataset on the open web — Google Dataset Search reads it,
government portals emit it, and research repositories embed it next to
their HTML. This connector treats *seed sitemaps* as discovery roots:
walk each sitemap, fetch every URL it lists, parse any JSON-LD blocks,
and lift Dataset-typed objects into canonical Datasets.

Parametrisation lives in ``source_config``:

    * ``seed_sitemaps`` — list of sitemap URLs to walk. Required.
    * ``portal_name`` — slug-namespace for disambiguation. Defaults to
      a hash of the first sitemap when omitted.
    * ``max_pages_per_run`` — soft cap on per-run page fetches; default
      200 keeps a single run polite.

Robots.txt enforcement is strict: every page fetch consults the shared
:class:`RobotsCache` before issuing the request, and disallowed URLs
are logged + skipped.

Cursor encodes ``{sitemap_idx}:{page_offset}`` so successive batches
resume where the previous one stopped within the current sitemap, or
roll to the next sitemap when one's exhausted.
"""

from __future__ import annotations

import hashlib
from typing import Any, Protocol

from datacrawlr.compliance.robots import RobotsCache
from datacrawlr.connectors.base import (
    BaseConnector,
    ConnectorContext,
    ConnectorResult,
    RawDataset,
)
from datacrawlr.discovery.jsonld import extract_datasets
from datacrawlr.discovery.sitemap_walker import SitemapWalker
from datacrawlr.models.enums import SourcePlatform
from datacrawlr.settings import get_settings
from datacrawlr.utils.logger import get_logger

log = get_logger(__name__)


class _RobotsLike(Protocol):
    """Minimal surface the connector needs from a robots cache.

    Both :class:`RobotsCache` and the test stubs satisfy this; declaring
    the structural type keeps the constructor duck-typed without the
    test having to inherit a real implementation.
    """

    async def can_fetch(self, url: str, user_agent: str) -> bool: ...


# Private payload keys threaded from connector → adapter.
PORTAL_NAME_KEY = "__portal_name__"
SOURCE_URL_KEY = "__source_url__"


class SchemaOrgConnector(BaseConnector):
    source_platform = SourcePlatform.SCHEMA_ORG
    source_name = "Schema.org JSON-LD discovery"
    requires_auth = False
    default_rate_limit_rps = 0.5

    _DEFAULT_MAX_PAGES = 200

    def __init__(
        self,
        http: Any,
        rate_limiter: Any,
        *,
        source_config: dict[str, Any] | None = None,
        robots: _RobotsLike | None = None,
    ) -> None:
        super().__init__(http, rate_limiter, source_config=source_config)
        seeds = self.source_config.get("seed_sitemaps") or []
        if not isinstance(seeds, list) or not seeds:
            raise ValueError(
                "Schema.org connector requires "
                "source_config['seed_sitemaps'] (non-empty list)"
            )
        self.seed_sitemaps: list[str] = [str(s) for s in seeds if isinstance(s, str)]
        if not self.seed_sitemaps:
            raise ValueError("seed_sitemaps must contain at least one URL string")
        portal = str(self.source_config.get("portal_name") or "").strip()
        self.portal_name = portal or _hash16(self.seed_sitemaps[0])
        self.max_pages_per_run = int(
            self.source_config.get("max_pages_per_run") or self._DEFAULT_MAX_PAGES
        )
        self._robots: _RobotsLike = robots if robots is not None else RobotsCache()
        self._user_agent = get_settings().user_agent

    # ------------------------------------------------------------------
    # Public connector contract
    # ------------------------------------------------------------------

    async def fetch_batch(
        self, ctx: ConnectorContext, batch_size: int = 100
    ) -> ConnectorResult:
        sitemap_idx, page_offset = self._decode_cursor(ctx.cursor)
        if sitemap_idx >= len(self.seed_sitemaps):
            return ConnectorResult(datasets=[], next_cursor=None, has_more=False)

        seed = self.seed_sitemaps[sitemap_idx]
        walker = SitemapWalker(self.http, max_urls=self.max_pages_per_run)
        page_urls: list[str] = []
        idx = 0
        async for url in walker.walk(seed):
            # Skip the prefix the cursor has already consumed.
            if idx < page_offset:
                idx += 1
                continue
            idx += 1
            page_urls.append(url)
            if len(page_urls) >= batch_size:
                break

        kept: list[RawDataset] = []
        for url in page_urls:
            allowed = await self._robots.can_fetch(url, self._user_agent)
            if not allowed:
                log.info("schema_org_robots_disallow", url=url, portal=self.portal_name)
                continue
            html = await self._fetch_html(url)
            if not html:
                continue
            for dataset in extract_datasets(html):
                raw = self._build_raw(dataset, page_url=url)
                if raw is not None:
                    kept.append(raw)

        consumed = page_offset + len(page_urls)
        if len(page_urls) >= batch_size:
            # More pages remain on this sitemap.
            next_cursor = self._encode_cursor(sitemap_idx, consumed)
            has_more = True
        elif sitemap_idx + 1 < len(self.seed_sitemaps):
            next_cursor = self._encode_cursor(sitemap_idx + 1, 0)
            has_more = True
        else:
            next_cursor = None
            has_more = False

        log.info(
            "schema_org_batch",
            portal=self.portal_name,
            sitemap=seed,
            page_offset=page_offset,
            pages_visited=len(page_urls),
            datasets_found=len(kept),
            has_more=has_more,
        )
        return ConnectorResult(datasets=kept, next_cursor=next_cursor, has_more=has_more)

    async def fetch_one(self, source_native_id: str) -> RawDataset | None:
        """``source_native_id`` is the canonical landing-page URL.

        We refresh by re-fetching that page and re-extracting the first
        Dataset-typed JSON-LD block. URLs the user explicitly refresh
        bypass the sitemap walk; we still consult robots.txt.
        """
        if not source_native_id.startswith("http"):
            return None
        allowed = await self._robots.can_fetch(source_native_id, self._user_agent)
        if not allowed:
            return None
        html = await self._fetch_html(source_native_id)
        if not html:
            return None
        for dataset in extract_datasets(html):
            return self._build_raw(dataset, page_url=source_native_id)
        return None

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------

    async def _fetch_html(self, url: str) -> str:
        await self.rate_limiter.acquire_for(url)
        try:
            response = await self.http.get(url)
        except Exception as exc:
            log.warning("schema_org_fetch_failed", url=url, error=str(exc))
            return ""
        status = getattr(response, "status_code", 0)
        if status != 200:
            log.info("schema_org_fetch_status", url=url, status=status)
            return ""
        return getattr(response, "text", "") or ""

    def _build_raw(
        self, dataset: dict[str, Any], *, page_url: str
    ) -> RawDataset | None:
        # Use the landing-page URL as the canonical source_native_id —
        # JSON-LD ``@id`` / ``identifier`` aren't guaranteed to be URLs.
        if not page_url:
            return None
        dataset[PORTAL_NAME_KEY] = self.portal_name
        dataset[SOURCE_URL_KEY] = page_url
        return RawDataset.model_validate(
            {
                "source_native_id": page_url,
                "source_platform": self.source_platform,
                "payload": dataset,
                "source_url": page_url,
            }
        )

    @staticmethod
    def _encode_cursor(sitemap_idx: int, page_offset: int) -> str:
        return f"{sitemap_idx}:{page_offset}"

    @staticmethod
    def _decode_cursor(cursor: str | None) -> tuple[int, int]:
        if not cursor:
            return 0, 0
        try:
            sm, po = cursor.split(":", 1)
            return int(sm), int(po)
        except (ValueError, IndexError):
            return 0, 0


def _hash16(value: str) -> str:
    return hashlib.sha1(value.encode("utf-8"), usedforsecurity=False).hexdigest()[:16]


__all__ = ["PORTAL_NAME_KEY", "SOURCE_URL_KEY", "SchemaOrgConnector"]
