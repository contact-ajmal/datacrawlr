"""Harvard Dataverse (and any Dataverse-flavoured instance) connector.

API: https://guides.dataverse.org/en/latest/api/

Dataverse is the software platform behind Harvard's catalogue plus
dozens of institutional instances. Like CKAN, the wire shape is
uniform — one connector parametrised by ``source_config.base_url``
serves every instance.

Pagination uses the standard SOLR-style ``start`` + ``per_page`` against
``/api/search?q=*&type=dataset``. The envelope is
``{status, data: {total_count, items, ...}}``; ``items`` carries the
search-row projection (name, description, global_id, subjects,
fileCount, producers, ...) which is rich enough to skip the per-dataset
detail fetch on the hot path. ``fetch_one`` still goes through the
``/api/datasets/:persistentId`` endpoint when refresh is requested.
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


# Private payload key used to thread the instance name from the
# connector into the adapter so slugs stay disambiguated across
# Dataverse installations.
INSTANCE_NAME_KEY = "__dataverse_instance__"


class DataverseConnector(BaseConnector):
    source_platform = SourcePlatform.DATAVERSE
    source_name = "Dataverse (generic)"
    requires_auth = False
    default_rate_limit_rps = 2.0

    # Dataverse caps per_page at 1000 but the response gets unwieldy
    # quickly — 100 is a comfortable working size.
    _MAX_PER_PAGE = 100

    def __init__(
        self,
        http: Any,
        rate_limiter: Any,
        *,
        source_config: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(http, rate_limiter, source_config=source_config)
        base_url = str(self.source_config.get("base_url") or "").rstrip("/")
        instance = str(self.source_config.get("instance_name") or "").strip()
        if not base_url:
            raise ValueError(
                "Dataverse connector requires source_config['base_url'] "
                "(e.g. https://dataverse.harvard.edu)"
            )
        if not instance:
            instance = base_url.split("://", 1)[-1].split("/", 1)[0].replace(".", "-")
        self.base_url = base_url
        self.instance_name = instance

    # ------------------------------------------------------------------
    # Public connector contract
    # ------------------------------------------------------------------

    async def fetch_batch(
        self, ctx: ConnectorContext, batch_size: int = 100
    ) -> ConnectorResult:
        per_page = min(batch_size, self._MAX_PER_PAGE)
        start = int(ctx.cursor or "0")
        url = (
            f"{self.base_url}/api/search"
            f"?q=*&type=dataset&per_page={per_page}&start={start}"
        )
        await self.rate_limiter.acquire_for(url)
        response = await self.http.get(url)
        response.raise_for_status()
        body = response.json()

        if not isinstance(body, dict) or body.get("status") != "OK":
            log.warning(
                "dataverse_search_failed",
                instance=self.instance_name,
                start=start,
                status=body.get("status") if isinstance(body, dict) else None,
            )
            return ConnectorResult(datasets=[], next_cursor=None, has_more=False)

        data = body.get("data") or {}
        items = data.get("items") or []
        total = int(data.get("total_count") or 0)

        kept: list[RawDataset] = []
        for item in items:
            if not isinstance(item, dict):
                continue
            raw = self._build_raw(item)
            if raw is not None:
                kept.append(raw)

        consumed = start + len(items)
        has_more = bool(items) and consumed < total
        next_cursor = str(consumed) if has_more else None

        log.info(
            "dataverse_batch",
            instance=self.instance_name,
            start=start,
            received=len(items),
            total=total,
            has_more=has_more,
        )
        return ConnectorResult(
            datasets=kept,
            next_cursor=next_cursor,
            has_more=has_more,
        )

    async def fetch_one(self, source_native_id: str) -> RawDataset | None:
        """``source_native_id`` is the Dataverse global id (``doi:...``)."""
        url = (
            f"{self.base_url}/api/datasets/:persistentId/?persistentId="
            f"{source_native_id}"
        )
        await self.rate_limiter.acquire_for(url)
        response = await self.http.get(url)
        if response.status_code == 404:
            return None
        response.raise_for_status()
        body = response.json()
        if not isinstance(body, dict) or body.get("status") != "OK":
            return None
        data = body.get("data")
        if not isinstance(data, dict):
            return None
        # Wrap the detail payload in the same shape the search emits so the
        # adapter only ever sees one shape.
        return self._build_raw(self._normalise_detail(data, source_native_id))

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------

    def _build_raw(self, item: dict[str, Any]) -> RawDataset | None:
        global_id = (
            str(item.get("global_id") or item.get("persistentId") or "").strip()
        )
        if not global_id:
            return None
        item[INSTANCE_NAME_KEY] = self.instance_name
        source_url = (
            item.get("url")
            or f"{self.base_url}/dataset.xhtml?persistentId={global_id}"
        )
        return RawDataset.model_validate(
            {
                "source_native_id": global_id,
                "source_platform": self.source_platform,
                "payload": item,
                "source_url": source_url,
            }
        )

    @staticmethod
    def _normalise_detail(data: dict[str, Any], persistent_id: str) -> dict[str, Any]:
        """Collapse a ``/api/datasets`` detail payload into the search shape.

        Search items have ``name``/``description``/``subjects`` at the
        top level; detail responses nest metadata under
        ``latestVersion.metadataBlocks``. We only translate the few
        fields the adapter actually reads.
        """
        latest = data.get("latestVersion") or {}
        blocks = latest.get("metadataBlocks") or {}
        citation = blocks.get("citation", {}).get("fields") or []
        title = ""
        description = ""
        subjects: list[str] = []
        keywords: list[str] = []
        producers: list[str] = []
        for field in citation:
            if not isinstance(field, dict):
                continue
            name = field.get("typeName")
            value = field.get("value")
            if name == "title" and isinstance(value, str):
                title = value
            elif name == "dsDescription" and isinstance(value, list):
                for desc in value:
                    if isinstance(desc, dict):
                        text = desc.get("dsDescriptionValue", {}).get("value")
                        if isinstance(text, str) and text:
                            description = text
                            break
            elif name == "subject" and isinstance(value, list):
                subjects = [str(v) for v in value if isinstance(v, str)]
            elif name == "keyword" and isinstance(value, list):
                for kw in value:
                    if isinstance(kw, dict):
                        kw_val = kw.get("keywordValue", {}).get("value")
                        if isinstance(kw_val, str) and kw_val:
                            keywords.append(kw_val)
            elif name == "producer" and isinstance(value, list):
                for prod in value:
                    if isinstance(prod, dict):
                        prod_name = prod.get("producerName", {}).get("value")
                        if isinstance(prod_name, str) and prod_name:
                            producers.append(prod_name)
        return {
            "global_id": persistent_id,
            "name": title or persistent_id,
            "description": description,
            "subjects": subjects,
            "keywords": keywords,
            "producers": producers,
            "publisher": data.get("publisher"),
            "createdAt": data.get("createDate"),
            "updatedAt": latest.get("releaseTime"),
            "publishedAt": latest.get("releaseTime"),
            "fileCount": len(latest.get("files") or []),
            "url": f"https://doi.org/{persistent_id.removeprefix('doi:')}"
            if persistent_id.startswith("doi:")
            else None,
        }


__all__ = ["INSTANCE_NAME_KEY", "DataverseConnector"]
