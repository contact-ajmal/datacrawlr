"""Generic CKAN connector.

CKAN is the open-source catalog software behind data.gov, the EU Open
Data Portal, data.gov.uk, Open Data Canada, data.gov.au, and several
hundred municipal portals. The API surface is uniform across versions
3.x — one class can serve every CKAN-flavoured source row.

Parametrisation lives in :attr:`BaseConnector.source_config`:

    * ``base_url`` — the portal root (e.g. ``https://catalog.data.gov``).
      Trailing slashes are stripped; we always reconstruct full URLs
      ourselves so httpx's base-url join semantics can't bite us.
    * ``portal_name`` — short identifier used to scope canonical slugs.
      Two portals can have a ``traffic-stats`` dataset; the portal name
      keeps them distinct.

Pagination uses the ``package_search`` action with a 0-based ``start``
offset (CKAN's own param name). Cursor is the *next* start as a string.
The endpoint reports a global ``count`` we use to flip ``has_more`` off
when consumed.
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


# Private payload key used to thread the portal identifier from the
# connector into the adapter; the adapter uses it to namespace slugs.
PORTAL_NAME_KEY = "__portal_name__"


class CKANConnector(BaseConnector):
    source_platform = SourcePlatform.CKAN
    source_name = "CKAN (generic)"
    requires_auth = False
    default_rate_limit_rps = 2.0

    # CKAN's package_search caps at 1000 rows per request; we stay well
    # under that to avoid response-size spikes on portals with rich
    # extras blobs.
    _MAX_ROWS = 200

    def __init__(
        self,
        http: Any,
        rate_limiter: Any,
        *,
        source_config: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(http, rate_limiter, source_config=source_config)
        base_url = str(self.source_config.get("base_url") or "").rstrip("/")
        portal_name = str(self.source_config.get("portal_name") or "").strip()
        if not base_url:
            raise ValueError(
                "CKAN connector requires source_config['base_url'] "
                "(e.g. https://catalog.data.gov)"
            )
        if not portal_name:
            # Fall back to the host without TLD-stripping, since portals
            # at different hosts must produce distinct slugs.
            portal_name = base_url.split("://", 1)[-1].split("/", 1)[0].replace(".", "-")
        self.base_url = base_url
        self.portal_name = portal_name

    # ------------------------------------------------------------------
    # Public connector contract
    # ------------------------------------------------------------------

    async def fetch_batch(
        self, ctx: ConnectorContext, batch_size: int = 100
    ) -> ConnectorResult:
        rows = min(batch_size, self._MAX_ROWS)
        start = int(ctx.cursor or "0")
        url = (
            f"{self.base_url}/api/3/action/package_search"
            f"?rows={rows}&start={start}"
        )
        await self.rate_limiter.acquire_for(url)
        response = await self.http.get(url)
        response.raise_for_status()
        body = response.json()

        if not isinstance(body, dict) or not body.get("success"):
            log.warning(
                "ckan_search_failed",
                portal=self.portal_name,
                start=start,
                body_keys=list(body.keys()) if isinstance(body, dict) else None,
            )
            return ConnectorResult(datasets=[], next_cursor=None, has_more=False)

        result_block = body.get("result") or {}
        # Different CKAN versions use different field names: standard
        # 3.x → ``result.results`` (plural); some older + non-standard
        # builds (e.g. data.london.gov.uk) → ``result.result`` (singular).
        # We accept both.
        packages = result_block.get("results")
        if not packages:
            packages = result_block.get("result") or []
        total = int(result_block.get("count") or 0)

        kept: list[RawDataset] = []
        for pkg in packages:
            if not isinstance(pkg, dict):
                continue
            raw = self._build_raw(pkg)
            if raw is not None:
                kept.append(raw)

        consumed = start + len(packages)
        has_more = bool(packages) and consumed < total
        next_cursor = str(consumed) if has_more else None

        log.info(
            "ckan_batch",
            portal=self.portal_name,
            start=start,
            received=len(packages),
            total=total,
            has_more=has_more,
        )
        return ConnectorResult(
            datasets=kept,
            next_cursor=next_cursor,
            has_more=has_more,
        )

    async def fetch_one(self, source_native_id: str) -> RawDataset | None:
        """``source_native_id`` is the CKAN package ``name`` or ``id``."""
        url = f"{self.base_url}/api/3/action/package_show?id={source_native_id}"
        await self.rate_limiter.acquire_for(url)
        response = await self.http.get(url)
        if response.status_code == 404:
            return None
        response.raise_for_status()
        body = response.json()
        if not isinstance(body, dict) or not body.get("success"):
            return None
        package = body.get("result")
        if not isinstance(package, dict):
            return None
        return self._build_raw(package)

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _build_raw(self, package: dict[str, Any]) -> RawDataset | None:
        """Wrap one CKAN package into a :class:`RawDataset`.

        The ``name`` field is the URL-safe slug CKAN uses; ``id`` is a
        UUID. We prefer ``name`` for the source-native id because the
        upstream landing page address uses it.
        """
        native_id = (
            str(package.get("name") or package.get("id") or "").strip()
        )
        if not native_id:
            return None
        # Thread the portal identifier through so the adapter can namespace
        # the slug. This is the *only* CKAN-specific contract the adapter
        # depends on.
        package[PORTAL_NAME_KEY] = self.portal_name
        source_url = f"{self.base_url}/dataset/{native_id}"
        return RawDataset.model_validate(
            {
                "source_native_id": native_id,
                "source_platform": self.source_platform,
                "payload": package,
                "source_url": source_url,
            }
        )


__all__ = ["PORTAL_NAME_KEY", "CKANConnector"]
