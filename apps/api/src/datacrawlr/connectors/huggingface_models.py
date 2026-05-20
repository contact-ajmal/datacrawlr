"""HuggingFace Models connector.

Pulls model metadata from the `Hub API
<https://huggingface.co/docs/hub/api>`_. Mirrors the structure of the
:mod:`datacrawlr.connectors.huggingface` dataset connector — same
Link-header pagination, same optional bearer auth, same incremental
``lastModified`` cutoff — but talks to ``/api/models`` and returns
:class:`RawModel` payloads.

Filter strategy: only emit models that have ``downloads > 50`` OR
``likes > 5`` to skip the long tail of single-user uploads. Private,
disabled, or auth-walled models are skipped entirely; gated models
(Llama-style release-but-gated) are kept because we still want their
metadata in the catalog.
"""

from __future__ import annotations

import re
from datetime import datetime
from typing import Any

import httpx

from datacrawlr.connectors.base import (
    BaseConnector,
    ConnectorContext,
    ConnectorResult,
    RawModel,
)
from datacrawlr.models.enums import ModelSourcePlatform, SourceKind
from datacrawlr.settings import get_settings
from datacrawlr.utils.logger import get_logger

log = get_logger(__name__)

_LINK_NEXT_RE = re.compile(r"<([^>]+)>;\s*rel=\"next\"")

# Long-tail filter: a model needs at least one of these signals to be
# worth indexing. Numbers chosen to admit anything anyone has actually
# downloaded; everything below is a personal-experiment upload.
_MIN_DOWNLOADS = 50
_MIN_LIKES = 5


class HuggingFaceModelsConnector(BaseConnector):
    """Connector for the HuggingFace Models catalog."""

    source_platform = ModelSourcePlatform.HUGGINGFACE
    source_name = "HuggingFace Models"
    kind = SourceKind.MODELS.value
    requires_auth = False
    default_rate_limit_rps = 5.0
    BASE_URL = "https://huggingface.co/api"

    # ------------------------------------------------------------------
    # Public connector contract
    # ------------------------------------------------------------------

    async def fetch_batch(
        self, ctx: ConnectorContext, batch_size: int = 100
    ) -> ConnectorResult:
        """Fetch one page of models, sorted by ``lastModified`` desc.

        First call uses the configured base URL; subsequent calls use
        the ``Link: rel="next"`` URL stored in ``ctx.cursor``. Stops
        early if ``ctx.last_run_at`` is set and we've walked past it.
        """
        url = ctx.cursor or self._initial_url(batch_size)
        await self.rate_limiter.acquire_for(url)

        response = await self.http.get(url, headers=self._auth_headers())
        response.raise_for_status()
        items: list[dict[str, Any]] = response.json()

        # Incremental cutoff: items come sorted lastModified desc, so the
        # first stale entry marks the end of the new-since-last-run window.
        truncated = False
        if ctx.last_run_at is not None:
            keep: list[dict[str, Any]] = []
            for item in items:
                ts = _parse_iso(item.get("lastModified"))
                if ts is not None and ts < ctx.last_run_at:
                    truncated = True
                    break
                keep.append(item)
            items = keep

        models: list[RawModel] = []
        skipped_long_tail = 0
        skipped_inaccessible = 0
        for item in items:
            if not self._is_indexable(item):
                if item.get("disabled") or item.get("private"):
                    skipped_inaccessible += 1
                else:
                    skipped_long_tail += 1
                continue
            models.append(self._build_raw(item))

        next_cursor = self._next_link(response.headers)
        has_more = bool(next_cursor) and not truncated
        if truncated:
            next_cursor = None

        log.info(
            "huggingface_models_batch",
            url=url,
            fetched=len(items),
            emitted=len(models),
            skipped_long_tail=skipped_long_tail,
            skipped_inaccessible=skipped_inaccessible,
            truncated=truncated,
            has_more=has_more,
        )
        return ConnectorResult(
            models=models,
            next_cursor=next_cursor,
            has_more=has_more,
        )

    async def fetch_one(self, source_native_id: str) -> RawModel | None:
        """GET the full /api/models/{repo_id} payload, or ``None`` on 404."""
        url = f"{self.BASE_URL}/models/{source_native_id}"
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
            f"{self.BASE_URL}/models?full=true&limit={batch_size}"
            "&direction=-1&sort=lastModified"
        )

    def _auth_headers(self) -> dict[str, str]:
        # HF Models inherits the same token: HUGGINGFACE_TOKEN bumps the
        # anonymous rate limit but isn't required.
        settings = get_settings()
        if not settings.huggingface_token:
            return {}
        return {"Authorization": f"Bearer {settings.huggingface_token}"}

    @staticmethod
    def _is_indexable(item: dict[str, Any]) -> bool:
        """Decide whether the upstream listing entry is worth keeping.

        * disabled / private models can't be linked to anyway.
        * gated models (Llama-style) ARE kept — we still want the card.
        * popularity floor weeds out the single-user-upload long tail.
        """
        if item.get("disabled") or item.get("private"):
            return False
        downloads = int(item.get("downloads") or 0)
        likes = int(item.get("likes") or 0)
        return downloads > _MIN_DOWNLOADS or likes > _MIN_LIKES

    @staticmethod
    def _next_link(headers: httpx.Headers) -> str | None:
        link = headers.get("link")
        if not link:
            return None
        match = _LINK_NEXT_RE.search(link)
        return match.group(1) if match else None

    def _build_raw(self, item: dict[str, Any]) -> RawModel:
        return RawModel.model_validate(
            {
                "source_native_id": item["id"],
                "source_platform": self.source_platform,
                "payload": item,
                "source_url": f"https://huggingface.co/{item['id']}",
            }
        )


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------


def _parse_iso(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


__all__ = ["HuggingFaceModelsConnector"]
